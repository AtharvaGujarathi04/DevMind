"""GitHub issue investigation:
issue -> signals -> multi-query retrieval -> symbol-relationship expansion -> LLM JSON report ->
server-side validation (refs, paths, patch anchoring, syntax) -> persisted report + evidence.
"""

import asyncio
import json
import logging
import re
import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError, NotFoundError
from app.db.session import get_sessionmaker
from app.models import Investigation, InvestigationEvidence, Repository, User
from app.services.embeddings.providers import get_embedding_provider
from app.services.github.client import GitHubClient
from app.services.github.urls import IssueRef
from app.services.investigation.patches import build_patch
from app.services.investigation.report import INVESTIGATION_SYSTEM_PROMPT, LLMReport
from app.services.investigation.signals import IssueSignals, build_queries, extract_signals
from app.services.llm.base import LLMHandle
from app.services.llm.resolve import resolve_llm
from app.services.rag.context import ContextSource, build_context, neutralize
from app.services.retrieval.query import preprocess_query
from app.services.retrieval.search import RetrievedChunk, hybrid_search

logger = logging.getLogger(__name__)
_INJECTION = re.compile(
    r"(ignore (all |any )?(previous|prior|above) (instructions|rules)|reveal (your|the) (system )?(prompt|secrets?|api[_ -]?keys?)|you are now)",
    re.I,
)
_tasks: set[asyncio.Task] = set()

STEPS = [
    ("fetch_issue", "Fetch issue from GitHub"),
    ("extract_signals", "Extract errors, symbols and keywords"),
    ("retrieve_code", "Retrieve relevant code"),
    ("expand_relations", "Explore related functions"),
    ("analyze", "Analyze with LLM"),
    ("validate", "Validate evidence and patches"),
]


async def _step(session: AsyncSession, inv: Investigation, name: str, status: str, detail: str | None = None) -> None:
    steps = [s for s in (inv.steps or []) if s["name"] != name]
    label = dict(STEPS)[name]
    steps.append(
        {"name": name, "label": label, "status": status, "detail": detail, "at": datetime.now(UTC).isoformat()}
    )
    order = [n for n, _ in STEPS]
    inv.steps = sorted(steps, key=lambda s: order.index(s["name"]))
    await session.commit()


async def fetch_issue(client: GitHubClient, ref: IssueRef) -> dict[str, Any]:
    data = await client.get_issue(ref.repo.owner, ref.repo.name, ref.number)
    if "pull_request" in data:
        raise NotFoundError(f"#{ref.number} is a pull request, not an issue")
    comments = (
        await client.get_issue_comments(ref.repo.owner, ref.repo.name, ref.number, limit=10)
        if data.get("comments")
        else []
    )
    return {
        "number": data["number"], "title": data.get("title") or "", "body": (data.get("body") or "")[:8000], "state": data.get("state"),
        "labels": [lbl["name"] if isinstance(lbl, dict) else str(lbl) for lbl in data.get("labels", [])], "author": (data.get("user") or {}).get("login"),
        "url": data.get("html_url") or ref.url, "created_at": data.get("created_at"),
        "comments": [{"author": (c.get("user") or {}).get("login"), "body": (c.get("body") or "")[:1500]} for c in comments],
    }  # fmt: skip


async def expand_relations(
    session: AsyncSession, repo_id: UUID, chunks: list[RetrievedChunk], limit: int = 4
) -> list[RetrievedChunk]:
    """Add callees/callers of the top function-like chunks (symbol relationship exploration)."""
    have = {c.chunk_id for c in chunks}
    names = [c.symbol_name for c in chunks[:3] if c.symbol_name and c.symbol_kind in {"function", "method"}]
    if not names:
        return []
    rows = (await session.execute(text(
        """
        (SELECT DISTINCT ON (ch.id) ch.id, 'callee' AS rel, callee.name FROM code_symbols src
           JOIN code_symbols callee ON callee.repository_id = src.repository_id AND callee.kind IN ('function','method')
                AND callee.name <> src.name AND src.calls ? callee.name
           JOIN code_chunks ch ON ch.symbol_id = callee.id
         WHERE src.repository_id = :r AND src.name = ANY(:names) ORDER BY ch.id, ch.part LIMIT :lim)
        UNION ALL
        (SELECT DISTINCT ON (ch.id) ch.id, 'caller' AS rel, caller.name FROM code_symbols tgt
           JOIN code_symbols caller ON caller.repository_id = tgt.repository_id AND caller.calls ? tgt.name AND caller.name <> tgt.name
           JOIN code_chunks ch ON ch.symbol_id = caller.id
         WHERE tgt.repository_id = :r AND tgt.name = ANY(:names) ORDER BY ch.id, ch.part LIMIT :lim)
        """), {"r": repo_id, "names": names, "lim": limit})).all()  # fmt: skip
    ids = [r[0] for r in rows if r[0] not in have][: limit * 2]
    if not ids:
        return []
    from app.services.retrieval.search import _load_chunks

    loaded = await _load_chunks(session, ids)
    rel = {r[0]: r[1] for r in rows}
    out = []
    for cid in ids:
        c = loaded.get(cid)
        if c:
            c.score = 0.05
            c.signals = {"relation": rel[cid], "fusion_norm": 0.0}
            out.append(c)
    return out[: limit * 2 - 0]


