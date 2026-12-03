"""RAG orchestration:
query -> preprocess -> embed -> hybrid retrieval -> rerank -> context -> LLM -> citation validation -> structured response.
"""

import logging
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Repository
from app.services.embeddings.providers import EmbeddingProvider
from app.services.llm.base import LLMHandle
from app.services.rag.citations import ValidationResult, confidence_level, extract_mentions, validate_citations
from app.services.rag.context import ContextSource, build_context
from app.services.rag.prompts import CHAT_SYSTEM_PROMPT, chat_user_prompt
from app.services.retrieval.query import preprocess_query
from app.services.retrieval.search import RetrievedChunk, hybrid_search

logger = logging.getLogger(__name__)
_REF = re.compile(r"\s*\[S\d+(?:\s*[,;]\s*S\d+)*\]")


@dataclass
class HistoryTurn:
    role: str
    content: str
    symbols: list[str] | None = None


async def load_symbol_info(session: AsyncSession, chunk_ids: list) -> dict[Any, dict[str, Any]]:
    if not chunk_ids:
        return {}
    rows = (await session.execute(text(
        "SELECT c.id, s.signature, s.docstring, s.calls, s.qualified_name FROM code_chunks c LEFT JOIN code_symbols s ON s.id = c.symbol_id WHERE c.id = ANY(:ids)"
    ), {"ids": chunk_ids})).all()  # fmt: skip
    return {r[0]: {"signature": r[1], "docstring": r[2], "calls": r[3] or [], "qualified_name": r[4]} for r in rows}


async def validation_inputs(
    session: AsyncSession, repo_id, answer: str, sources: list[ContextSource]
) -> tuple[set[str], dict[str, int], set[str]]:
    rows = (
        await session.execute(
            text("SELECT path, line_count FROM repository_files WHERE repository_id = :r AND status = 'indexed'"),
            {"r": repo_id},
        )
    ).all()
    known_paths = {r[0] for r in rows}
    line_counts = {r[0]: r[1] for r in rows}
    mentions = extract_mentions(answer)
    known_symbols: set[str] = set()
    if mentions.symbols:
        res = await session.execute(
            text("SELECT DISTINCT name FROM code_symbols WHERE repository_id = :r AND name = ANY(:n)"),
            {"r": repo_id, "n": list(mentions.symbols)},
        )
        known_symbols = {r[0] for r in res}
    return known_paths, line_counts, known_symbols


def validate_against(
    answer: str,
    sources: list[ContextSource],
    known_paths: set[str],
    line_counts: dict[str, int],
    known_symbols: set[str],
) -> ValidationResult:
    valid = {s.ref: (s.chunk.file_path, s.shown_start, s.shown_end) for s in sources}
    context_text = "\n".join(
        s.chunk.content + " " + (s.chunk.symbol_name or "") + " " + (s.chunk.parent_name or "") for s in sources
    )
    return validate_citations(
        answer,
        valid_refs=valid,
        known_paths=known_paths,
        line_counts=line_counts,
        known_symbols=known_symbols,
        context_text=context_text,
    )


def extractive_answer(
    question: str, sources: list[ContextSource], info: dict[Any, dict[str, Any]], evidence: str
) -> str:
    """No-LLM development mode: a deterministic digest of the retrieved code. Clearly labelled; never presented as generated analysis."""
    head = "> **Local mode - no LLM provider configured.** This is an extractive result: the most relevant code DevMind retrieved for your question, not a generated explanation. Add a Groq/OpenAI key in *Settings* for synthesized answers.\n\n"
    if not sources:
        return (
            head
            + "**Insufficient evidence.** No indexed code matched this question. Try different keywords, or mention a function/file name."
        )
    lines = [head + f"**Most relevant code** (retrieval confidence: {evidence}):\n"]
    for s in sources[:6]:
        c = s.chunk
        meta = info.get(c.chunk_id, {})
        name = meta.get("qualified_name") or c.symbol_name or c.file_path
        lines.append(
            f"{s.ref[1:]}. **`{name}`** ({c.symbol_kind}) in `{c.file_path}` lines {s.shown_start}-{s.shown_end} [{s.ref}]"
        )
        if meta.get("docstring"):
            lines.append(f"   - {meta['docstring'].strip().splitlines()[0][:200]}")
        if meta.get("signature"):
            lines.append(f"   - signature: `{meta['signature'][:160]}`")
        if meta.get("calls"):
            lines.append("   - calls: " + ", ".join(f"`{x}`" for x in meta["calls"][:8]))
    return "\n".join(lines)


def _history_messages(history: list[HistoryTurn]) -> list[dict[str, str]]:
    msgs = []
    for turn in history[-(get_settings().chat_history_turns * 2) :]:
        content = _REF.sub("", turn.content)[:1500]  # old [S#] ids refer to evidence that is no longer in context
        msgs.append({"role": turn.role, "content": content})
    return msgs


