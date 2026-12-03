"""Query preprocessing: extract identifiers/paths/keywords and build a safe Postgres tsquery."""

import re
from dataclasses import dataclass, field

from app.services.parsing.text import STOPWORDS, split_identifier

_BACKTICK = re.compile(r"`([^`\n]{2,120})`")
_PATH = re.compile(
    r"(?<![\w/.-])((?:[\w.-]+/)+[\w.-]+\.[A-Za-z0-9]{1,5}|[\w-]+\.(?:py|js|jsx|ts|tsx|java|go|rb|rs|md|yml|yaml|json|toml|sh|c|h|cpp|cs|php))(?::\d+(?:-\d+)?)?"
)
_IDENT = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*")
_ANAPHORA = re.compile(r"\b(it|its|that|this|those|these|they|them|there|the same|above|previous|earlier|then)\b", re.I)
_QUESTION_WORDS = STOPWORDS | {"explain", "show", "tell", "describe", "work", "works", "working", "happen", "happens", "use", "used", "using", "get", "gets", "find", "implement", "implemented", "implementation", "code", "please", "repository", "repo", "project", "codebase", "function", "functions", "file", "files", "which", "handle", "handles"}  # fmt: skip

_SUFFIXES = (
    "ications",
    "ication",
    "ations",
    "ation",
    "itions",
    "ition",
    "ments",
    "ment",
    "ings",
    "ing",
    "ions",
    "ion",
    "ers",
    "er",
    "ies",
    "ed",
    "es",
    "s",
    "ly",
)


def stem(word: str) -> str:
    w = word.lower()
    for suf in _SUFFIXES:
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return w[: -len(suf)]
    return w


# Small, generic software-engineering vocabulary bridge for the lexical signals (keyword FTS + hashing embedder).
# A semantic embedding model makes most of this unnecessary; it is applied to every provider for transparency.
_SYNONYM_GROUPS = [  # documentation of the groups behind _EXPANSION_TARGETS
    {"fail", "failure", "failing", "crash", "broken"},
    {"error", "exception", "raise", "throw"},
    {"login", "signin", "authenticate", "authentication", "auth"},
    {"register", "signup", "registration"},
    {"database", "db", "sql", "storage", "persist"},
    {"config", "configuration", "settings", "environment"},
    {"delete", "remove", "destroy"},
    {"request", "http", "fetch", "endpoint", "route"},
    {"test", "spec", "assert"},
]
_EXPANSION_TARGETS = {
    "fail": ["error", "exception"], "failure": ["error", "exception"], "failing": ["error", "exception"], "crash": ["error", "exception"],
    "error": ["exception", "fail"], "exception": ["error"], "login": ["auth", "token"], "signin": ["login", "auth"],
    "authenticate": ["auth", "login"], "authentication": ["auth", "login", "token"], "auth": ["login", "token"],
    "register": ["user", "create"], "signup": ["register", "user"], "registration": ["register", "user"],
    "database": ["connection", "sql"], "db": ["database", "connection"], "config": ["settings", "environment"],
    "configuration": ["config", "settings"], "settings": ["config"], "delete": ["remove", "cancel"], "remove": ["delete"],
    "request": ["http", "fetch", "route"], "endpoint": ["route", "handler"],
}  # fmt: skip


def expand_terms(keywords: list[str]) -> list[str]:
    out: list[str] = []
    for kw in keywords:
        out += [t for t in _EXPANSION_TARGETS.get(stem(kw), _EXPANSION_TARGETS.get(kw, [])) if t not in keywords]
    return list(dict.fromkeys(out))


@dataclass
class ProcessedQuery:
    original: str
    text: str  # text used for embedding (original + optional conversational context)
    keywords: list[str] = field(default_factory=list)
    identifiers: list[str] = field(default_factory=list)  # code-like tokens (camelCase, snake_case, backticked)
    paths: list[str] = field(default_factory=list)
    context_terms: list[str] = field(default_factory=list)
    expansions: list[str] = field(default_factory=list)
    rewritten: bool = False

    @property
    def tsquery_terms(self) -> list[str]:
        """Individual tsquery terms (prefix terms for natural-language words, exact for identifiers)."""
        terms: list[str] = []
        for kw in self.keywords + self.context_terms + self.expansions:
            s = stem(kw)
            if len(s) >= 3 and re.fullmatch(r"[a-z0-9_]+", s):
                terms.append(f"{s}:*")
        for ident in self.identifiers:
            low = ident.lower()
            if re.fullmatch(r"[a-z0-9_]{3,}", low):
                terms.append(low)
        return list(dict.fromkeys(terms))[:16]

    @property
    def tsquery(self) -> str | None:
        terms = self.tsquery_terms
        return " | ".join(terms) if terms else None


def _is_code_like(tok: str) -> bool:
    return (
        "_" in tok
        or (tok != tok.lower() and tok != tok.upper() and not tok.istitle())
        or (tok.istitle() and re.search(r"[a-z][A-Z]", tok) is not None)
    )


def preprocess_query(
    question: str,
    *,
    last_user_question: str | None = None,
    context_symbols: list[str] | None = None,
    expand: bool = True,
) -> ProcessedQuery:
    q = question.strip()
    paths = [m.group(1) for m in _PATH.finditer(q)]
    backticked = [m.group(1).strip("() ") for m in _BACKTICK.finditer(q)]
    identifiers: list[str] = []
    for tok in backticked + _IDENT.findall(q):
        base = tok.split("(")[0].split(".")[-1] if "." in tok and "/" not in tok else tok
        if (
            len(base) >= 3
            and (_is_code_like(base) or tok in backticked)
            and base.lower() not in STOPWORDS
            and base not in paths
        ):
            identifiers.append(base)
    identifiers = list(dict.fromkeys(identifiers))

    words = [w.lower() for w in _WORD.findall(q)]
    keywords = [w for w in words if w not in _QUESTION_WORDS and len(w) >= 3]
    for ident in identifiers:  # sub-words of identifiers are keywords too
        keywords += [p for p in split_identifier(ident) if p not in _QUESTION_WORDS and len(p) >= 3]
    for p in paths:
        keywords += [t for t in re.split(r"[/._-]+", p.lower()) if len(t) >= 3 and t not in _QUESTION_WORDS]
    keywords = list(dict.fromkeys(keywords))

    # Conversation awareness: only the *previous user question* (not the whole history) is mixed in, and only
    # for short / anaphoric follow-ups, so stale topics cannot contaminate retrieval for self-contained questions.
    text, rewritten, context_terms = q, False, []
    is_followup = len(keywords) < 3 or bool(_ANAPHORA.search(q))
    if last_user_question and is_followup:
        prev = preprocess_query(last_user_question)
        context_terms = [k for k in prev.keywords[:6] if k not in keywords]
        text = f"{q} {' '.join(context_terms)}".strip()
        rewritten = bool(context_terms)
    if context_symbols and (is_followup or not keywords):
        context_terms += [s for s in context_symbols[:4] if s.lower() not in {c.lower() for c in context_terms}]
        text += " " + " ".join(context_symbols[:4])
        rewritten = True
    expansions = expand_terms(keywords) if expand else []
    if expansions:
        text = f"{text} {' '.join(expansions)}"
    return ProcessedQuery(
        original=q,
        text=text,
        keywords=keywords,
        identifiers=identifiers,
        paths=paths,
        context_terms=context_terms,
        expansions=expansions,
        rewritten=rewritten,
    )
