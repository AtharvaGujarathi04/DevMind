"""AST-aware chunking with a safe line-aware fallback.

Chunks are exact, contiguous line ranges of the source file, so citations always map back to real lines:
  * each function/method is a chunk (decorators/doc-comments included)
  * a class contributes a header chunk (declaration, doc, fields up to the first member)
  * code outside any symbol (imports, constants, scripts) becomes module-level chunks
  * oversize units are split at blank lines into numbered parts
  * unparsable / unsupported files use a line-window (or Markdown-heading) fallback
"""

import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from app.services.parsing.types import ParsedFile, ParsedSymbol

_TRIVIAL = re.compile(r"^[\s{}()\[\];,]*$")
_WORDY = re.compile(r"\w{3,}")
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


@dataclass
class ChunkSpec:
    symbol_name: str | None
    qualified_name: str | None
    symbol_kind: str
    parent_name: str | None
    start_line: int
    end_line: int
    content: str
    part: int = 1
    parts_total: int = 1
    method: str = "ast"
    docstring: str | None = None
    signature: str | None = None
    symbol_index: int | None = None  # index into ParsedFile.symbols


@dataclass
class ChunkLimits:
    max_lines: int = 120
    max_chars: int = 6000
    fallback_lines: int = 60
    fallback_overlap: int = 8


def _split_lines(source: str) -> list[str]:
    lines = source.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _split_range(lines: list[str], start: int, end: int, lim: ChunkLimits) -> list[tuple[int, int]]:
    """Split inclusive 1-based [start, end] into windows <= limits, preferring blank-line boundaries."""
    out: list[tuple[int, int]] = []
    cur = start
    while cur <= end:
        win_end = cur
        chars = 0
        while (
            win_end <= end and (win_end - cur) < lim.max_lines and chars + len(lines[win_end - 1]) + 1 <= lim.max_chars
        ):
            chars += len(lines[win_end - 1]) + 1
            win_end += 1
        win_end = max(win_end - 1, cur)  # inclusive end of the window; always makes progress
        if win_end < end:
            lo = cur + (win_end - cur) * 6 // 10
            cut = next((i for i in range(win_end, lo, -1) if not lines[i - 1].strip()), None)
            if cut is not None:
                win_end = cut
        out.append((cur, win_end))
        cur = win_end + 1
    return out


def _trim(lines: list[str], s: int, e: int) -> tuple[int, int] | None:
    while s <= e and not lines[s - 1].strip():
        s += 1
    while e >= s and not lines[e - 1].strip():
        e -= 1
    return (s, e) if s <= e else None


def _meaningful(lines: list[str], s: int, e: int) -> bool:
    return any(_WORDY.search(lines[i - 1]) for i in range(s, e + 1)) and not all(
        _TRIVIAL.match(lines[i - 1]) for i in range(s, e + 1)
    )


def _emit(specs: list[ChunkSpec], lines: list[str], s: int, e: int, lim: ChunkLimits, **meta) -> None:
    trimmed = _trim(lines, s, e)
    if not trimmed:
        return
    s, e = trimmed
    windows = _split_range(lines, s, e, lim)
    windows = [w for w in (_trim(lines, a, b) for a, b in windows) if w]
    for n, (a, b) in enumerate(windows, 1):
        specs.append(
            ChunkSpec(
                start_line=a, end_line=b, content="\n".join(lines[a - 1 : b]), part=n, parts_total=len(windows), **meta
            )
        )


