"""Hybrid retrieval: vector (pgvector cosine) + keyword (Postgres FTS) + symbol/path matches,
fused with Reciprocal Rank Fusion and optionally re-ranked with transparent heuristic features.

Every result carries its per-signal ranks/scores so ranking decisions are inspectable and testable.
"""

import logging
import math
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.services.embeddings.providers import EmbeddingProvider
from app.services.parsing.text import split_identifier
from app.services.retrieval.query import ProcessedQuery, stem

logger = logging.getLogger(__name__)


@dataclass
class RetrievedChunk:
    chunk_id: uuid.UUID
    file_path: str
    symbol_name: str | None
    symbol_kind: str
    parent_name: str | None
    language: str | None
    start_line: int
    end_line: int
    content: str
    commit_sha: str | None
    part: int = 1
    parts_total: int = 1
    score: float = 0.0  # final relevance in [0, 1]
    similarity: float | None = None  # 1 - cosine distance, when the vector signal matched
    signals: dict[str, Any] = field(default_factory=dict)

    def to_dict(self, *, with_content: bool = True) -> dict[str, Any]:
        d = {
            "chunk_id": str(self.chunk_id), "file_path": self.file_path, "symbol_name": self.symbol_name, "symbol_kind": self.symbol_kind,
            "parent_name": self.parent_name, "language": self.language, "start_line": self.start_line, "end_line": self.end_line,
            "commit_sha": self.commit_sha, "score": round(self.score, 4), "similarity": None if self.similarity is None else round(self.similarity, 4),
            "signals": self.signals,
        }  # fmt: skip
        if with_content:
            d["content"] = self.content
        return d


@dataclass
class SearchResult:
    chunks: list[RetrievedChunk]
    evidence: str  # none | weak | strong
    timings_ms: dict[str, float]
    candidate_counts: dict[str, int]
    query: ProcessedQuery


_CHUNK_COLS = "c.id, c.file_path, c.symbol_name, c.symbol_kind, c.parent_name, c.language, c.start_line, c.end_line, c.content, c.commit_sha, c.part, c.parts_total"


def _filters(language: str | None, path_prefix: str | None, params: dict) -> str:
    sql = ""
    if language:
        sql += " AND c.language = :lang"
        params["lang"] = language
    if path_prefix:
        sql += " AND c.file_path LIKE :prefix ESCAPE '\\'"
        params["prefix"] = path_prefix.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
    return sql


