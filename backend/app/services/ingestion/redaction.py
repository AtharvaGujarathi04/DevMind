"""Secret redaction. Replacement happens inside a line, so line numbers are never shifted."""

import re

REDACTED = "[REDACTED]"

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{50,}\b")),
    ("slack_token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("openai_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}\b")),
    ("groq_key", re.compile(r"\bgsk_[A-Za-z0-9]{30,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    (
        "assigned_secret",
        re.compile(
            r"""(?ix)
            (\b[\w.-]*(?:password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|private[_-]?key)[\w.-]*\s*[:=]\s*)
            (["'])([^"'\s]{8,})\2
            """
        ),
    ),
]


def redact_secrets(text: str) -> tuple[str, int]:
    """Return (redacted_text, number_of_redactions)."""
    count = 0
    out_lines: list[str] = []
    in_private_key = False
    for line in text.split("\n"):
        if in_private_key:
            out_lines.append(REDACTED if "-----END" not in line else REDACTED)
            if "-----END" in line:
                in_private_key = False
            count += 1
            continue
        if _PATTERNS[0][1].search(line):
            in_private_key = "-----END" not in line
            out_lines.append(REDACTED)
            count += 1
            continue
        for name, rx in _PATTERNS[1:]:
            if name == "assigned_secret":
                # Keep obviously-placeholder values (examples/docs) readable.
                def _sub(m: re.Match[str]) -> str:
                    value = m.group(3)
                    if re.fullmatch(
                        r"(?i)(x+|\*+|changeme|change[-_]me|your[-_a-z0-9]*|example|placeholder|<[^>]*>|\$\{?[A-Z_]+\}?|%\(.*\)s)",
                        value,
                    ):
                        return m.group(0)
                    nonlocal count
                    count += 1
                    return f"{m.group(1)}{m.group(2)}{REDACTED}{m.group(2)}"

                line = rx.sub(_sub, line)
            else:
                line, n = rx.subn(REDACTED, line)
                count += n
        out_lines.append(line)
    return "\n".join(out_lines), count
