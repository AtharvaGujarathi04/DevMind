"""Identifier-aware text utilities shared by indexing, embedding and retrieval."""

import re

_IDENT_RE = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")
_CAMEL_1 = re.compile(r"([a-z0-9])([A-Z])")
_CAMEL_2 = re.compile(r"([A-Z]+)([A-Z][a-z])")

STOPWORDS = frozenset(
    """a an the and or of to in on for with from by is are was were be been it its this that these those as at if else then
    do does did how what where which who when why can could should would i we you they he she me my our your their there
    into out up down not no yes true false null none nil undefined var let const def function func class return self cls
    new import export public private protected static void int string str bool list dict""".split()
)  # fmt: skip


def split_identifier(ident: str) -> list[str]:
    s = _CAMEL_2.sub(r"\1 \2", _CAMEL_1.sub(r"\1 \2", ident))
    return [p.lower() for p in re.split(r"[\s_$\-]+", s) if p]


def identifiers(text: str) -> list[str]:
    return _IDENT_RE.findall(text)


def subtokens(text: str, *, drop_stop: bool = True, min_len: int = 2) -> list[str]:
    """All identifier sub-words in `text` (camelCase / snake_case split, lower-cased)."""
    out: list[str] = []
    for ident in identifiers(text):
        for part in split_identifier(ident):
            if len(part) >= min_len and not (drop_stop and part in STOPWORDS):
                out.append(part)
    return out


def compound_identifiers(text: str) -> list[str]:
    """Identifiers that were actually compound (contain `_` or case changes), lower-cased whole."""
    return [i.lower() for i in identifiers(text) if len(split_identifier(i)) > 1]


def build_search_text(
    *, path: str, qualified_name: str | None, docstring: str | None, signature: str | None, content: str
) -> str:
    """Augmentation text indexed alongside raw content so keyword search matches `getUserById` for 'user by id'."""
    parts = [path.replace("/", " ").replace(".", " ").replace("_", " ").replace("-", " ")]
    if qualified_name:
        parts.append(qualified_name)
        parts.append(" ".join(subtokens(qualified_name, drop_stop=False)))
    if signature:
        parts.append(signature)
    if docstring:
        parts.append(docstring[:600])
    seen: dict[str, None] = {}
    for ident in identifiers(content):
        pieces = split_identifier(ident)
        if len(pieces) > 1:
            for p in pieces:
                if len(p) >= 2:
                    seen.setdefault(p, None)
        if len(seen) > 300:
            break
    parts.append(" ".join(seen))
    return " ".join(p for p in parts if p)[:5000]


def embedding_text(
    *,
    language: str | None,
    kind: str,
    qualified_name: str | None,
    path: str,
    docstring: str | None,
    content: str,
    max_chars: int = 2400,
) -> str:
    header = f"{language or 'text'} {kind} {qualified_name or ''} in {path}".strip()
    doc = f"\n{docstring[:400]}" if docstring else ""
    return f"{header}{doc}\n{content}"[:max_chars]
