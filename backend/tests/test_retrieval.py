import pytest

from app.services.embeddings.providers import HashingEmbeddingProvider, get_embedding_provider
from app.services.retrieval.query import preprocess_query
from app.services.retrieval.search import hybrid_search
from tests.conftest import index_fixture, register


# ---------------------------------------------------------------- preprocessing
def test_preprocess_extracts_identifiers_paths_keywords():
    q = preprocess_query("Where is `create_jwt` called in server/auth.py and how does getUserById work?")
    assert "create_jwt" in q.identifiers and "getUserById" in q.identifiers
    assert q.paths == ["server/auth.py"]
    assert "jwt" in q.keywords and "user" in q.keywords and "where" not in q.keywords
    assert q.tsquery and "create_jwt" in q.tsquery


def test_followup_uses_only_previous_question_and_only_when_needed():
    prev = "How does order payment processing work?"
    follow = preprocess_query("what happens if it fails?", last_user_question=prev)
    assert follow.rewritten and {"order", "payment"} & set(follow.context_terms)
    standalone = preprocess_query("Where is the database connection initialized?", last_user_question=prev)
    assert not standalone.rewritten and standalone.context_terms == []


def test_tsquery_is_injection_safe():
    q = preprocess_query("'; DROP TABLE users; -- & | ! ( ) :* <->")
    assert q.tsquery is None or all(c.isalnum() or c in "_:*| " for c in q.tsquery)


# ------------------------------------------------------------------ embeddings
async def test_hash_embedder_is_deterministic_normalised_and_relevance_ordered():
    e = HashingEmbeddingProvider("m", 384)
    a, b = await e.embed(["def create_jwt token signing", "def create_jwt token signing"])
    assert a == b and abs(sum(x * x for x in a) - 1) < 1e-6 and len(a) == 384
    q = await e.embed_query("generate jwt token")
    close = await e.embed_query("create_jwt generates a signed token")
    far = await e.embed_query("calculate sales tax for order totals")
    dot = lambda x, y: sum(i * j for i, j in zip(x, y, strict=True))  # noqa: E731
    assert dot(q, close) > dot(q, far)
    assert e.describe()["semantic"] is False


def test_embedding_dimension_mismatch_is_detected(monkeypatch):
    from app.core.config import get_settings
    from app.core.errors import ServiceUnavailableError
    from app.services.embeddings import providers

    monkeypatch.setattr(get_settings(), "embedding_dimensions", 100)
    providers.reset_embedding_provider()
    with pytest.raises(ServiceUnavailableError):
        # hashing provider honours settings so build a mismatching one through the factory contract
        class Bad(providers.EmbeddingProvider):
            name, model, dimensions = "bad", "bad", 7

            async def embed(self, texts):
                return []

        providers._provider = Bad()
        providers._provider = None
        monkeypatch.setattr(providers, "HashingEmbeddingProvider", lambda m, d: Bad())
        providers.get_embedding_provider()
    providers.reset_embedding_provider()


# ----------------------------------------------------------------- retrieval
CASES = [  # (query, file that must be in top-k, optional symbol)
    ("Where is the JWT generated?", "server/auth.py", "create_jwt"),
    ("How does user registration work?", "server/auth.py", "register_user"),
    ("Where is the database connection initialized?", "server/db.py", "init_db"),
    ("How is the order total with tax calculated?", "server/orders.py", "calculate_total"),
    ("What happens when an API request fails?", "server/api.py", "handle_api_error"),
    ("How does the frontend call the backend and retry?", "web/src/apiClient.ts", "request"),
    ("how is stock reserved for an item", "java/src/main/java/shop/InventoryService.java", "reserve"),
    ("add product to shopping cart", "web/src/cart.js", "addToCart"),
]


@pytest.fixture
async def indexed(client, db, fixture_repo):
    await register(client)
    repo, _ = await index_fixture(db, fixture_repo)
    return repo


@pytest.mark.parametrize("query,file,symbol", CASES)
async def test_hybrid_retrieval_finds_expected_code(db, indexed, query, file, symbol):
    res = await hybrid_search(
        db, indexed.id, preprocess_query(query), get_embedding_provider(), top_k=5, total_chunks=indexed.chunk_count
    )
    got = [(c.file_path, c.symbol_name) for c in res.chunks]
    assert (file, symbol) in got, got
    top = res.chunks[0]
    assert top.commit_sha == indexed.head_sha and 0 < top.score <= 1
    assert "fusion" in top.signals


async def test_result_fields_and_line_accuracy(db, indexed, fixture_repo):
    res = await hybrid_search(
        db,
        indexed.id,
        preprocess_query("create_jwt"),
        get_embedding_provider(),
        top_k=3,
        total_chunks=indexed.chunk_count,
    )
    c = res.chunks[0]
    assert (c.file_path, c.symbol_name, c.symbol_kind) == ("server/auth.py", "create_jwt", "function")
    lines = (fixture_repo / c.file_path).read_text().split("\n")
    assert c.content == "\n".join(lines[c.start_line - 1 : c.end_line])
    assert res.evidence == "strong"


