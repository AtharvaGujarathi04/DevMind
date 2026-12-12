"""Reproducible retrieval + RAG evaluation.

    python -m evaluation.run --dataset sample_repo
    python -m evaluation.run --dataset express --path /path/to/express/checkout --e2e

Indexes the target directory with the real ingestion pipeline (LocalDirSource), then measures:
  * retrieval: Recall@K, Hit@K, MRR, Precision@K ("retrieval relevance"), symbol hit@K, latency  - per configuration
  * end-to-end (with --e2e): citation accuracy/relevance, unsupported-claim rate, latency, and (LLM only) answer keyword coverage

Nothing is estimated: metrics that need an LLM are reported as "not measured" when no LLM is configured.
"""

import argparse
import asyncio
import json
import os
import platform
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import UpstreamError
from app.db.session import dispose_engine, get_sessionmaker
from app.models import CodeChunk, IndexingJob, Repository, RepositoryFile, User
from app.services.embeddings.providers import get_embedding_provider
from app.services.ingestion.pipeline import index_repository
from app.services.ingestion.source import LocalDirSource
from app.services.llm.base import LLMHandle
from app.services.llm.openai_compat import OpenAICompatClient
from app.services.rag.pipeline import run_rag
from app.services.retrieval.query import preprocess_query
from app.services.retrieval.search import hybrid_search
from evaluation.fixture import materialize
from evaluation.metrics import hit_at_k, mean, percentile, precision_at_k, recall_at_k, reciprocal_rank, symbol_hit_at_k

DATASETS = Path(__file__).parent / "datasets"
KS = (1, 3, 5, 8)
CONFIGS = [
    # name, mode, rerank, expand
    ("vector-only", "vector", False, False),
    ("keyword-only", "keyword", False, False),
    ("hybrid (RRF)", "hybrid", False, False),
    ("hybrid + rerank", "hybrid", True, False),
    ("hybrid + rerank + query expansion", "hybrid", True, True),
]


async def _index(path: Path, name: str):
    sm = get_sessionmaker()
    async with sm() as s:
        user = User(email=f"eval-{uuid.uuid4().hex[:8]}@devmind.local", password_hash="x", display_name="eval")
        s.add(user)
        await s.flush()
        repo = Repository(
            owner_id=user.id,
            source="local",
            gh_owner="eval",
            name=name,
            full_name=f"eval/{name}",
            url=f"local://{name}",
            status="pending",
        )
        s.add(repo)
        await s.flush()
        job = IndexingJob(repository_id=repo.id)
        s.add(job)
        await s.commit()
        t0 = time.perf_counter()
        await index_repository(repo.id, job.id, LocalDirSource(path))
        elapsed = time.perf_counter() - t0
        await s.refresh(repo)
        await s.refresh(job)
        return user.id, repo.id, elapsed


async def _cleanup(user_id, repo_id) -> None:
    async with get_sessionmaker()() as s:
        repo = await s.get(Repository, repo_id)
        if repo:
            await s.delete(repo)
        user = await s.get(User, user_id)
        if user:
            await s.delete(user)
        await s.commit()


async def eval_retrieval(repo_id, questions, provider) -> dict:
    out = {}
    async with get_sessionmaker()() as s:
        repo = await s.get(Repository, repo_id)
        for name, mode, rerank, expand in CONFIGS:
            rows, latencies = [], []
            for q in questions:
                expected = set(q["expected_files"])
                t0 = time.perf_counter()
                res = await hybrid_search(
                    s,
                    repo_id,
                    preprocess_query(q["question"], expand=expand),
                    provider,
                    top_k=max(KS),
                    mode=mode,
                    do_rerank=rerank,
                    total_chunks=repo.chunk_count,
                )
                latencies.append((time.perf_counter() - t0) * 1000)
                files = [c.file_path for c in res.chunks]
                syms = [c.symbol_name for c in res.chunks]
                row = {
                    "id": q["id"],
                    "rr": reciprocal_rank(files, expected),
                    "top": [f"{c.file_path}:{c.start_line}-{c.end_line}" for c in res.chunks[:3]],
                }
                for k in KS:
                    row[f"recall@{k}"] = recall_at_k(files, expected, k)
                    row[f"hit@{k}"] = hit_at_k(files, expected, k)
                    row[f"precision@{k}"] = precision_at_k(files, expected, k)
                    row[f"symbol_hit@{k}"] = symbol_hit_at_k(syms, set(q.get("expected_symbols", [])), k)
                rows.append(row)
            summary = {
                "MRR": mean([r["rr"] for r in rows]),
                "latency_ms_p50": percentile(latencies, 0.5),
                "latency_ms_p95": percentile(latencies, 0.95),
            }
            for k in KS:
                for m in ("recall", "hit", "precision", "symbol_hit"):
                    summary[f"{m}@{k}"] = mean([r[f"{m}@{k}"] for r in rows])
            out[name] = {"summary": summary, "per_question": rows}
    return out


