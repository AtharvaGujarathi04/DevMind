"""In-process background indexing worker.

Jobs are rows in `indexing_jobs`; execution is an asyncio task in the API process (no external broker).
At most `MAX_CONCURRENT_JOBS` run at once. On startup, jobs interrupted by a restart are re-queued;
because indexing is idempotent and resumes from per-file state, this is safe and cheap.
For horizontal scale the same `index_repository` entry point can be driven by a queue consumer.
"""

import asyncio
import logging
from collections.abc import Callable
from uuid import UUID

from sqlalchemy import select

from app.db.session import get_sessionmaker
from app.models import IndexingJob, Repository
from app.services.github.client import GitHubClient
from app.services.ingestion.pipeline import index_repository
from app.services.ingestion.source import GitHubSource, RepoSource

logger = logging.getLogger(__name__)

MAX_CONCURRENT_JOBS = 2
_tasks: set[asyncio.Task] = set()
_semaphore: asyncio.Semaphore | None = None
SourceFactory = Callable[[Repository], RepoSource]


def default_source_factory(repo: Repository) -> RepoSource:
    if repo.source != "github":
        raise ValueError(f"No source factory for repository source '{repo.source}'")
    return GitHubSource(repo.gh_owner, repo.name, GitHubClient())


_source_factory: SourceFactory = default_source_factory


def set_source_factory(factory: SourceFactory | None) -> None:
    """Override how repositories are fetched (used by tests and offline evaluation)."""
    global _source_factory
    _source_factory = factory or default_source_factory


async def _run(repo_id: UUID, job_id: UUID) -> None:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(MAX_CONCURRENT_JOBS)
    async with _semaphore:
        async with get_sessionmaker()() as session:
            repo = await session.get(Repository, repo_id)
        if repo is None:
            return
        source = _source_factory(repo)
        try:
            await index_repository(repo_id, job_id, source)
        except Exception:
            logger.exception("Indexing job %s crashed", job_id)
        finally:
            await source.aclose()


def enqueue_indexing(repo_id: UUID, job_id: UUID) -> asyncio.Task:
    task = asyncio.create_task(_run(repo_id, job_id), name=f"index-{job_id}")
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


async def drain() -> None:
    """Wait for all in-flight indexing tasks (tests, graceful shutdown)."""
    while _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)


async def recover_interrupted_jobs() -> None:
    async with get_sessionmaker()() as session:
        jobs = (await session.scalars(select(IndexingJob).where(IndexingJob.status.in_(["queued", "running"])))).all()
        for job in jobs:
            job.status, job.phase = "queued", "queued"
        await session.commit()
        ids = [(j.repository_id, j.id) for j in jobs]
    for repo_id, job_id in ids:
        logger.info("Re-queueing interrupted indexing job %s", job_id)
        enqueue_indexing(repo_id, job_id)