async def test_modes_and_filters(db, indexed):
    p = get_embedding_provider()
    q = preprocess_query("reserve stock inventory")
    vec = await hybrid_search(db, indexed.id, q, p, mode="vector", total_chunks=indexed.chunk_count)
    kw = await hybrid_search(db, indexed.id, q, p, mode="keyword", total_chunks=indexed.chunk_count)
    assert vec.candidate_counts["keyword"] == 0 and vec.candidate_counts["vector"] > 0
    assert kw.candidate_counts["vector"] == 0 and kw.candidate_counts["keyword"] > 0
    only_py = await hybrid_search(
        db, indexed.id, preprocess_query("order"), p, language="python", total_chunks=indexed.chunk_count
    )
    assert only_py.chunks and all(c.language == "python" for c in only_py.chunks)
    scoped = await hybrid_search(
        db, indexed.id, preprocess_query("order"), p, path_prefix="server/", total_chunks=indexed.chunk_count
    )
    assert scoped.chunks and all(c.file_path.startswith("server/") for c in scoped.chunks)


async def test_path_and_symbol_exact_match_boost(db, indexed):
    p = get_embedding_provider()
    res = await hybrid_search(
        db, indexed.id, preprocess_query("what is in server/db.py"), p, top_k=4, total_chunks=indexed.chunk_count
    )
    assert res.chunks[0].file_path == "server/db.py"


async def test_exact_and_hnsw_paths_agree(db, indexed, monkeypatch):
    from app.core.config import get_settings

    p = get_embedding_provider()
    q = preprocess_query("how are passwords hashed")
    exact = await hybrid_search(db, indexed.id, q, p, mode="vector", total_chunks=indexed.chunk_count)
    monkeypatch.setattr(get_settings(), "retrieval_exact_scan_max_chunks", 0)
    ann = await hybrid_search(db, indexed.id, q, p, mode="vector", total_chunks=indexed.chunk_count)
    assert [c.chunk_id for c in exact.chunks[:3]] == [c.chunk_id for c in ann.chunks[:3]]


async def test_no_cross_repository_leakage(client, db, fixture_repo, indexed):
    await register(client, email="b@example.com")
    other, _ = await index_fixture(db, fixture_repo, user_email="b@example.com", full_name="b/shop")
    p = get_embedding_provider()
    res = await hybrid_search(db, other.id, preprocess_query("jwt"), p, total_chunks=other.chunk_count)
    from sqlalchemy import select

    from app.models import CodeChunk

    ids = set(await db.scalars(select(CodeChunk.id).where(CodeChunk.repository_id == other.id)))
    assert res.chunks and all(c.chunk_id in ids for c in res.chunks)


async def test_nonsense_query_returns_weak_or_none(db, indexed):
    res = await hybrid_search(
        db, indexed.id, preprocess_query("zzqxv wwkjh"), get_embedding_provider(), total_chunks=indexed.chunk_count
    )
    assert res.evidence in {"weak", "none"}


async def test_rerank_toggle_changes_scores_but_keeps_signals(db, indexed):
    p = get_embedding_provider()
    q = preprocess_query("process payment for order")
    on = await hybrid_search(db, indexed.id, q, p, do_rerank=True, total_chunks=indexed.chunk_count)
    off = await hybrid_search(db, indexed.id, q, p, do_rerank=False, total_chunks=indexed.chunk_count)
    assert "symbol_overlap" in on.chunks[0].signals and "symbol_overlap" not in off.chunks[0].signals
    assert on.chunks[0].symbol_name == "process_payment"


async def test_search_api(client, other_auth_headers, db, fixture_repo, indexed):
    # `indexed` registered dev@example.com, so use its cookie-less bearer by logging in again
    login = await client.post(
        "/api/v1/auth/login", json={"email": "dev@example.com", "password": "correct-horse-battery"}
    )
    h = {"Authorization": f"Bearer {login.json()['access_token']}"}
    r = await client.post(
        f"/api/v1/repositories/{indexed.id}/search", json={"query": "where is the jwt generated", "top_k": 3}, headers=h
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["results"][0]["symbol_name"] == "create_jwt" and body["embedding"]["semantic"] is False
    assert (
        await client.post(f"/api/v1/repositories/{indexed.id}/search", json={"query": "x"}, headers=other_auth_headers)
    ).status_code == 404  # other user
    assert (
        await client.post(f"/api/v1/repositories/{indexed.id}/search", json={"query": ""}, headers=h)
    ).status_code == 422
