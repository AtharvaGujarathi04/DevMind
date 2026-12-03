import httpx
import pytest
import respx

from app.core.errors import GitHubRateLimitError, NotFoundError, UpstreamError
from app.services.github.client import GitHubClient
from tests.helpers import API, RAW


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    async def fast(_):
        return None

    monkeypatch.setattr("app.services.github.client.asyncio.sleep", fast)


@pytest.fixture
def gh():
    with respx.mock(assert_all_called=False) as router:
        yield router


async def test_not_found_maps_to_404_message(gh):
    gh.get(f"{API}/repos/a/b").respond(404, json={"message": "Not Found"})
    async with GitHubClient(token="") as c:
        with pytest.raises(NotFoundError, match="may not exist or may be private"):
            await c.get_repo("a", "b")


async def test_rate_limit_message_includes_reset_and_hint(gh):
    gh.get(f"{API}/repos/a/b").respond(
        403,
        headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1893456000"},
        json={"message": "API rate limit exceeded"},
    )
    async with GitHubClient(token="") as c:
        with pytest.raises(GitHubRateLimitError) as ei:
            await c.get_repo("a", "b")
    assert "GITHUB_TOKEN" in ei.value.message and "2030-01-01" in ei.value.message
    assert ei.value.status_code == 429


async def test_forbidden_without_rate_limit_is_clear(gh):
    gh.get(f"{API}/repos/a/b").respond(403, json={"message": "Resource not accessible"})
    async with GitHubClient(token="") as c:
        with pytest.raises(UpstreamError, match="private repository"):
            await c.get_repo("a", "b")


async def test_retries_transient_5xx_then_succeeds(gh):
    route = gh.get(f"{API}/repos/a/b")
    route.side_effect = [httpx.Response(502), httpx.Response(503), httpx.Response(200, json={"full_name": "a/b"})]
    async with GitHubClient(token="") as c:
        assert (await c.get_repo("a", "b"))["full_name"] == "a/b"
    assert route.call_count == 3


async def test_gives_up_after_retries(gh):
    gh.get(f"{API}/repos/a/b").respond(500)
    async with GitHubClient(token="") as c:
        with pytest.raises(UpstreamError):
            await c.get_repo("a", "b")


async def test_network_errors_are_retried_and_reported(gh):
    gh.get(f"{API}/repos/a/b").mock(side_effect=httpx.ConnectError("boom"))
    async with GitHubClient(token="") as c:
        with pytest.raises(UpstreamError, match="Could not reach GitHub"):
            await c.get_repo("a", "b")


async def test_fetch_file_falls_back_to_blob_api(gh):
    import base64

    gh.get(f"{RAW}/a/b/{'c' * 40}/x.py").respond(500)
    gh.get(f"{API}/repos/a/b/git/blobs/{'d' * 40}").respond(
        json={"encoding": "base64", "content": base64.b64encode(b"print(1)").decode()}
    )
    async with GitHubClient(token="") as c:
        assert await c.fetch_file("a", "b", "c" * 40, "x.py", "d" * 40) == b"print(1)"


async def test_token_sent_as_bearer_but_never_in_urls(gh):
    route = gh.get(f"{API}/repos/a/b").respond(json={"full_name": "a/b"})
    async with GitHubClient(token="ghp_secret_token_value") as c:
        await c.get_repo("a", "b")
    req = route.calls[0].request
    assert req.headers["authorization"] == "Bearer ghp_secret_token_value"
    assert "ghp_secret" not in str(req.url)


async def test_tree_parsing_flags_truncation(gh):
    gh.get(f"{API}/repos/a/b/git/trees/abc").respond(
        json={
            "sha": "abc",
            "truncated": True,
            "tree": [
                {"path": "a.py", "type": "blob", "size": 3, "sha": "1"},
                {"path": "dir", "type": "tree", "sha": "2"},
                {"path": "sub", "type": "commit", "sha": "3"},
            ],
        }
    )
    async with GitHubClient(token="") as c:
        t = await c.get_tree("a", "b", "abc")
    assert t.truncated and [e.path for e in t.entries] == ["a.py"] and t.submodules == ["sub"]