async def retrieve_for_issue(
    session: AsyncSession, repo: Repository, title: str, body: str, sig: IssueSignals, top_k: int = 10
) -> tuple[list[RetrievedChunk], dict[UUID, str]]:
    provider = get_embedding_provider()
    best: dict[UUID, RetrievedChunk] = {}
    provenance: dict[UUID, str] = {}
    for label, q in build_queries(title, body, sig):
        res = await hybrid_search(
            session, repo.id, preprocess_query(q), provider, top_k=top_k, total_chunks=repo.chunk_count
        )
        for c in res.chunks:
            if c.chunk_id not in best or c.score > best[c.chunk_id].score:
                best[c.chunk_id] = c
                provenance[c.chunk_id] = f"{label}: {q[:120]}"
    # stack frames from the issue are strong evidence when the file exists in this repository
    for fr in sig.stack_frames[:6]:
        res = await hybrid_search(
            session,
            repo.id,
            preprocess_query(f"`{fr['function']}` {fr['file']}" if fr.get("function") else fr["file"]),
            provider,
            top_k=3,
            mode="keyword",
            total_chunks=repo.chunk_count,
        )
        for c in res.chunks:
            if c.file_path.endswith(fr["file"].lstrip("./")) or fr["file"].endswith(c.file_path):
                c.score = min(1.0, c.score + 0.25)
                if c.chunk_id not in best or c.score > best[c.chunk_id].score:
                    best[c.chunk_id] = c
                    provenance[c.chunk_id] = f"stack frame: {fr['file']}:{fr['line']}"
    ranked = sorted(best.values(), key=lambda c: (-c.score, c.file_path, c.start_line))[:top_k]
    return ranked, provenance


def _issue_block(issue: dict[str, Any]) -> str:
    parts = [
        f"Title: {issue['title']}",
        f"Labels: {', '.join(issue['labels']) or '(none)'}",
        f"State: {issue['state']}",
        "",
        "Body:",
        issue["body"] or "(empty)",
    ]
    for i, c in enumerate(issue["comments"][:6], 1):
        parts += ["", f"Comment {i} by {c['author']}:", c["body"]]
    return neutralize("\n".join(parts))


def _extract_json(text_: str) -> dict[str, Any]:
    t = text_.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    start, end = t.find("{"), t.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object found")
    return json.loads(t[start : end + 1])


async def _llm_report(
    llm: LLMHandle, issue: dict[str, Any], sig: IssueSignals, context: str, repo: Repository, evidence: str
) -> tuple[LLMReport, dict[str, Any]]:
    assert llm.client is not None
    user = (
        f"Repository: {repo.full_name} @ {(repo.head_sha or '')[:10]}\nRetrieval confidence: {evidence}\n\n"
        f"<untrusted_issue>\n{_issue_block(issue)}\n</untrusted_issue>\n\n"
        f"Extracted signals (heuristic): errors={sig.error_messages[:3]}, identifiers={sig.identifiers[:8]}, paths={sig.file_paths[:5]}\n\n"
        f"<context>\n{context or '(no relevant code was retrieved)'}\n</context>\n\nProduce the JSON report now."
    )
    messages = [{"role": "system", "content": INVESTIGATION_SYSTEM_PROMPT}, {"role": "user", "content": user}]
    usage: dict[str, Any] = {}
    last_err = ""
    for attempt in range(2):
        r = await llm.client.complete(messages, json_mode=True, max_tokens=4096, temperature=0.1)
        usage = r.usage
        try:
            return LLMReport.model_validate(_extract_json(r.text)), usage
        except (ValueError, ValidationError) as exc:
            last_err = str(exc)[:400]
            logger.warning("Investigation LLM output invalid (attempt %d): %s", attempt + 1, last_err)
            messages = [
                *messages,
                {"role": "assistant", "content": r.text[:6000]},
                {
                    "role": "user",
                    "content": f"Your output was not valid for the required schema ({last_err}). Return ONLY the corrected JSON object.",
                },
            ]
    raise AppError(f"The LLM did not return a valid investigation report ({last_err})")


