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
    description: str = "demo repo",
    language: str = "Python",
    stars: int = 7,
) -> None:
    router.get(f"{API}/repos/{owner}/{name}").respond(
        json={
            "full_name": f"{owner}/{name}",
            "description": description,
            "default_branch": branch,
            "language": language,
            "stargazers_count": stars,
            "size": 12,
        }
    )
    router.get(f"{API}/repos/{owner}/{name}/commits/{branch}").respond(json={"sha": sha})
    tree = [{"path": p, "type": "blob", "size": len(d), "sha": git_blob_sha(d)} for p, d in files.items()]
    router.get(f"{API}/repos/{owner}/{name}/git/trees/{sha}").respond(
        json={"sha": sha, "tree": tree, "truncated": truncated}
    )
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


class FakeLLM:
    """Test double implementing the LLMClient protocol. `responder(messages) -> str` scripts the model output."""

    provider = "fake"
    model = "fake-model-1"

    def __init__(self, responder):
        self.responder = responder
        self.calls: list[list[dict[str, str]]] = []

    async def complete(self, messages, *, json_mode=False, max_tokens=None, temperature=None):
        from app.services.llm.base import LLMResponse

        self.calls.append(messages)
        return LLMResponse(
            text=self.responder(messages), model=self.model, provider=self.provider, usage={"total_tokens": 1}
        )

    async def stream(self, messages, *, max_tokens=None, temperature=None):
        self.calls.append(messages)
        text = self.responder(messages)
        for i in range(0, len(text), 25):
            yield text[i : i + 25]

    async def aclose(self):
        return None


def parse_sse(body: str) -> list[tuple[str, dict]]:
    events = []
    for block in body.strip().split("\n\n"):
        lines = block.split("\n")
        ev = next(line[7:] for line in lines if line.startswith("event: "))
        data = next(line[6:] for line in lines if line.startswith("data: "))
        events.append((ev, json.loads(data)))
    return events
