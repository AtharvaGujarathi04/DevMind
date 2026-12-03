import base64
import json
from pathlib import Path

import httpx
import respx

from app.services.ingestion.source import git_blob_sha

API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"


def mock_github_repo(
    router: respx.MockRouter,
    owner: str,
    name: str,
    files: dict[str, bytes],
    *,
    sha: str = "a" * 40,
    branch: str = "main",
    truncated: bool = False,
    raw_status: int = 200,
    blob_fallback: bool = True,
) -> None:
    router.get(f"{API}/repos/{owner}/{name}").respond(
        json={"full_name": f"{owner}/{name}", "description": "demo repo", "default_branch": branch, "language": "Python", "stargazers_count": 7, "size": 12}
    )
    router.get(f"{API}/repos/{owner}/{name}/commits/{branch}").respond(json={"sha": sha})
    tree = [{"path": p, "type": "blob", "size": len(d), "sha": git_blob_sha(d)} for p, d in files.items()]
    router.get(f"{API}/repos/{owner}/{name}/git/trees/{sha}").respond(json={"sha": sha, "tree": tree, "truncated": truncated})
    for p, d in files.items():
        if raw_status == 200:
            router.get(f"{RAW}/{owner}/{name}/{sha}/{p}").respond(content=d)
        else:
            router.get(f"{RAW}/{owner}/{name}/{sha}/{p}").respond(status_code=raw_status)
            if blob_fallback:
                router.get(f"{API}/repos/{owner}/{name}/git/blobs/{git_blob_sha(d)}").respond(
                    json={"encoding": "base64", "content": base64.b64encode(d).decode()}
                )


def read_tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def json_response(data, status=200) -> httpx.Response:
    return httpx.Response(status, content=json.dumps(data), headers={"content-type": "application/json"})
