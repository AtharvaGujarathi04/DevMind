"""Strict GitHub URL parsing.

SSRF protection: DevMind never fetches a user-supplied URL. The user's input is parsed into
(owner, repo[, issue number]) and every outbound request is built from the configured GitHub API
base URL plus these validated components. Any other host, scheme, port, userinfo or path shape is rejected.
"""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.core.errors import ValidationFailure

_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_REPO_RE = re.compile(r"^(?!\.{1,2}$)[A-Za-z0-9._-]{1,100}$")
_ALLOWED_HOSTS = {"github.com", "www.github.com"}


@dataclass(frozen=True)
class RepoRef:
    owner: str
    name: str

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.name}"

    @property
    def url(self) -> str:
        return f"https://github.com/{self.owner}/{self.name}"


@dataclass(frozen=True)
class IssueRef:
    repo: RepoRef
    number: int

    @property
    def url(self) -> str:
        return f"{self.repo.url}/issues/{self.number}"


def _validate_parts(owner: str, name: str) -> RepoRef:
    if name.endswith(".git"):
        name = name[:-4]
    if not _OWNER_RE.match(owner) or "--" in owner:
        raise ValidationFailure(f"Invalid GitHub owner name: {owner[:50]!r}")
    if not _REPO_RE.match(name):
        raise ValidationFailure(f"Invalid GitHub repository name: {name[:50]!r}")
    return RepoRef(owner, name)


def _split(raw: str) -> list[str]:
    raw = (raw or "").strip()
    if not raw or len(raw) > 300:
        raise ValidationFailure("Enter a GitHub repository URL such as https://github.com/expressjs/express")
    if "://" not in raw:
        if raw.startswith(("github.com/", "www.github.com/")):
            raw = "https://" + raw
        elif re.fullmatch(r"[^/\s]+/[^/\s]+", raw):  # owner/repo shorthand
            raw = "https://github.com/" + raw
        else:
            raise ValidationFailure("Enter a GitHub repository URL such as https://github.com/expressjs/express")
    parts = urlsplit(raw)
    if parts.scheme != "https":
        raise ValidationFailure("Only https:// GitHub URLs are supported")
    if parts.username or parts.password or parts.port:
        raise ValidationFailure("GitHub URLs must not contain credentials or ports")
    if (parts.hostname or "").lower() not in _ALLOWED_HOSTS:
        raise ValidationFailure("Only github.com repositories are supported")
    segs = [s for s in parts.path.split("/") if s]
    if any(s in {".", ".."} for s in segs):
        raise ValidationFailure("Invalid path in GitHub URL")
    return segs


def parse_repo_url(raw: str) -> RepoRef:
    segs = _split(raw)
    if len(segs) < 2:
        raise ValidationFailure("URL must include an owner and repository, e.g. https://github.com/owner/repo")
    # Accept /owner/repo, /owner/repo/tree/<branch>, /owner/repo/issues ... but only the first two segments matter.
    return _validate_parts(segs[0], segs[1])


def parse_issue_url(raw: str) -> IssueRef:
    segs = _split(raw)
    if len(segs) != 4 or segs[2] not in {"issues", "pull"} or not segs[3].isdigit():
        raise ValidationFailure("Expected an issue URL like https://github.com/owner/repo/issues/123")
    if segs[2] == "pull":
        raise ValidationFailure("Pull request URLs are not supported; provide an issue URL")
    number = int(segs[3])
    if number < 1 or number > 10_000_000:
        raise ValidationFailure("Invalid issue number")
    return IssueRef(_validate_parts(segs[0], segs[1]), number)
