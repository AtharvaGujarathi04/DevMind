"""Repository sources. The ingestion pipeline only talks to `RepoSource`, so GitHub OAuth (private repos)
can later be added by constructing `GitHubClient(token=<user token>)` without touching the pipeline.
`LocalDirSource` is internal (tests / offline evaluation); it is NOT reachable through the public API.
"""

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.services.github.client import GitHubClient, TreeEntry, TreeResult


@dataclass
class SourceMeta:
    description: str | None
    default_branch: str
    head_sha: str
    primary_language: str | None = None
    stars: int | None = None
    size_kb: int | None = None


class RepoSource(Protocol):
    async def fetch_meta(self) -> SourceMeta: ...
    async def list_tree(self, sha: str) -> TreeResult: ...
    async def fetch_file(self, entry: TreeEntry, sha: str) -> bytes: ...
    async def aclose(self) -> None: ...


class GitHubSource:
    def __init__(self, owner: str, name: str, client: GitHubClient | None = None):
        self.owner, self.name = owner, name
        self.client = client or GitHubClient()

    async def fetch_meta(self) -> SourceMeta:
        info = await self.client.get_repo(self.owner, self.name)
        branch = info.get("default_branch") or "main"
        sha = await self.client.get_head_sha(self.owner, self.name, branch)
        return SourceMeta(
            description=info.get("description"),
            default_branch=branch,
            head_sha=sha,
            primary_language=info.get("language"),
            stars=info.get("stargazers_count"),
            size_kb=info.get("size"),
        )

    async def list_tree(self, sha: str) -> TreeResult:
        return await self.client.get_tree(self.owner, self.name, sha)

    async def fetch_file(self, entry: TreeEntry, sha: str) -> bytes:
        return await self.client.fetch_file(self.owner, self.name, sha, entry.path, entry.sha)

    async def aclose(self) -> None:
        await self.client.aclose()


def git_blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()  # noqa: S324  (git object id, not security)


class LocalDirSource:
    def __init__(self, root: Path, description: str | None = None):
        self.root = Path(root).resolve()
        self.description = description

    def _walk(self) -> list[tuple[str, bytes]]:
        out = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = sorted(d for d in dirnames if d != ".git")
            for fn in sorted(filenames):
                full = Path(dirpath) / fn
                if full.is_symlink():
                    continue
                out.append((full.relative_to(self.root).as_posix(), full.read_bytes()))
        return out

    async def fetch_meta(self) -> SourceMeta:
        h = hashlib.sha1(usedforsecurity=False)
        for p, data in self._walk():
            h.update(p.encode() + git_blob_sha(data).encode())
        return SourceMeta(
            description=self.description,
            default_branch="main",
            head_sha=h.hexdigest(),
            primary_language=None,
            stars=None,
            size_kb=None,
        )

    async def list_tree(self, sha: str) -> TreeResult:
        entries = [TreeEntry(path=p, size=len(d), sha=git_blob_sha(d)) for p, d in self._walk()]
        return TreeResult(sha=sha, entries=entries, truncated=False, total_entries=len(entries))

    async def fetch_file(self, entry: TreeEntry, sha: str) -> bytes:
        target = (self.root / entry.path).resolve()
        if not target.is_relative_to(self.root):
            raise ValueError("path escapes source root")
        return target.read_bytes()

    async def aclose(self) -> None:
        return None
