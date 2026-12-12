"""Citation and claim validation for LLM answers.

Guarantees on the returned answer:
  * every `[S#]` marker refers to evidence that was actually retrieved and shown to the model (others are stripped);
  * every file path / `path:line` / symbol mentioned is checked against the indexed repository and flagged otherwise.
Nothing here trusts the model: validation uses only DB-derived facts and the retrieved context.
"""

import re
from dataclasses import dataclass, field

# Models sometimes drift to fullwidth lenticular brackets (【S1】); accept them and normalise to [S1].
# Also tolerate "[S1\u202036-38]" / "[S1:36-38]" (a line-range suffix some models add); the range is dropped, the ref is kept.
_REF = r"S\d+(?:\s*[\u2020:]\s*L?\d+(?:\s*[-\u2013]\s*L?\d+)?)?"
REF_GROUP = re.compile(rf"[\[\u3010]\s*({_REF}(?:\s*[,;]\s*{_REF})*)\s*[\]\u3011]")
_FENCE = re.compile(r"```.*?```", re.S)
_INLINE = re.compile(r"`([^`\n]{1,160})`")
_CODE_EXT = r"(?:py|pyi|js|jsx|mjs|cjs|ts|tsx|java|go|rb|rs|c|h|cpp|hpp|cs|php|kt|swift|scala|sh|sql|md|rst|yaml|yml|toml|json|ini|cfg|html|css)"
_PATH = re.compile(rf"(?<![\w/.:@-])((?:[\w.@-]+/)*[\w.@-]+\.{_CODE_EXT})(?::(\d+)(?:-(\d+))?)?(?![\w])")
_IDENT = re.compile(r"^[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*(?:\(\))?$")
_NOT_FILES = {"node.js", "next.js", "express.js", "vue.js", "react.js", "d3.js", "three.js", "socket.io", "e.g", "i.e"}
INSUFFICIENT = re.compile(r"^\s*(\*\*)?insufficient evidence", re.I)


@dataclass
class Mentions:
    paths: set[str] = field(default_factory=set)
    symbols: set[str] = field(default_factory=set)


def _prose(answer: str) -> str:
    return _FENCE.sub(" ", answer)


def extract_mentions(answer: str) -> Mentions:
    prose = _prose(answer)
    m = Mentions()
    for pm in _PATH.finditer(REF_GROUP.sub(" ", prose)):
        p = pm.group(1)
        if p.lower() not in _NOT_FILES and not p.startswith(("http", "www.")):
            m.paths.add(p)
    for im in _INLINE.finditer(prose):
        tok = im.group(1).strip()
        if _PATH.fullmatch(tok) or " " in tok:
            continue
        if _IDENT.match(tok):
            name = tok.removesuffix("()").split(".")[-1]
            if len(name) >= 3 and (
                ("_" in name) or re.search(r"[a-z][A-Z]", name) or name[0].isupper() or tok.endswith("()")
            ):
                m.symbols.add(name)
    return m


@dataclass
class ValidationResult:
    answer: str
    cited_refs: list[str]
    invalid_refs: list[str]
    unverified_paths: list[str]
    unverified_symbols: list[str]
    bad_lines: list[str]
    warnings: list[str]
    insufficient_evidence: bool
    checked: int  # number of verifiable references inspected
    unsupported: int  # how many of them failed

    @property
    def unsupported_rate(self) -> float:
        return self.unsupported / self.checked if self.checked else 0.0


def _path_known(tok: str, known_paths: set[str]) -> bool:
    return tok in known_paths or any(p.endswith("/" + tok) for p in known_paths)


def validate_citations(
    answer: str,
    *,
    valid_refs: dict[
        str, tuple[str, int, int]
    ],  # ref -> (file_path, start_line, end_line) of evidence shown to the model
    known_paths: set[str],
    line_counts: dict[str, int],
    known_symbols: set[str],
    context_text: str,
) -> ValidationResult:
    warnings: list[str] = []
    invalid: list[str] = []
    cited: list[str] = []

    def fix(match: re.Match[str]) -> str:
        refs = re.findall(r"S\d+", match.group(1))
        good = [r for r in refs if r in valid_refs]
        bad = [r for r in refs if r not in valid_refs]
        invalid.extend(bad)
        for r in good:
            if r not in cited:
                cited.append(r)
        return f"[{', '.join(good)}]" if good else ""

    cleaned = REF_GROUP.sub(fix, answer)
    cleaned = re.sub(r"[ \t]+([.,;:])", r"\1", cleaned)
    if invalid:
        warnings.append(
            f"Removed {len(set(invalid))} citation marker(s) that do not correspond to retrieved evidence: {', '.join(sorted(set(invalid)))}."
        )

    mentions = extract_mentions(cleaned)
    checked = unsupported = 0
    unverified_paths: list[str] = []
    for p in sorted(mentions.paths):
        checked += 1
        if not _path_known(p, known_paths):
            unverified_paths.append(p)
            unsupported += 1
    if unverified_paths:
        warnings.append(
            "Mentioned file path(s) not found in the indexed repository: "
            + ", ".join(f"`{p}`" for p in unverified_paths)
            + "."
        )

    bad_lines: list[str] = []
    prose = _prose(cleaned)
    for pm in _PATH.finditer(REF_GROUP.sub(" ", prose)):
        path, a, b = pm.group(1), pm.group(2), pm.group(3)
        if not a:
            continue
        resolved = next((p for p in known_paths if p == path or p.endswith("/" + path)), None)
        if resolved is None:
            continue  # already reported as unverified path
        checked += 1
        hi = int(b or a)
        lo = int(a)
        if lo < 1 or hi < lo or hi > line_counts.get(resolved, 0):
            bad_lines.append(f"{path}:{a}" + (f"-{b}" if b else ""))
            unsupported += 1
        elif not any(fp == resolved and s <= lo and hi <= e for fp, s, e in valid_refs.values()):
            warnings.append(
                f"Line reference `{path}:{a}{'-' + b if b else ''}` is outside the retrieved evidence (exists in the file but was not shown to the model)."
            )
    if bad_lines:
        warnings.append(
            "Line reference(s) outside the file's actual line range: " + ", ".join(f"`{x}`" for x in bad_lines) + "."
        )

    unverified_symbols: list[str] = []
    for sym in sorted(mentions.symbols):
        checked += 1
        if sym not in known_symbols and sym not in context_text:
            unverified_symbols.append(sym)
            unsupported += 1
    if unverified_symbols:
        warnings.append(
            "Symbol(s) not found in the repository index or retrieved code: "
            + ", ".join(f"`{s}`" for s in unverified_symbols)
            + "."
        )

    return ValidationResult(
        answer=cleaned.strip(), cited_refs=cited, invalid_refs=sorted(set(invalid)), unverified_paths=unverified_paths,
        unverified_symbols=unverified_symbols, bad_lines=bad_lines, warnings=warnings,
        insufficient_evidence=bool(INSUFFICIENT.match(cleaned)), checked=checked, unsupported=unsupported,
    )  # fmt: skip


def confidence_level(evidence: str, v: ValidationResult) -> str:
    """Heuristic answer confidence from retrieval strength and citation integrity (not a calibrated probability)."""
    score = {"strong": 2, "weak": 1, "none": 0}.get(evidence, 0)
    if v.insufficient_evidence or not v.cited_refs:
        score -= 2
    problems = v.unsupported + len(v.invalid_refs)
    if problems:
        score -= 2 if (v.unsupported_rate >= 0.3 or problems >= 2) else 1
    return "high" if score >= 2 else "medium" if score == 1 else "low"