def _vec_literal(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


async def _vector_candidates(
    session: AsyncSession,
    repo_id: uuid.UUID,
    model: str,
    qvec: list[float],
    n: int,
    language,
    path_prefix,
    total_chunks: int,
) -> list[tuple[uuid.UUID, float]]:
    s = get_settings()
    params: dict[str, Any] = {"r": repo_id, "m": model, "qv": _vec_literal(qvec), "n": n}
    flt = _filters(language, path_prefix, params)
    if total_chunks <= s.retrieval_exact_scan_max_chunks:
        # Exact scan restricted to this repository: no approximate-index recall loss, and cheap at this size.
        sql = f"""
            WITH scoped AS MATERIALIZED (
                SELECT e.chunk_id, e.embedding FROM chunk_embeddings e
                JOIN code_chunks c ON c.id = e.chunk_id
                WHERE e.repository_id = :r AND e.model = :m {flt}
            )
            SELECT chunk_id, embedding <=> CAST(:qv AS vector) AS dist FROM scoped ORDER BY dist LIMIT :n"""
        rows = (await session.execute(text(sql), params)).all()
    else:
        await session.execute(text(f"SET LOCAL hnsw.ef_search = {int(s.retrieval_hnsw_ef_search)}"))
        sql = f"""
            SELECT e.chunk_id, e.embedding <=> CAST(:qv AS vector) AS dist FROM chunk_embeddings e
            JOIN code_chunks c ON c.id = e.chunk_id
            WHERE e.repository_id = :r AND e.model = :m {flt}
            ORDER BY e.embedding <=> CAST(:qv AS vector) LIMIT :n"""
        rows = (await session.execute(text(sql), params)).all()
    return [(r[0], float(r[1])) for r in rows]


async def _keyword_candidates(
    session: AsyncSession, repo_id: uuid.UUID, terms: list[str], n: int, language, path_prefix
) -> list[tuple[uuid.UUID, float]]:
    """BM25-style keyword retrieval over the Postgres full-text index.

    Per-term document frequencies are measured on this repository, so ubiquitous terms (e.g. the project name) get
    ~zero weight; score = sum(idf(term) * [chunk matches term]) with a mild length normalisation.
    """
    if not terms:
        return []
    params: dict[str, Any] = {"r": repo_id}
    df_cols = ", ".join(
        f"count(*) FILTER (WHERE tsv @@ to_tsquery('simple', :t{i})) AS d{i}" for i in range(len(terms))
    )
    for i, t in enumerate(terms):
        params[f"t{i}"] = t
    row = (
        await session.execute(
            text(f"SELECT count(*) AS n, {df_cols} FROM code_chunks WHERE repository_id = :r"), params
        )
    ).one()
    total = max(1, row[0])
    weighted: list[tuple[int, float]] = []
    for i in range(len(terms)):
        df = row[i + 1]
        if df == 0:
            continue
        idf = math.log(1 + (total - df + 0.5) / (df + 0.5))
        if df / total > 0.5 and len(terms) > 1:
            idf *= 0.1  # near-ubiquitous term: almost no discriminative power
        weighted.append((i, idf))
    if not weighted:
        return []
    score_expr = " + ".join(f"CAST(:w{i} AS float8) * (c.tsv @@ to_tsquery('simple', :t{i}))::int" for i, _ in weighted)
    for i, w in weighted:
        params[f"w{i}"] = w
    params["any"] = " | ".join(terms[i] for i, _ in weighted)
    params["n"] = n
    flt = _filters(language, path_prefix, params)
    sql = f"""
        SELECT c.id, ({score_expr}) / (1 + 0.25 * ln(1 + char_length(c.content) / 500.0)) AS score FROM code_chunks c
        WHERE c.repository_id = :r AND c.tsv @@ to_tsquery('simple', :any) {flt} ORDER BY score DESC LIMIT :n"""
    rows = (await session.execute(text(sql), params)).all()
    return [(r[0], float(r[1])) for r in rows]


async def _exact_candidates(
    session: AsyncSession, repo_id: uuid.UUID, q: ProcessedQuery, n: int, language, path_prefix
) -> list[tuple[uuid.UUID, float]]:
    """Chunks whose symbol name equals a query identifier, or whose path matches a path mentioned in the query."""
    if not q.identifiers and not q.paths:
        return []
    params: dict[str, Any] = {
        "r": repo_id,
        "n": n,
        "idents": [i.lower() for i in q.identifiers] or [""],
        "paths": [p.lower() for p in q.paths] or [""],
    }
    flt = _filters(language, path_prefix, params)
    sql = f"""
        SELECT c.id, CASE WHEN lower(c.symbol_name) = ANY(:idents) THEN 1.0 ELSE 0.8 END AS score FROM code_chunks c
        WHERE c.repository_id = :r {flt}
          AND (lower(c.symbol_name) = ANY(:idents) OR lower(c.file_path) = ANY(:paths)
               OR EXISTS (SELECT 1 FROM unnest(CAST(:paths AS text[])) p WHERE p <> '' AND lower(c.file_path) LIKE '%/' || p))
        ORDER BY score DESC, c.file_path, c.start_line LIMIT :n"""
    rows = (await session.execute(text(sql), params)).all()
    return [(r[0], float(r[1])) for r in rows]


async def _load_chunks(session: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, RetrievedChunk]:
    if not ids:
        return {}
    rows = (
        await session.execute(text(f"SELECT {_CHUNK_COLS} FROM code_chunks c WHERE c.id = ANY(:ids)"), {"ids": ids})
    ).all()
    return {
        r[0]: RetrievedChunk(
            chunk_id=r[0],
            file_path=r[1],
            symbol_name=r[2],
            symbol_kind=r[3],
            parent_name=r[4],
            language=r[5],
            start_line=r[6],
            end_line=r[7],
            content=r[8],
            commit_sha=r[9],
            part=r[10],
            parts_total=r[11],
        )
        for r in rows
    }


def _tokens(s: str | None) -> set[str]:
    if not s:
        return set()
    out: set[str] = set()
    for w in re.findall(r"[A-Za-z][A-Za-z0-9_]*", s):
        out.update(stem(p) for p in split_identifier(w) if len(p) >= 3)
    return out


_TEST_PATH = re.compile(r"(^|/)(tests?|spec|__tests__|fixtures?|examples?)(/|$)|(_test|\.test|\.spec)\.")


def rerank(chunks: list[RetrievedChunk], q: ProcessedQuery) -> None:
    """Heuristic re-ranker. Final score = 0.55*fusion + 0.2*symbol + 0.1*path + 0.1*doc/body + 0.05*kind, then penalties.

    Deterministic and inspectable (see `signals`); a cross-encoder can replace this behind the same call.
    """
    qtokens = {stem(k) for k in q.keywords + q.context_terms if len(k) >= 3}
    wants_tests = any(t in q.original.lower() for t in ("test", "spec", "fixture", "example"))
    for c in chunks:
        sym = _tokens(c.symbol_name) | _tokens(c.parent_name)
        sym_overlap = len(qtokens & sym) / max(1, min(len(qtokens), len(sym) or 1)) if sym and qtokens else 0.0
        path_overlap = len(qtokens & _tokens(c.file_path)) / max(1, len(qtokens)) if qtokens else 0.0
        body_overlap = len(qtokens & _tokens(c.content[:1500])) / max(1, len(qtokens)) if qtokens else 0.0
        kind_prior = {
            "function": 1.0,
            "method": 1.0,
            "class": 0.8,
            "interface": 0.8,
            "section": 0.5,
            "module": 0.4,
            "class_body": 0.4,
            "text_block": 0.3,
        }.get(c.symbol_kind, 0.5)
        exact = 1.0 if c.signals.get("exact_rank") is not None and c.signals.get("exact_score", 0) >= 1.0 else 0.0
        score = (
            0.55 * c.signals["fusion_norm"]
            + 0.2 * min(1.0, sym_overlap + 0.5 * exact)
            + 0.1 * path_overlap
            + 0.1 * body_overlap
            + 0.05 * kind_prior
        )
        lines = c.end_line - c.start_line + 1
        if lines < 3:
            score *= 0.8
        if not wants_tests and _TEST_PATH.search(c.file_path):
            score *= 0.85
        c.signals.update(
            {
                "symbol_overlap": round(sym_overlap, 3),
                "path_overlap": round(path_overlap, 3),
                "body_overlap": round(body_overlap, 3),
                "kind_prior": kind_prior,
            }
        )
        c.score = min(1.0, score)


async def hybrid_search(
    session: AsyncSession,
    repo_id: uuid.UUID,
    q: ProcessedQuery,
    provider: EmbeddingProvider,
    *,
    top_k: int | None = None,
    language: str | None = None,
    path_prefix: str | None = None,
    mode: str = "hybrid",
    do_rerank: bool | None = None,
    total_chunks: int | None = None,
) -> SearchResult:
    s = get_settings()
    top_k = top_k or s.retrieval_top_k
    n = max(s.retrieval_candidates, top_k * 3)
    do_rerank = s.retrieval_rerank if do_rerank is None else do_rerank
    timings: dict[str, float] = {}
    if total_chunks is None:
        total_chunks = int(
            (
                await session.execute(text("SELECT count(*) FROM code_chunks WHERE repository_id = :r"), {"r": repo_id})
            ).scalar_one()
        )

    vec: list[tuple[uuid.UUID, float]] = []
    kw: list[tuple[uuid.UUID, float]] = []
    ex: list[tuple[uuid.UUID, float]] = []
    t0 = time.perf_counter()
    if mode in {"hybrid", "vector"}:
        qvec = await provider.embed_query(q.text)
        timings["embed_query"] = (time.perf_counter() - t0) * 1000
        t1 = time.perf_counter()
        vec = await _vector_candidates(session, repo_id, provider.model, qvec, n, language, path_prefix, total_chunks)
        timings["vector"] = (time.perf_counter() - t1) * 1000
    if mode in {"hybrid", "keyword"}:
        t1 = time.perf_counter()
        if q.tsquery_terms:
            kw = await _keyword_candidates(session, repo_id, q.tsquery_terms, n, language, path_prefix)
        timings["keyword"] = (time.perf_counter() - t1) * 1000
    if mode in {"hybrid", "keyword"}:
        ex = await _exact_candidates(session, repo_id, q, 20, language, path_prefix)

    # Reciprocal Rank Fusion
    k = s.retrieval_rrf_k
    fused: dict[uuid.UUID, dict[str, Any]] = {}

    def add(lst: list[tuple[uuid.UUID, float]], name: str, weight: float) -> None:
        for rank, (cid, val) in enumerate(lst, 1):
            e = fused.setdefault(cid, {"fusion": 0.0})
            e["fusion"] += weight / (k + rank)
            e[f"{name}_rank"] = rank
            e[f"{name}_score"] = val

    add(vec, "vector", 1.0)
    add(kw, "keyword", 1.0)
    add(ex, "exact", 1.5)
    if not fused:
        return SearchResult([], "none", timings, {"vector": 0, "keyword": 0, "exact": 0}, q)

    max_fusion = max(e["fusion"] for e in fused.values())
    chunks_by_id = await _load_chunks(session, list(fused))
    results: list[RetrievedChunk] = []
    for cid, e in fused.items():
        c = chunks_by_id.get(cid)
        if c is None:
            continue
        c.signals = {**e, "fusion": round(e["fusion"], 5), "fusion_norm": e["fusion"] / max_fusion}
        if "vector_score" in e:
            c.similarity = 1.0 - e["vector_score"]
            c.signals["vector_score"] = round(e["vector_score"], 4)
        if "keyword_score" in e:
            c.signals["keyword_score"] = round(e["keyword_score"], 4)
        c.score = c.signals["fusion_norm"]
        results.append(c)

    t2 = time.perf_counter()
    if do_rerank:
        rerank(results, q)
    timings["rerank"] = (time.perf_counter() - t2) * 1000
    results.sort(key=lambda c: (-c.score, c.file_path, c.start_line))

    # select top_k with a soft per-file cap so one large file cannot crowd out everything else
    picked: list[RetrievedChunk] = []
    per_file: dict[str, int] = {}
    for c in results:
        if per_file.get(c.file_path, 0) >= s.retrieval_max_per_file:
            continue
        picked.append(c)
        per_file[c.file_path] = per_file.get(c.file_path, 0) + 1
        if len(picked) >= top_k:
            break

    top = picked[:5]
    both = any("vector_rank" in c.signals and "keyword_rank" in c.signals for c in top)
    exact_hit = any(c.signals.get("exact_score", 0) >= 1.0 for c in top)
    evidence = "strong" if (both or exact_hit) else "weak"
    timings["total"] = (time.perf_counter() - t0) * 1000
    return SearchResult(picked, evidence, timings, {"vector": len(vec), "keyword": len(kw), "exact": len(ex)}, q)
