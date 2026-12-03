"""QA / E2E harness — NOT part of the product.

Runs the real DevMind API in-process while the *outside world* (api.github.com, raw.githubusercontent.com)
is served from local files via `respx`, so the full UI flow (connect → index → chat → investigate) can be exercised
in environments without GitHub access (CI, sandboxes). Everything inside DevMind — parsing, chunking, embeddings,
retrieval, citation validation, persistence — is the real code path.

What is simulated, and only that:
  * GitHub REST/raw responses for `acme/shopdemo` (tests/fixtures/sample_repo) and, if --express PATH is given,
    `expressjs/express` (a local checkout, files as of the checkout's HEAD).
  * Issue #7 / issue list for `acme/shopdemo` (the same issue text used in tests/test_investigation.py).
No LLM is configured: answers are produced in the clearly labelled extractive mode.

Usage:  python -m qa.qa_server --port 8000 [--express /path/to/express]
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
FIXTURE = BACKEND / "tests" / "fixtures" / "sample_repo"

os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://devmind:devmind@localhost:5432/devmind_qa")
os.environ.setdefault("SECRET_KEY", "qa-harness-secret-qa-harness-secret-qa-harness")
os.environ.setdefault("EMBEDDING_PROVIDER", "local-hash")
os.environ.setdefault("LLM_PROVIDER", "local")
os.environ.setdefault("RATE_LIMIT_ENABLED", "false")
os.environ.setdefault("GITHUB_TOKEN", "")
os.environ.setdefault("COOKIE_SECURE", "false")

sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tests"))

ISSUE_BODY = (
    "After logging in, the token seems to expire at the wrong time.\n\n"
    "Steps:\n1. Call `create_jwt` for a user\n2. Decode the token and check `exp`\n\n"
    "Expected: expiry is ttl seconds after issue. Actual: the value looks off.\n\n"
    '```\nTraceback (most recent call last):\n  File "server/auth.py", line 20, in create_jwt\n'
    "ValueError: token ttl invalid\n```\n"
)


def _issue(number: int, title: str, body: str, labels: list[str]) -> dict:
    return {
        "number": number,
        "title": title,
        "body": body,
        "state": "open",
        "labels": [{"name": n} for n in labels],
        "user": {"login": "reporter"},
        "html_url": f"https://github.com/acme/shopdemo/issues/{number}",
        "comments": 1,
        "created_at": "2025-01-01T00:00:00Z",
        "updated_at": "2025-01-02T00:00:00Z",
    }


def _read_tree(root: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and ".git" not in p.relative_to(root).parts:
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--express", type=Path, default=None, help="local checkout served as expressjs/express")
    args = ap.parse_args()

    import respx
    import uvicorn
    from helpers import API, mock_github_repo

    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)

    with respx.mock(assert_all_called=False, assert_all_mocked=False) as router:
        mock_github_repo(router, "acme", "shopdemo", _read_tree(FIXTURE))
        issue7 = _issue(7, "Token expiry is wrong after login", ISSUE_BODY, ["bug"])
        router.get(f"{API}/repos/acme/shopdemo/issues/7").respond(json=issue7)
        router.get(f"{API}/repos/acme/shopdemo/issues/7/comments").respond(
            json=[{"user": {"login": "maintainer"}, "body": "Confirmed on 1.2"}]
        )
        router.get(f"{API}/repos/acme/shopdemo/issues").respond(json=[issue7])
        if args.express:
            head = subprocess.run(
                ["git", "-C", str(args.express), "rev-parse", "HEAD"], capture_output=True, text=True
            ).stdout.strip()
            mock_github_repo(
                router,
                "expressjs",
                "express",
                _read_tree(args.express),
                sha=head or "b" * 40,
                branch="master",
                description="Fast, unopinionated, minimalist web framework for node.",
                language="JavaScript",
                stars=0,
            )
            router.get(f"{API}/repos/expressjs/express/issues").respond(json=[])
        print("QA harness: GitHub is simulated from local files. Not for production use.", flush=True)
        uvicorn.run("app.main:app", host="127.0.0.1", port=args.port, log_level="info")


if __name__ == "__main__":
    main()
