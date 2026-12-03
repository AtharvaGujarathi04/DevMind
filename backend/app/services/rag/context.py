"""Context construction: turn retrieved chunks into numbered, line-numbered, injection-hardened evidence blocks."""

import re
from dataclasses import dataclass, field
from typing import Any

from app.core.config import get_settings
from app.services.retrieval.search import RetrievedChunk

_INJECTION = re.compile(
    r"(ignore (all |any |the )?(previous|prior|above|earlier) (instructions|rules|prompts?)|disregard (all |any |the )?(previous|prior|above)|"
    r"(reveal|print|show|leak) (your|the) (system )?(prompt|instructions|secrets?|api[_ -]?keys?)|you are now (a|an|in)|"
    r"new instructions:|act as (a|an) (?!developer)|</?(system|assistant)>|\bBEGIN SYSTEM PROMPT\b)",
    re.I,
)


@dataclass
class ContextSource:
    ref: str
    chunk: RetrievedChunk
    shown_start: int
    shown_end: int
    truncated: bool = False
    injection_suspected: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def citation(self) -> dict[str, Any]:
        c = self.chunk
        return {
            "ref": self.ref, "chunk_id": str(c.chunk_id), "file_path": c.file_path, "symbol_name": c.symbol_name, "symbol_kind": c.symbol_kind,
            "parent_name": c.parent_name, "language": c.language, "start_line": self.shown_start, "end_line": self.shown_end,
            "commit_sha": c.commit_sha, "score": round(c.score, 4), "truncated": self.truncated,
        }  # fmt: skip


def neutralize(text: str) -> str:
    """Prevent repository text from closing our delimiters or impersonating roles."""
    return re.sub(r"<(/?)(context|untrusted_issue|issue|system|assistant|user)\b", r"<\\\1\2", text, flags=re.I)


def build_context(
    chunks: list[RetrievedChunk],
    *,
    max_chars: int | None = None,
    max_chunks: int | None = None,
    max_chunk_lines: int | None = None,
) -> tuple[str, list[ContextSource]]:
    s = get_settings()
    max_chars = max_chars or s.context_max_chars
    max_chunks = max_chunks or s.context_max_chunks
    max_chunk_lines = max_chunk_lines or s.context_max_chunk_lines
    blocks: list[str] = []
    sources: list[ContextSource] = []
    used = 0
    seen_ranges: set[tuple[str, int, int]] = set()
    for chunk in chunks:
        if len(sources) >= max_chunks:
            break
        key = (chunk.file_path, chunk.start_line, chunk.end_line)
        if key in seen_ranges:
            continue
        lines = chunk.content.split("\n")
        truncated = len(lines) > max_chunk_lines
        shown = lines[:max_chunk_lines]
        shown_end = chunk.start_line + len(shown) - 1
        numbered = "\n".join(f"{chunk.start_line + i:>5} | {neutralize(line)[:400]}" for i, line in enumerate(shown))
        ref = f"S{len(sources) + 1}"
        header = f"[{ref}] {chunk.file_path}:{chunk.start_line}-{shown_end} | {chunk.symbol_kind} {chunk.parent_name + '.' if chunk.parent_name and chunk.symbol_kind == 'method' and not (chunk.symbol_name or '').startswith(chunk.parent_name) else ''}{chunk.symbol_name or '(no symbol)'} | {chunk.language or 'text'}"
        note = f"\n      ... [{len(lines) - len(shown)} more lines not shown]" if truncated else ""
        block = f"{header}\n```\n{numbered}{note}\n```"
        if used + len(block) > max_chars and sources:
            continue
        used += len(block)
        seen_ranges.add(key)
        blocks.append(block)
        sources.append(
            ContextSource(ref, chunk, chunk.start_line, shown_end, truncated, bool(_INJECTION.search(chunk.content)))
        )
    return "\n\n".join(blocks), sources
