"""Extract debugging signals from untrusted issue text (error messages, stack frames, identifiers, paths)."""

import re
from dataclasses import dataclass, field

from app.services.retrieval.query import preprocess_query

_FENCE = re.compile(r"```[^\n]*\n(.*?)```", re.S)
_ERROR_LINE = re.compile(
    r"^.*\b([A-Z][A-Za-z]*(?:Error|Exception|Warning)|Traceback|panic:|FATAL|Uncaught|Unhandled|segfault|ENOENT|ECONNREFUSED|404|500)\b.*$",
    re.M,
)
_PY_FRAME = re.compile(r'File "([^"]+)", line (\d+)(?:, in (\w+))?')
_JS_FRAME = re.compile(
    r"at (?:(?:async )?([\w$.<>]+) )?\(?((?:[\w@.~-]+/)*[\w@.~-]+\.(?:js|jsx|ts|tsx|mjs|cjs)):(\d+)(?::\d+)?\)?"
)
_JAVA_FRAME = re.compile(r"at ([\w.$]+)\(([\w]+\.java):(\d+)\)")
_PATH = re.compile(
    r"(?<![\w/.-])((?:[\w.-]+/)+[\w.-]+\.(?:py|js|jsx|ts|tsx|java|go|rb|rs|md|yml|yaml|json|toml|c|h|cpp|cs|php))\b"
)


@dataclass
class IssueSignals:
    error_messages: list[str] = field(default_factory=list)
    stack_frames: list[dict] = field(default_factory=list)  # {file, line, function}
    identifiers: list[str] = field(default_factory=list)
    file_paths: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "error_messages": self.error_messages,
            "stack_frames": self.stack_frames,
            "identifiers": self.identifiers,
            "file_paths": self.file_paths,
            "keywords": self.keywords,
        }


def extract_signals(title: str, body: str, comments: list[str] | None = None) -> IssueSignals:
    text = "\n".join([title, body, *(comments or [])])
    sig = IssueSignals()
    seen: set[str] = set()
    for m in _ERROR_LINE.finditer(text):
        line = m.group(0).strip()[:240]
        if line and line not in seen and not line.startswith(("at ", "File ")) and len(line) > 6:
            seen.add(line)
            sig.error_messages.append(line)
    for m in _PY_FRAME.finditer(text):
        sig.stack_frames.append({"file": m.group(1), "line": int(m.group(2)), "function": m.group(3)})
    for m in _JS_FRAME.finditer(text):
        sig.stack_frames.append({"file": m.group(2), "line": int(m.group(3)), "function": m.group(1)})
    for m in _JAVA_FRAME.finditer(text):
        sig.stack_frames.append({"file": m.group(2), "line": int(m.group(3)), "function": m.group(1).split(".")[-1]})
    # de-duplicate frames and drop dependency frames
    uniq = {
        (f["file"], f["line"]): f
        for f in sig.stack_frames
        if "node_modules" not in f["file"] and "site-packages" not in f["file"]
    }
    sig.stack_frames = list(uniq.values())[:12]
    sig.file_paths = list(dict.fromkeys(m.group(1) for m in _PATH.finditer(text) if "node_modules" not in m.group(1)))[
        :12
    ]
    pq = preprocess_query(f"{title}\n{body[:3000]}", expand=False)
    frame_funcs = [
        f["function"] for f in sig.stack_frames if f.get("function") and f["function"] not in {"<module>", "anonymous"}
    ]
    sig.identifiers = list(dict.fromkeys([*frame_funcs, *pq.identifiers]))[:15]
    sig.keywords = pq.keywords[:20]
    sig.error_messages = sig.error_messages[:6]
    return sig


def build_queries(title: str, body: str, sig: IssueSignals) -> list[tuple[str, str]]:
    """(label, query) pairs for multi-query retrieval, most specific first."""
    qs: list[tuple[str, str]] = [("title", title)]
    for e in sig.error_messages[:3]:
        qs.append(("error_message", e))
    if sig.identifiers or sig.file_paths:
        qs.append(("identifiers_and_paths", " ".join([*(f"`{i}`" for i in sig.identifiers[:6]), *sig.file_paths[:4]])))
    first_para = next((p.strip() for p in re.split(r"\n\s*\n", _FENCE.sub("", body)) if len(p.strip()) > 30), "")
    if first_para:
        qs.append(("description", first_para[:400]))
    return [(label, q) for label, q in qs if q.strip()]
