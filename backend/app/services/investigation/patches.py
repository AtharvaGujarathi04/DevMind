"""Turn an LLM patch proposal into a verifiable, reviewable diff. Nothing here modifies the repository or executes code."""

import difflib
import re
from dataclasses import dataclass

from app.services.parsing.treesitter_parser import has_syntax_errors

_GUTTER = re.compile(r"^\s*\d{1,6}\s\|\s?")


def strip_gutter(code: str) -> str:
    """Models sometimes copy the `  12 | ` line-number gutter from the context block; remove it."""
    lines = code.split("\n")
    nonblank = [ln for ln in lines if ln.strip()]
    if nonblank and all(_GUTTER.match(ln) for ln in nonblank):
        lines = [_GUTTER.sub("", ln) for ln in lines]
    return "\n".join(lines)


def _indent(line: str) -> str:
    return line[: len(line) - len(line.lstrip())]


@dataclass
class PatchResult:
    anchored: bool
    start_line: int | None = None
    end_line: int | None = None
    diff: str = ""
    new_content: str | None = None
    match_mode: str | None = None  # exact | whitespace-insensitive
    syntax_check: str = "not_checked"  # ok | failed | not_checked
    syntax_detail: str | None = None


def build_patch(path: str, language: str | None, file_content: str, original: str, proposed: str) -> PatchResult:
    original = strip_gutter(original).strip("\n")
    proposed = strip_gutter(proposed).strip("\n")
    if not original.strip():
        return PatchResult(anchored=False)
    file_lines = file_content.split("\n")
    orig_lines = original.split("\n")
    n = len(orig_lines)
    start = mode = None
    # 1) exact line-sequence match
    for i in range(len(file_lines) - n + 1):
        if file_lines[i : i + n] == orig_lines:
            start, mode = i, "exact"
            break
    # 2) whitespace-insensitive match
    if start is None:
        norm = [ln.strip() for ln in orig_lines]
        for i in range(len(file_lines) - n + 1):
            if [ln.strip() for ln in file_lines[i : i + n]] == norm:
                start, mode = i, "whitespace-insensitive"
                break
    if start is None:
        return PatchResult(anchored=False)

    new_lines = proposed.split("\n")
    if mode == "whitespace-insensitive":
        delta_from, delta_to = _indent(orig_lines[0]), _indent(file_lines[start])
        if delta_from != delta_to and delta_from == "":
            new_lines = [delta_to + ln if ln.strip() else ln for ln in new_lines]
    patched_lines = file_lines[:start] + new_lines + file_lines[start + n :]
    new_content = "\n".join(patched_lines)
    diff = "".join(
        difflib.unified_diff(
            [ln + "\n" for ln in file_lines],
            [ln + "\n" for ln in patched_lines],
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
            n=3,
        )
    )
    result = PatchResult(True, start + 1, start + n, diff, new_content, mode)
    if language:
        before = has_syntax_errors(file_content, language, path)
        after = has_syntax_errors(new_content, language, path)
        if after is None:
            result.syntax_check = "not_checked"
        elif after and not before:
            result.syntax_check, result.syntax_detail = "failed", "The patched file no longer parses."
        else:
            result.syntax_check = "ok"
            result.syntax_detail = "The patched file parses (syntax only; behaviour is NOT verified)."
    return result
