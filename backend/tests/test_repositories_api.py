import pytest
import respx
from sqlalchemy import select

from app.models import Repository
from app.services.ingestion import worker
from tests.helpers import API, mock_github_repo, read_tree

H = {"X-Requested-With": "devmind"}


@pytest.fixture
def gh():
    with respx.mock(assert_all_called=False) as router:
        yield router


async def _connect(client, headers, url="https://github.com/acme/shopdemo"):
    return await client.post("/api/v1/repositories", json={"url": url}, headers=headers)


async def test_connect_index_and_browse_via_github_mock(client, auth_headers, gh, fixture_repo):
    mock_github_repo(gh, "acme", "shopdemo", read_tree(fixture_repo))
    r = await _connect(client, auth_headers)
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["repository"]["full_name"] == "acme/shopdemo" and body["already_connected"] is False
    repo_id = body["repository"]["id"]
    await worker.drain()

    repo = (await client.get(f"/api/v1/repositories/{repo_id}", headers=auth_headers)).json()
    assert repo["status"] == "ready", repo["status_message"]
    assert repo["head_sha"] == "a" * 40 and repo["indexed_file_count"] == 10 and repo["symbol_count"] > 10
    assert repo["skip_summary"]["secret_file"] == 2
    assert repo["embedding_semantic"] is False  # tests run on the lexical local-hash embedder

    job = (await client.get(f"/api/v1/repositories/{repo_id}/jobs/latest", headers=auth_headers)).json()
    assert job["status"] == "completed" and job["progress_ratio"] == 1.0 and job["commit_sha"] == "a" * 40

    tree = (await client.get(f"/api/v1/repositories/{repo_id}/tree", headers=auth_headers)).json()
    paths = {t["path"]: t for t in tree}
    assert paths["server/auth.py"]["status"] == "indexed" and paths[".env"]["skip_reason"] == "secret_file"

    f = (
        await client.get(
            f"/api/v1/repositories/{repo_id}/file", params={"path": "server/auth.py"}, headers=auth_headers
        )
    ).json()
    assert f["content"] == (fixture_repo / "server/auth.py").read_text()
    assert {"create_jwt", "login", "register_user"} <= {s["name"] for s in f["symbols"]}
    assert f["commit_sha"] == "a" * 40 and f["parse_method"] == "ast"
    skipped = (
        await client.get(f"/api/v1/repositories/{repo_id}/file", params={"path": ".env"}, headers=auth_headers)
    ).json()
    assert skipped["content"] is None and skipped["status"] == "skipped"
    assert (
        await client.get(f"/api/v1/repositories/{repo_id}/file", params={"path": "nope.py"}, headers=auth_headers)
    ).status_code == 404

    syms = (
        await client.get(f"/api/v1/repositories/{repo_id}/symbols", params={"q": "order"}, headers=auth_headers)
    ).json()
    assert any(s["qualified_name"] == "OrderService.create_order" for s in syms)


async def test_connect_is_idempotent(client, auth_headers, gh, fixture_repo):
    mock_github_repo(gh, "acme", "shopdemo", read_tree(fixture_repo))
    first = (await _connect(client, auth_headers)).json()
    await worker.drain()
    second = await _connect(client, auth_headers, "https://github.com/acme/shopdemo.git")
    assert second.status_code == 202
    assert second.json()["already_connected"] is True and second.json()["repository"]["id"] == first["repository"]["id"]
    assert len((await client.get("/api/v1/repositories", headers=auth_headers)).json()) == 1


async def test_authorization_isolates_repositories(client, auth_headers, other_auth_headers, gh, fixture_repo):
    mock_github_repo(gh, "acme", "shopdemo", read_tree(fixture_repo))
    rid = (await _connect(client, auth_headers)).json()["repository"]["id"]
    await worker.drain()
    base = f"/api/v1/repositories/{rid}"
    for method, suffix, kw in [
        ("get", "", {}), ("get", "/tree", {}), ("get", "/file", {"params": {"path": "README.md"}}), ("get", "/symbols", {}),
        ("get", "/jobs/latest", {}), ("post", "/reindex", {}), ("delete", "", {}),
    ]:  # fmt: skip
        r = await getattr(client, method)(base + suffix, headers=other_auth_headers, **kw)
        assert r.status_code == 404, (method, suffix, r.status_code)
    assert (await client.get("/api/v1/repositories", headers=other_auth_headers)).json() == []
    client.cookies.clear()
    assert (await client.get(base)).status_code == 401
    assert (await client.get(base, headers=auth_headers)).status_code == 200  # owner unaffected


@pytest.mark.parametrize(
    "url", ["https://evil.com/a/b", "http://github.com/a/b", "https://github.com/a", "https://169.254.169.254/x/y", ""]
)
async def test_invalid_urls_rejected_without_network_calls(client, auth_headers, gh, url):
    r = await _connect(client, auth_headers, url)
    assert r.status_code in (422,) and gh.calls.call_count == 0