def _config() -> dict:
    s = get_settings()
    return {
        "retrieval_top_k": s.retrieval_top_k,
        "retrieval_candidates": s.retrieval_candidates,
        "retrieval_rerank": s.retrieval_rerank,
        "context_max_chars": s.context_max_chars,
        "llm_max_output_tokens": s.llm_max_output_tokens,
        "llm_temperature": s.llm_temperature,
    }


def _llm_from_env() -> LLMHandle:
    s = get_settings()
    if s.llm_provider != "local" and s.llm_api_key:
        c = OpenAICompatClient(s.llm_provider, s.llm_api_key, s.llm_model, s.llm_base_url)
        return LLMHandle(c, s.llm_provider, c.model, "server")
    return LLMHandle(None, "local", None, "none")


async def eval_e2e(repo_id, questions, provider) -> dict:
    llm = _llm_from_env()
    rows, lat, errors = [], [], []
    checked = unsupported = cites = cites_accurate = cites_relevant = 0
    async with get_sessionmaker()() as s:
        repo = await s.get(Repository, repo_id)
        files = {
            f.path: f
            for f in (
                await s.scalars(
                    select(RepositoryFile).where(
                        RepositoryFile.repository_id == repo_id, RepositoryFile.status == "indexed"
                    )
                )
            ).all()
        }
        chunks = {
            str(c.id): c for c in (await s.scalars(select(CodeChunk).where(CodeChunk.repository_id == repo_id))).all()
        }
        for q in questions:
            t0 = time.perf_counter()
            final = None
            try:
                async for ev in run_rag(s, repo, q["question"], [], llm, provider, stream=False):
                    if ev["type"] == "final":
                        final = ev
            except UpstreamError as exc:  # recorded and excluded from the aggregates, never hidden
                errors.append({"id": q["id"], "error": exc.message})
                continue
            assert final
            lat.append((time.perf_counter() - t0) * 1000)
            expected = set(q["expected_files"])
            row = {
                "id": q["id"],
                "citations": len(final["citations"]),
                "confidence": final["confidence"],
                "warnings": len(final["warnings"]),
            }
            for c in final["citations"]:
                cites += 1
                f = files.get(c["file_path"])
                ch = chunks.get(c["chunk_id"])
                lines = (f.content or "").split("\n") if f else []
                ok = bool(
                    f
                    and ch
                    and c["commit_sha"] == repo.head_sha
                    and 1 <= c["start_line"] <= c["end_line"] <= len(lines)
                    and ch.content.split("\n")[: c["end_line"] - c["start_line"] + 1]
                    == lines[c["start_line"] - 1 : c["end_line"]]
                )
                cites_accurate += ok
                cites_relevant += c["file_path"] in expected
            checked += final["validation"]["checked"]
            unsupported += final["validation"]["unsupported"]
            if llm.client is not None and q.get("expected_keywords"):
                row["keyword_coverage"] = mean(
                    [1.0 if kw.lower() in final["answer"].lower() else 0.0 for kw in q["expected_keywords"]]
                )
            rows.append(row)
    if llm.client is not None:
        await llm.client.aclose()
    return {
        "mode": "llm" if llm.client else "extractive (no LLM configured)",
        "llm": llm.describe(),
        "citation_accuracy": cites_accurate / cites if cites else None,
        "citation_relevance": cites_relevant / cites if cites else None,
        "citations_total": cites,
        "questions_answered": len(rows),
        "questions_failed": errors,
        "unsupported_claim_rate": (unsupported / checked if checked else 0.0) if llm.client else None,
        "answer_keyword_coverage": mean([r["keyword_coverage"] for r in rows if "keyword_coverage" in r])
        if llm.client
        else None,
        "latency_ms_p50": percentile(lat, 0.5),
        "latency_ms_p95": percentile(lat, 0.95),
        "per_question": rows,
        "notes": None
        if llm.client
        else "Answer correctness and unsupported-claim rate are NOT measured: they require an LLM (set LLM_PROVIDER + LLM_API_KEY).",
    }