def chunk_parsed(source: str, path: str, parsed: ParsedFile, lim: ChunkLimits) -> list[ChunkSpec]:
    lines = _split_lines(source)
    if not lines:
        return []
    n = len(lines)
    syms = [(i, s) for i, s in enumerate(parsed.symbols) if 1 <= s.leading_start <= s.end_line <= n]
    syms.sort(key=lambda t: (t[1].leading_start, -t[1].end_line))

    # containment tree: each symbol's parent is the smallest symbol that contains it
    children: dict[int, list[int]] = {i: [] for i, _ in syms}
    top: list[int] = []
    stack: list[tuple[int, ParsedSymbol]] = []
    for i, s in syms:
        while stack and not (stack[-1][1].leading_start <= s.leading_start and s.end_line <= stack[-1][1].end_line):
            stack.pop()
        (children[stack[-1][0]] if stack else top).append(i)
        stack.append((i, s))

    specs: list[ChunkSpec] = []
    covered = [False] * (n + 2)
    module_stem = PurePosixPath(path).stem

    def meta(i: int, kind: str | None = None) -> dict:
        s = parsed.symbols[i]
        return dict(
            symbol_name=s.name, qualified_name=s.qualified_name, symbol_kind=kind or s.kind, parent_name=s.parent,
            method=parsed.method, docstring=s.docstring, signature=s.signature, symbol_index=i,
        )  # fmt: skip

    def emit_symbol(i: int) -> None:
        s = parsed.symbols[i]
        kids = sorted(children[i], key=lambda k: parsed.symbols[k].leading_start)
        # owned segments = symbol range minus children ranges
        segments: list[tuple[int, int]] = []
        cur = s.leading_start
        for k in kids:
            ks = parsed.symbols[k]
            if ks.leading_start > cur:
                segments.append((cur, ks.leading_start - 1))
            cur = max(cur, ks.end_line + 1)
        if cur <= s.end_line:
            segments.append((cur, s.end_line))
        for a in range(s.leading_start, s.end_line + 1):
            covered[a] = True
        for idx, (a, b) in enumerate(segments):
            if idx > 0 and not _meaningful(lines, a, b):
                continue
            kind = None if idx == 0 else "class_body"
            _emit(specs, lines, a, b, lim, **meta(i, kind))
        for k in kids:
            emit_symbol(k)

    for i in top:
        emit_symbol(i)

    # module-level gaps
    gap_start: int | None = None
    for ln in range(1, n + 2):
        if ln <= n and not covered[ln]:
            gap_start = gap_start or ln
        elif gap_start is not None:
            if _meaningful(lines, gap_start, ln - 1):
                _emit(
                    specs, lines, gap_start, ln - 1, lim, symbol_name=module_stem, qualified_name=module_stem,
                    symbol_kind="module", parent_name=None, method=parsed.method,
                )  # fmt: skip
            gap_start = None

    specs.sort(key=lambda c: (c.start_line, c.end_line))
    return specs


def chunk_fallback(source: str, language: str | None, lim: ChunkLimits) -> list[ChunkSpec]:
    """Line-aware fallback: Markdown by heading, everything else in overlapping line windows."""
    lines = _split_lines(source)
    if not lines:
        return []
    specs: list[ChunkSpec] = []
    if language in {"markdown", "rst"}:
        sections: list[tuple[int, int, str | None]] = []
        start, title, in_code = 1, None, False
        for i, line in enumerate(lines, 1):
            if line.lstrip().startswith("```"):
                in_code = not in_code
            m = None if in_code else _HEADING.match(line)
            if m and i > start:
                sections.append((start, i - 1, title))
                start, title = i, m.group(2)
            elif m:
                title = m.group(2)
        sections.append((start, len(lines), title))
        for a, b, t in sections:
            _emit(
                specs,
                lines,
                a,
                b,
                lim,
                symbol_name=t,
                qualified_name=t,
                symbol_kind="section",
                parent_name=None,
                method="fallback",
            )
        return specs

    step = max(1, lim.fallback_lines - lim.fallback_overlap)
    lim2 = ChunkLimits(max_lines=lim.fallback_lines, max_chars=lim.max_chars)
    pos, total = 1, len(lines)
    idx = 0
    while pos <= total:
        end = min(total, pos + lim.fallback_lines - 1)
        trimmed = _trim(lines, pos, end)
        if trimmed:
            for a, b in _split_range(lines, trimmed[0], trimmed[1], lim2)[:1]:
                specs.append(
                    ChunkSpec(None, None, "text_block", None, a, b, "\n".join(lines[a - 1 : b]), method="fallback")
                )
                end = b
        idx += 1
        if end >= total:
            break
        pos = max(pos + 1, end + 1 - lim.fallback_overlap) if end - pos + 1 >= step else end + 1
    return specs