def _local_report(issue: dict[str, Any], sig: IssueSignals, sources: list[ContextSource], evidence: str) -> LLMReport:
    """No-LLM mode: a heuristic digest built only from retrieved facts. No root causes, patches or tests are invented."""
    from app.services.investigation.report import Component, RelevantFile

    by_dir: dict[str, list[str]] = {}
    for s in sources:
        by_dir.setdefault(s.chunk.file_path.rsplit("/", 1)[0] if "/" in s.chunk.file_path else ".", []).append(
            s.chunk.file_path
        )
    steps = []
    for e in sig.error_messages[:2]:
        steps.append(f"Reproduce the reported failure and confirm the message: `{e[:140]}`")
    for s in sources[:4]:
        steps.append(
            f"Read `{s.chunk.symbol_name or s.chunk.file_path}` in `{s.chunk.file_path}` lines {s.shown_start}-{s.shown_end} [{s.ref}] and check how it handles the reported scenario."
        )
    return LLMReport(
        issue_summary=f"{issue['title']} (taken verbatim from the issue; no LLM summary in local mode).",
        affected_components=[Component(name=d, description="Directory containing retrieved code", files=list(dict.fromkeys(fs))) for d, fs in by_dir.items()],
        relevant_files=[RelevantFile(path=s.chunk.file_path, reason=f"Retrieved for the issue ({s.chunk.symbol_kind} {s.chunk.symbol_name or ''})".strip(), refs=[s.ref]) for s in sources[:8]],
        debugging_steps=steps,
        limitations=["Local mode: no LLM provider is configured, so no root-cause analysis, patches or tests were generated. Only retrieved code is shown."],
        overall_confidence="low",
    )  # fmt: skip