def render_markdown(result: dict) -> str:
    r = result["retrieval"]
    lines = [
        f"### {result['dataset']} - {result['questions']} questions, {result['index']['files']} files, {result['index']['chunks']} chunks",
        "",
    ]
    head = "| Configuration | Recall@1 | Recall@3 | Recall@5 | Recall@8 | MRR | Precision@5 | Symbol hit@5 | p50 ms | p95 ms |"
    lines += [head, "|" + "---|" * 10]
    for name, v in r.items():
        s = v["summary"]
        lines.append(
            f"| {name} | {s['recall@1']:.2f} | {s['recall@3']:.2f} | {s['recall@5']:.2f} | {s['recall@8']:.2f} | {s['MRR']:.2f} | {s['precision@5']:.2f} | {s['symbol_hit@5']:.2f} | {s['latency_ms_p50']:.0f} | {s['latency_ms_p95']:.0f} |"
        )
    e = result.get("e2e")
    if e:
        f = lambda x: "not measured" if x is None else f"{x:.2f}"  # noqa: E731
        lines += [
            "",
            f"End-to-end ({e['mode']}): citation accuracy {f(e['citation_accuracy'])} ({e['citations_total']} citations; {e['questions_answered']}/{result['questions']} questions answered), citation relevance {f(e['citation_relevance'])}, unsupported-claim rate {f(e['unsupported_claim_rate'])}, answer keyword coverage {f(e['answer_keyword_coverage'])}, latency p50/p95 {e['latency_ms_p50']:.0f}/{e['latency_ms_p95']:.0f} ms.",
        ]
    return "\n".join(lines)


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", required=True, choices=[p.stem for p in DATASETS.glob("*.json")])
    ap.add_argument(
        "--path", type=Path, help="checkout of the repository (default: the bundled fixture for sample_repo)"
    )
    ap.add_argument(
        "--e2e",
        action="store_true",
        help="also run the full RAG pipeline (uses the configured LLM, else extractive mode)",
    )
    ap.add_argument("--label", default="", help="suffix for the result file name, e.g. minilm-groq")
    ap.add_argument("--out", type=Path, default=Path(__file__).parent / "results")
    args = ap.parse_args()

    ds = json.loads((DATASETS / f"{args.dataset}.json").read_text())
    tmp = None
    if args.dataset == "sample_repo" and not args.path:
        import tempfile

        tmp = Path(tempfile.mkdtemp()) / "shopdemo"
        args.path = materialize(tmp)
    if not args.path or not args.path.is_dir():
        print("--path to a repository checkout is required for this dataset", file=sys.stderr)
        return 2

    provider = get_embedding_provider()
    user_id, repo_id, index_s = await _index(args.path, args.dataset)
    try:
        async with get_sessionmaker()() as s:
            repo = await s.get(Repository, repo_id)
            if repo.status != "ready":
                print(f"indexing failed: {repo.status_message}", file=sys.stderr)
                return 1
            index_info = {
                "files": repo.indexed_file_count,
                "symbols": repo.symbol_count,
                "chunks": repo.chunk_count,
                "seconds": round(index_s, 2),
                "skipped": repo.skip_summary,
                "commit": repo.head_sha,
            }
        result = {
            "dataset": args.dataset, "questions": len(ds["questions"]), "index": index_info,
            "embedding": provider.describe(), "config": _config(), "environment": {"python": platform.python_version(), "platform": platform.platform(), "date": datetime.now(UTC).isoformat()},
            "retrieval": await eval_retrieval(repo_id, ds["questions"], provider),
        }  # fmt: skip
        if args.e2e:
            result["e2e"] = await eval_e2e(repo_id, ds["questions"], provider)
        args.out.mkdir(parents=True, exist_ok=True)
        path = (
            args.out / f"{args.dataset}-{args.label + '-' if args.label else ''}{datetime.now(UTC):%Y%m%dT%H%M%S}.json"
        )
        path.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(render_markdown(result))
        print(f"\nwrote {path}")
        return 0
    finally:
        await _cleanup(user_id, repo_id)
        await dispose_engine()
        if tmp:
            import shutil

            shutil.rmtree(tmp.parent, ignore_errors=True)


if __name__ == "__main__":
    os.environ.setdefault("RATE_LIMIT_ENABLED", "false")
    sys.exit(asyncio.run(main()))
