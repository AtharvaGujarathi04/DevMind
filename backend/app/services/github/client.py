"""Async GitHub REST client.

* Token comes from backend configuration only and is never logged or returned to clients.
* Retries transient failures with exponential backoff; surfaces rate limits with reset time.
* File bodies are fetched from raw.githubusercontent.com (does not consume REST quota) with a
  fallback to the git blob API.
"""

import asyncio
import base64
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx

from app.core.config import get_settings
from app.core.errors import GitHubRateLimitError, NotFoundError, UpstreamError

logger = logging.getLogger(__name__)


@dataclass
class TreeEntry:
    path: str
    size: int
    sha: str


@dataclass
class TreeResult:
    sha: str
    entries: list[TreeEntry]
    truncated: bool
    total_entries: int = 0
    submodules: list[str] = field(default_factory=list)


class GitHubClient:
    def __init__(self, token: str | None = None, *, client: httpx.AsyncClient | None = None):
        s = get_settings()
        self._s = s
        self._token = token if token is not None else (s.github_token or None)
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "DevMind/0.1",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        self._client = client or httpx.AsyncClient(
            base_url=s.github_api_url, headers=headers, timeout=httpx.Timeout(s.github_timeout_seconds)
        )
        self._owns_client = client is None

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> "GitHubClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    # ------------------------------------------------------------------ core
    async def _request(
        self, method: str, url: str, *, params: dict | None = None, what: str = "GitHub"
    ) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(self._s.github_max_retries + 1):
            try:
                resp = await self._client.request(method, url, params=params)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                logger.warning("GitHub request failed (%s) attempt %d: %s", url, attempt + 1, type(exc).__name__)
            else:
                if resp.status_code >= 500:
                    last_exc = UpstreamError(f"GitHub returned {resp.status_code}")
                elif resp.status_code == 403 or resp.status_code == 429:
                    self._raise_rate_limit_or_forbidden(resp)
                    return resp  # unreachable
                else:
                    return self._check(resp, what)
            if attempt < self._s.github_max_retries:
                await asyncio.sleep(min(2**attempt * 0.5, 8))
        raise UpstreamError(
            f"Could not reach GitHub ({what}): {type(last_exc).__name__ if last_exc else 'unknown'}"
        ) from last_exc

    @staticmethod
    def _raise_rate_limit_or_forbidden(resp: httpx.Response) -> None:
        remaining = resp.headers.get("x-ratelimit-remaining")
        retry_after = resp.headers.get("retry-after")
        body = ""
        try:
            body = resp.json().get("message", "")
        except ValueError:
            pass
        if remaining == "0" or resp.status_code == 429 or "rate limit" in body.lower():
            reset = resp.headers.get("x-ratelimit-reset")
            when = None
            if reset and reset.isdigit():
                when = datetime.fromtimestamp(int(reset), UTC).isoformat()
            hint = (
                "Configure GITHUB_TOKEN on the server to raise the limit. " if not get_settings().github_token else ""
            )
            raise GitHubRateLimitError(
                f"GitHub API rate limit reached. {hint}"
                + (
                    f"Resets at {when}."
                    if when
                    else (f"Retry after {retry_after}s." if retry_after else "Try again later.")
                ),
                details={"reset_at": when, "retry_after": retry_after},
            )
        raise UpstreamError("GitHub denied access to this resource (private repository or insufficient permissions)")

    @staticmethod
    def _check(resp: httpx.Response, what: str) -> httpx.Response:
        if resp.status_code == 404:
            raise NotFoundError(f"{what} not found. It may not exist or may be private.")
        if resp.status_code == 401:
            raise UpstreamError("GitHub rejected the configured server token (401). Check GITHUB_TOKEN.")
        if resp.status_code >= 400:
            raise UpstreamError(f"GitHub returned HTTP {resp.status_code} for {what}")
        return resp

    # ------------------------------------------------------------- repository
    async def get_repo(self, owner: str, name: str) -> dict[str, Any]:
        r = await self._request("GET", f"/repos/{quote(owner)}/{quote(name)}", what=f"Repository {owner}/{name}")
        return r.json()

    async def get_head_sha(self, owner: str, name: str, branch: str) -> str:
        r = await self._request(
            "GET", f"/repos/{quote(owner)}/{quote(name)}/commits/{quote(branch, safe='')}", what=f"Branch {branch}"
        )
        return r.json()["sha"]

    async def get_tree(self, owner: str, name: str, sha: str) -> TreeResult:
        r = await self._request(
            "GET",
            f"/repos/{quote(owner)}/{quote(name)}/git/trees/{quote(sha)}",
            params={"recursive": "1"},
            what="Repository tree",
        )
        data = r.json()
        entries = [
            TreeEntry(path=e["path"], size=int(e.get("size") or 0), sha=e["sha"])
            for e in data.get("tree", [])
            if e.get("type") == "blob"
        ]
        subs = [e["path"] for e in data.get("tree", []) if e.get("type") == "commit"]
        return TreeResult(
            sha=data.get("sha", sha),
            entries=entries,
            truncated=bool(data.get("truncated")),
            total_entries=len(entries),
            submodules=subs,
        )

    async def fetch_file(self, owner: str, name: str, commit_sha: str, path: str, blob_sha: str) -> bytes:
        """Fetch file bytes pinned to a commit. Raw endpoint first, blob API as fallback."""
        raw_url = f"{self._s.github_raw_url}/{quote(owner)}/{quote(name)}/{quote(commit_sha)}/{quote(path)}"
        headers = {"Authorization": f"Bearer {self._token}"} if self._token else {}
        try:
            resp = await self._client.get(raw_url, headers=headers)
            if resp.status_code == 200:
                return resp.content
            logger.info("raw fetch %s -> %s; falling back to blob API", path, resp.status_code)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            logger.info("raw fetch failed for %s (%s); falling back to blob API", path, type(exc).__name__)
        r = await self._request(
            "GET", f"/repos/{quote(owner)}/{quote(name)}/git/blobs/{quote(blob_sha)}", what=f"File {path}"
        )
        data = r.json()
        if data.get("encoding") != "base64":
            raise UpstreamError(f"Unexpected blob encoding for {path}")
        return base64.b64decode(data["content"])

    # ----------------------------------------------------------------- issues
    async def get_issue(self, owner: str, name: str, number: int) -> dict[str, Any]:
        r = await self._request("GET", f"/repos/{quote(owner)}/{quote(name)}/issues/{number}", what=f"Issue #{number}")
        return r.json()

    async def get_issue_comments(self, owner: str, name: str, number: int, limit: int = 20) -> list[dict[str, Any]]:
        r = await self._request(
            "GET",
            f"/repos/{quote(owner)}/{quote(name)}/issues/{number}/comments",
            params={"per_page": min(limit, 100)},
            what=f"Comments for issue #{number}",
        )
        return r.json()[:limit]

    async def list_issues(
        self, owner: str, name: str, *, state: str = "open", per_page: int = 30, page: int = 1
    ) -> list[dict[str, Any]]:
        r = await self._request(
            "GET",
            f"/repos/{quote(owner)}/{quote(name)}/issues",
            params={"state": state, "per_page": per_page, "page": page, "sort": "updated"},
            what="Issues",
        )
        return [i for i in r.json() if "pull_request" not in i]