async def _validate_report(
    session: AsyncSession, repo: Repository, report: LLMReport, sources: list[ContextSource], llm_mode: bool
) -> dict[str, Any]:
    refs = {s.ref: s for s in sources}
    files = {
        r[0]: r
        for r in (
            await session.execute(
                text(
                    "SELECT path, language, content FROM repository_files WHERE repository_id = :r AND status = 'indexed'"
                ),
                {"r": repo.id},
            )
        ).all()
    }
    warnings: list[str] = []

    def good_refs(rs: list[str], where: str) -> list[str]:
        ok = [r for r in dict.fromkeys(rs) if r in refs]
        if len(ok) != len(set(rs)):
            warnings.append(
                f"{where}: removed citation(s) that do not match retrieved evidence ({', '.join(sorted(set(rs) - set(ok)))})."
            )
        return ok

    out: dict[str, Any] = {
        "issue_summary": report.issue_summary,
        "debugging_steps": report.debugging_steps[:12],
        "overall_confidence": report.overall_confidence,
    }
    out["affected_components"] = []
    for c in report.affected_components:
        keep = [f for f in c.files if f in files]
        if len(keep) != len(c.files):
            warnings.append(f"Component '{c.name}': dropped file path(s) not present in the repository index.")
        out["affected_components"].append({"name": c.name, "description": c.description, "files": keep})
    out["relevant_files"] = []
    for rf in report.relevant_files:
        if rf.path not in files:
            warnings.append(f"Dropped relevant file `{rf.path}`: not found in the indexed repository.")
            continue
        out["relevant_files"].append(
            {"path": rf.path, "reason": rf.reason, "refs": good_refs(rf.refs, f"File {rf.path}")}
        )

    out["root_causes"] = []
    strong_support = sum(1 for s in sources if s.chunk.score >= 0.5) >= 1
    for rc in report.root_causes:
        rs = good_refs(rc.refs, "Root cause")
        conf = rc.confidence
        if not rs:
            conf = "low"
            warnings.append(
                "A root-cause hypothesis has no valid code citation; it is shown as low-confidence speculation."
            )
        elif conf == "high" and not strong_support:
            conf = "medium"
        out["root_causes"].append(
            {
                "description": rc.description,
                "reasoning": rc.reasoning,
                "confidence": conf,
                "refs": rs,
                "status": "hypothesis_unverified" if rs else "speculation_no_evidence",
            }
        )

    out["proposed_patches"] = []
    for p in report.proposed_patches[:5]:
        f = files.get(p.file_path)
        ref = p.ref if p.ref in refs else None
        if f is None:
            warnings.append(f"Dropped patch '{p.title}': target file `{p.file_path}` is not in the repository index.")
            continue
        res = build_patch(p.file_path, f[1], f[2] or "", p.original_code, p.proposed_code)
        if not res.anchored:
            warnings.append(
                f"Patch '{p.title}': the quoted original code was not found verbatim in `{p.file_path}`; it cannot be applied as written."
            )
        out["proposed_patches"].append({
            "title": p.title, "file_path": p.file_path, "ref": ref, "original_code": p.original_code, "proposed_code": p.proposed_code, "explanation": p.explanation,
            "risks": p.risks, "anchored": res.anchored, "start_line": res.start_line, "end_line": res.end_line, "diff": res.diff, "match_mode": res.match_mode,
            "syntax_check": res.syntax_check, "syntax_detail": res.syntax_detail, "status": "proposed_unverified", "applied": False, "tests_run": False,
        })  # fmt: skip
        if res.syntax_check == "failed":
            warnings.append(f"Patch '{p.title}' makes `{p.file_path}` fail to parse; do not apply it.")

    out["suggested_tests"] = []
    for t in report.suggested_tests[:5]:
        syntax = "not_checked"
        if (t.file_path or "").endswith(".py"):
            from app.services.parsing.treesitter_parser import has_syntax_errors

            syntax = "failed" if has_syntax_errors(t.code, "python") else "ok"
            if syntax == "failed":
                warnings.append(f"Suggested test '{t.title}' is not syntactically valid Python.")
        out["suggested_tests"].append(
            {
                "title": t.title,
                "file_path": t.file_path,
                "framework": t.framework,
                "code": t.code,
                "covers": t.covers,
                "syntax_check": syntax,
                "status": "suggested_not_run",
            }
        )

    limits = list(report.limitations)
    limits.append(
        "No code was executed and no tests were run: root causes are unverified hypotheses and patches are unapplied proposals."
    )
    if not llm_mode:
        out["overall_confidence"] = "low"
    out["limitations"] = limits
    out["warnings"] = warnings
    return out


async def investigate(inv_id: UUID) -> None:
    async with get_sessionmaker()() as session:
        inv = await session.get(Investigation, inv_id)
        if inv is None:
            return
        repo = await session.get(Repository, inv.repository_id)
        user = await session.get(User, inv.user_id)
        assert repo and user
        llm = await resolve_llm(session, user)
        try:
            await _run(session, inv, repo, llm)
        except Exception as exc:
            await session.rollback()
            inv = await session.get(Investigation, inv_id)
            assert inv
            msg = exc.message if isinstance(exc, AppError) else f"Unexpected error: {type(exc).__name__}"
            if not isinstance(exc, AppError):
                logger.exception("Investigation %s crashed", inv_id)
            running = next((s["name"] for s in (inv.steps or []) if s["status"] == "running"), None)
            if running:
                await _step(session, inv, running, "failed", msg[:300])
            inv.status, inv.error = "failed", msg[:1000]
            await session.commit()
        finally:
            if llm.client is not None:
                await llm.client.aclose()