async def test_github_errors_surface_clearly(client, auth_headers, gh):
    gh.get(f"{API}/repos/acme/missing").respond(404, json={"message": "Not Found"})
    r = await _connect(client, auth_headers, "https://github.com/acme/missing")
    assert r.status_code == 404 and "not found" in r.json()["error"]["message"].lower()
    gh.get(f"{API}/repos/acme/limited").respond(
        403, headers={"x-ratelimit-remaining": "0"}, json={"message": "rate limit"}
    )
    r = await _connect(client, auth_headers, "https://github.com/acme/limited")
    assert r.status_code == 429 and r.json()["error"]["code"] == "github_rate_limited"
    assert len((await client.get("/api/v1/repositories", headers=auth_headers)).json()) == 0


async def test_download_failures_are_reported_not_silent(client, auth_headers, gh, db):
    files = {
        "a.py": b"def a():\n    return 1\n",
        "b.py": b"def b():\n    return 2\n",
        "c.py": b"def c():\n    return 3\n",
    }
    mock_github_repo(gh, "acme", "flaky", files)
    from app.services.ingestion.source import git_blob_sha
    from tests.helpers import RAW

    gh.get(f"{RAW}/acme/flaky/{'a' * 40}/c.py").respond(500)
    gh.get(f"{API}/repos/acme/flaky/git/blobs/{git_blob_sha(files['c.py'])}").respond(500)
    r = await _connect(client, auth_headers, "https://github.com/acme/flaky")
    await worker.drain()
    repo = (await client.get(f"/api/v1/repositories/{r.json()['repository']['id']}", headers=auth_headers)).json()
    assert repo["status"] == "ready" and repo["is_truncated"] is True and repo["indexed_file_count"] == 2
    assert "could not be downloaded" in repo["status_message"]
    job = (await client.get(f"/api/v1/repositories/{repo['id']}/jobs/latest", headers=auth_headers)).json()
    assert job["report"]["failed_files"][0]["path"] == "c.py"


async def test_delete_cascades(client, auth_headers, gh, fixture_repo, db):
    from sqlalchemy import func

    from app.models import CodeChunk, RepositoryFile

    mock_github_repo(gh, "acme", "shopdemo", read_tree(fixture_repo))
    rid = (await _connect(client, auth_headers)).json()["repository"]["id"]
    await worker.drain()
    assert (await client.delete(f"/api/v1/repositories/{rid}", headers=auth_headers)).status_code == 204
    assert await db.scalar(select(func.count()).select_from(Repository)) == 0
    assert await db.scalar(select(func.count()).select_from(CodeChunk)) == 0
    assert await db.scalar(select(func.count()).select_from(RepositoryFile)) == 0


async def test_restart_recovery_requeues_interrupted_jobs(client, auth_headers, db, fixture_repo):
    from app.models import IndexingJob
    from app.services.ingestion.source import LocalDirSource
    from tests.conftest import make_repo

    repo, job = await make_repo(db)
    job.status = "running"
    await db.commit()
    worker.set_source_factory(lambda r: LocalDirSource(fixture_repo))
    await worker.recover_interrupted_jobs()
    await worker.drain()
    await db.refresh(repo)
    await db.refresh(job)
    assert job.status == "completed" and repo.status == "ready"
    assert (await db.scalar(select(IndexingJob).where(IndexingJob.id == job.id))).phase == "done"


async def test_cancel_indexing(client, auth_headers, other_auth_headers, gh, fixture_repo, db):
    import asyncio

    from app.models import IndexingJob
    from app.services.ingestion.source import LocalDirSource

    started = asyncio.Event()

    class BlockedSource(LocalDirSource):
        async def fetch_meta(self):
            started.set()
            await asyncio.Event().wait()  # never finishes; only cancellation ends it

    worker.set_source_factory(lambda r: BlockedSource(fixture_repo))
    mock_github_repo(gh, "acme", "shopdemo", read_tree(fixture_repo))
    r = await _connect(client, auth_headers)
    repo_id = r.json()["repository"]["id"]
    await asyncio.wait_for(started.wait(), 10)

    assert (await client.post(f"/api/v1/repositories/{repo_id}/cancel", headers=other_auth_headers)).status_code == 404
    c = await client.post(f"/api/v1/repositories/{repo_id}/cancel", headers=auth_headers)
    assert c.status_code == 202 and c.json()["status"] == "cancelled"  # final state is stored before the reply
    await worker.drain()

    job = await db.scalar(select(IndexingJob).where(IndexingJob.repository_id == repo_id))
    await db.refresh(job)
    repo = (await client.get(f"/api/v1/repositories/{repo_id}", headers=auth_headers)).json()
    assert job.status == "cancelled" and job.finished_at is not None
    assert repo["status"] == "failed" and "cancelled" in repo["status_message"]
    # nothing left to cancel
    assert (await client.post(f"/api/v1/repositories/{repo_id}/cancel", headers=auth_headers)).status_code == 409
