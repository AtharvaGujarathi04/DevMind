import os

# Must be set before the app is imported.
os.environ.setdefault("ENVIRONMENT", "test")
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://devmind:devmind@localhost:5432/devmind_test"
)
os.environ["RATE_LIMIT_ENABLED"] = "false"
os.environ["EMBEDDING_PROVIDER"] = "local-hash"
os.environ["LLM_PROVIDER"] = "local"
os.environ["GITHUB_TOKEN"] = ""
os.environ["SECRET_KEY"] = "test-secret-key-test-secret-key-test-secret-key"

import subprocess  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.rate_limit import limiter  # noqa: E402
from app.db.session import dispose_engine, get_engine, get_sessionmaker  # noqa: E402
from app.main import create_app  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parent.parent
FIXTURE_REPO = Path(__file__).parent / "fixtures" / "sample_repo"


@pytest.fixture(scope="session", autouse=True)
def _migrate_database():
    """Build the test schema with the real Alembic migrations (not create_all)."""
    env = {**os.environ}
    subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "base"],
        cwd=BACKEND_DIR,
        env=env,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND_DIR, env=env, check=True, capture_output=True
    )
    yield


@pytest_asyncio.fixture(autouse=True)
async def _clean_db(_migrate_database):
    yield
    async with get_engine().begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE users, repositories, repository_files, code_symbols, code_chunks, chunk_embeddings, "
                "conversations, messages, investigations, investigation_evidence, indexing_jobs, user_api_keys CASCADE"
            )
        )
    limiter.reset()


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _dispose():
    yield
    await dispose_engine()


@pytest_asyncio.fixture
async def client():
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def db():
    async with get_sessionmaker()() as session:
        yield session


async def register(
    client: AsyncClient, email: str = "dev@example.com", password: str = "correct-horse-battery", name: str = "Dev"
):
    r = await client.post("/api/v1/auth/register", json={"email": email, "password": password, "display_name": name})
    assert r.status_code == 201, r.text
    return r.json()


@pytest_asyncio.fixture
async def auth_headers(client):
    data = await register(client)
    return {"Authorization": f"Bearer {data['access_token']}"}


@pytest_asyncio.fixture
async def other_auth_headers(client):
    data = await register(client, email="other@example.com", name="Other")
    return {"Authorization": f"Bearer {data['access_token']}"}


@pytest.fixture
def fixture_repo(tmp_path):
    """Sample repository (with files that must be filtered) materialised in a temp dir."""
    from evaluation.fixture import materialize

    return materialize(tmp_path / "shopdemo")


@pytest.fixture(autouse=True)
def _reset_worker_source():
    from app.services.ingestion.worker import set_source_factory

    yield
    set_source_factory(None)


async def make_repo(db, user_email: str = "dev@example.com", full_name: str = "acme/shopdemo"):
    """Insert a local-source repository + queued job for the given user (creating the user if needed)."""
    from sqlalchemy import select

    from app.models import IndexingJob, Repository, User

    user = await db.scalar(select(User).where(User.email == user_email))
    owner, name = full_name.split("/")
    repo = Repository(
        owner_id=user.id,
        source="local",
        gh_owner=owner,
        name=name,
        full_name=full_name,
        url=f"https://github.com/{full_name}",
        status="pending",
    )
    db.add(repo)
    await db.flush()
    job = IndexingJob(repository_id=repo.id, status="queued", phase="queued")
    db.add(job)
    await db.commit()
    return repo, job


async def index_fixture(db, fixture_repo, **kw):
    from app.services.ingestion.pipeline import index_repository
    from app.services.ingestion.source import LocalDirSource

    repo, job = await make_repo(db, **kw)
    await index_repository(repo.id, job.id, LocalDirSource(fixture_repo))
    await db.refresh(repo)
    await db.refresh(job)
    return repo, job