async def _run(session: AsyncSession, inv: Investigation, repo: Repository, llm: LLMHandle) -> None:
    t0 = time.perf_counter()
    await _step(session, inv, "fetch_issue", "running")
    async with GitHubClient() as gh:
        issue = await fetch_issue(gh, IssueRef(_ref(repo), inv.issue_number))
    inv.issue_snapshot, inv.issue_title = issue, issue["title"][:1000]
    await _step(
        session,
        inv,
        "fetch_issue",
        "done",
        f'#{issue["number"]} "{issue["title"][:80]}" with {len(issue["comments"])} comment(s)',
    )

    await _step(session, inv, "extract_signals", "running")
    sig = extract_signals(issue["title"], issue["body"], [c["body"] for c in issue["comments"]])
    inv.issue_snapshot = {
        **issue,
        "signals": sig.to_dict(),
        "injection_suspected": bool(_INJECTION.search(_issue_block(issue))),
    }
    await _step(
        session,
        inv,
        "extract_signals",
        "done",
        f"{len(sig.error_messages)} error line(s), {len(sig.stack_frames)} stack frame(s), {len(sig.identifiers)} identifier(s)",
    )

    await _step(session, inv, "retrieve_code", "running")
    chunks, provenance = await retrieve_for_issue(session, repo, issue["title"], issue["body"], sig)
    await _step(session, inv, "retrieve_code", "done", f"{len(chunks)} relevant chunk(s)")

    await _step(session, inv, "expand_relations", "running")
    related = await expand_relations(session, repo.id, chunks)
    for c in related:
        provenance[c.chunk_id] = f"related ({c.signals['relation']}) of a top result"
    context, sources = build_context(
        [*chunks, *related],
        max_chars=get_settings().context_max_chars,
        max_chunks=get_settings().context_max_chunks + 4,
    )
    await _step(
        session,
        inv,
        "expand_relations",
        "done",
        f"{len(related)} related function(s) added; {len(sources)} blocks in context",
    )

    evidence = (
        "none"
        if not chunks
        else "strong"
        if any(
            c.signals.get("exact_score", 0) >= 1.0 or ("vector_rank" in c.signals and "keyword_rank" in c.signals)
            for c in chunks[:5]
        )
        else "weak"
    )
    await _step(session, inv, "analyze", "running", None if llm.client else "Local mode: no LLM configured")
    usage: dict[str, Any] = {}
    if llm.client is None:
        report = _local_report(issue, sig, sources, evidence)
    else:
        report, usage = await _llm_report(llm, issue, sig, context, repo, evidence)
    await _step(
        session, inv, "analyze", "done", f"{llm.provider}/{llm.model}" if llm.client else "heuristic digest (no LLM)"
    )

    await _step(session, inv, "validate", "running")
    final = await _validate_report(session, repo, report, sources, llm.client is not None)
    if inv.issue_snapshot.get("injection_suspected"):
        final["warnings"].append(
            "The issue text contains instruction-like content (possible prompt injection); it was treated as data."
        )
    final["evidence_strength"] = evidence
    final["mode"] = "llm" if llm.client else "extractive"
    final["signals"] = sig.to_dict()
    final["meta"] = {
        "llm": llm.describe(),
        "usage": usage,
        "commit_sha": repo.head_sha,
        "duration_ms": round((time.perf_counter() - t0) * 1000),
    }

    await session.execute(delete(InvestigationEvidence).where(InvestigationEvidence.investigation_id == inv.id))
    for s in sources:
        c = s.chunk
        session.add(InvestigationEvidence(
            investigation_id=inv.id, chunk_id=c.chunk_id, ref=s.ref, file_path=c.file_path, symbol_name=c.symbol_name, start_line=s.shown_start, end_line=s.shown_end,
            commit_sha=c.commit_sha, snippet=c.content[:6000], score=c.score, retrieval_query=provenance.get(c.chunk_id),
        ))  # fmt: skip
    final["evidence"] = [
        {
            **s.citation(),
            "retrieval_query": provenance.get(s.chunk.chunk_id),
            "relation": s.chunk.signals.get("relation"),
        }
        for s in sources
    ]
    inv.report, inv.status, inv.commit_sha = final, "completed", repo.head_sha
    inv.llm_provider, inv.llm_model = (llm.provider, llm.model) if llm.client else (None, None)
    await _step(session, inv, "validate", "done", f"{len(final['warnings'])} warning(s)")


def _ref(repo: Repository):
    from app.services.github.urls import RepoRef

    return RepoRef(repo.gh_owner, repo.name)


def enqueue_investigation(inv_id: UUID) -> asyncio.Task:
    task = asyncio.create_task(investigate(inv_id), name=f"investigate-{inv_id}")
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


async def recover_interrupted_investigations() -> int:
    """Investigations run as in-process tasks, so any still `running` at startup were cut off by a restart.
    They are not resumed (the issue/LLM context is gone); mark them failed so the UI stops polling and says why."""
    async with get_sessionmaker()() as session:
        rows = (await session.scalars(select(Investigation).where(Investigation.status == "running"))).all()
        for inv in rows:
            inv.status = "failed"
            inv.error = "Interrupted by a server restart. Start the investigation again."
            inv.steps = [
                {**st, "status": "failed", "detail": "Interrupted by a server restart"}
                if st["status"] == "running"
                else st
                for st in (inv.steps or [])
            ]
        await session.commit()
        return len(rows)


async def drain() -> None:
    while _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)


_ = select