async def run_rag(
    session: AsyncSession,
    repo: Repository,
    question: str,
    history: list[HistoryTurn],
    llm: LLMHandle,
    provider: EmbeddingProvider,
    *,
    top_k: int | None = None,
    stream: bool = True,
) -> AsyncIterator[dict[str, Any]]:
    """Async generator of events: status | sources | token | final. `final` always carries the validated, structured answer."""
    t_start = time.perf_counter()
    last_user = next((t.content for t in reversed(history) if t.role == "user"), None)
    last_symbols = next((t.symbols for t in reversed(history) if t.role == "assistant" and t.symbols), None)
    pq = preprocess_query(question, last_user_question=last_user, context_symbols=last_symbols)
    yield {
        "type": "status",
        "stage": "retrieving",
        "query": {"keywords": pq.keywords, "identifiers": pq.identifiers, "rewritten": pq.rewritten},
    }

    res = await hybrid_search(session, repo.id, pq, provider, top_k=top_k, total_chunks=repo.chunk_count)
    context, sources = build_context(res.chunks)
    info = await load_symbol_info(session, [s.chunk.chunk_id for s in sources])
    citations_all = [s.citation() for s in sources]
    yield {"type": "sources", "sources": citations_all, "evidence": res.evidence}

    warnings: list[str] = []
    if any(s.injection_suspected for s in sources):
        flagged = [s.ref for s in sources if s.injection_suspected]
        warnings.append(
            f"Possible prompt-injection text found in retrieved source ({', '.join(flagged)}); it was treated as data, not instructions."
        )

    t_llm = time.perf_counter()
    answer = ""
    usage: dict[str, Any] = {}
    if llm.client is None:
        answer = extractive_answer(question, sources, info, res.evidence)
        if stream:
            for para in re.split(r"(?<=\n)", answer):
                yield {"type": "token", "text": para}
    else:
        messages = [
            {"role": "system", "content": CHAT_SYSTEM_PROMPT},
            *_history_messages(history),
            {
                "role": "user",
                "content": chat_user_prompt(
                    repo_name=repo.full_name,
                    commit_sha=repo.head_sha,
                    evidence=res.evidence,
                    context=context,
                    question=question,
                ),
            },
        ]
        yield {"type": "status", "stage": "generating"}
        if stream:
            parts: list[str] = []
            async for tok in llm.client.stream(messages):
                parts.append(tok)
                yield {"type": "token", "text": tok}
            answer = "".join(parts)
        else:
            r = await llm.client.complete(messages)
            answer, usage = r.text, r.usage
    llm_ms = (time.perf_counter() - t_llm) * 1000

    known_paths, line_counts, known_symbols = await validation_inputs(session, repo.id, answer, sources)
    v = validate_against(answer, sources, known_paths, line_counts, known_symbols)
    warnings = v.warnings + warnings
    cited = [s for s in sources if s.ref in v.cited_refs]
    cited.sort(key=lambda s: v.cited_refs.index(s.ref))
    other = [s for s in sources if s.ref not in v.cited_refs]
    if llm.client is not None and not v.cited_refs and not v.insufficient_evidence:
        warnings.append("The answer contains no citations to retrieved code; treat it as unverified.")
    confidence = confidence_level(res.evidence, v)
    if llm.client is None:
        confidence = "low" if res.evidence != "strong" else "medium"

    yield {
        "type": "final",
        "answer": v.answer,
        "citations": [s.citation() for s in cited],
        "retrieved_sources": [s.citation() for s in other],
        "warnings": warnings,
        "confidence": confidence,
        "evidence": res.evidence,
        "insufficient_evidence": v.insufficient_evidence,
        "validation": {"checked": v.checked, "unsupported": v.unsupported, "invalid_refs": v.invalid_refs, "unverified_paths": v.unverified_paths, "unverified_symbols": v.unverified_symbols, "bad_lines": v.bad_lines},
        "meta": {
            "llm": llm.describe(), "usage": usage, "query": {"keywords": pq.keywords, "identifiers": pq.identifiers, "paths": pq.paths, "rewritten": pq.rewritten, "expansions": pq.expansions},
            "retrieval": {"candidates": res.candidate_counts, "timings_ms": {k: round(x, 1) for k, x in res.timings_ms.items()}},
            "timings_ms": {"llm": round(llm_ms, 1), "total": round((time.perf_counter() - t_start) * 1000, 1)},
            "commit_sha": repo.head_sha, "mode": "extractive" if llm.client is None else "llm",
        },
    }  # fmt: skip


_ = RetrievedChunk  # re-export for type users
