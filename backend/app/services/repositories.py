import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.models import IndexingJob, Repository, User
from app.services.github.client import GitHubClient
from app.services.github.urls import RepoRef, parse_repo_url

logger = logging.getLogger(__name__)


async def get_owned_repository(session: AsyncSession, user: User, repo_id: UUID) -> Repository:
    """Ownership check. Other users' repositories are indistinguishable from missing ones (404)."""
    repo = await session.scalar(select(Repository).where(Repository.id == repo_id, Repository.owner_id == user.id))
    if repo is None:
        raise NotFoundError("Repository not found")
    return repo


async def create_or_get_active_job(session: AsyncSession, repo: Repository) -> tuple[IndexingJob, bool]:
    """Idempotent: the partial unique index guarantees one queued/running job per repository."""
    active = await session.scalar(
        select(IndexingJob).where(IndexingJob.repository_id == repo.id, IndexingJob.status.in_(["queued", "running"]))
    )
    if active:
        return active, False
    job = IndexingJob(repository_id=repo.id, status="queued", phase="queued")
    session.add(job)
    repo.status = "pending" if repo.status != "ready" else "indexing"
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        active = await session.scalar(
            select(IndexingJob).where(
                IndexingJob.repository_id == repo.id, IndexingJob.status.in_(["queued", "running"])
            )
        )
        assert active is not None
        return active, False
    return job, True


async def connect_repository(
    session: AsyncSession, user: User, url: str, client: GitHubClient
) -> tuple[Repository, IndexingJob, bool, bool]:
    """Validate the URL, confirm the repository exists on GitHub, persist it and queue indexing.

    Returns (repository, job, created_new_repo, created_new_job).
    """
    ref: RepoRef = parse_repo_url(url)
    info = await client.get_repo(ref.owner, ref.name)  # raises NotFound / rate-limit errors synchronously
    full_name = info.get("full_name") or ref.full_name
    existing = await session.scalar(
        select(Repository).where(Repository.owner_id == user.id, Repository.full_name == full_name)
    )
    if existing:
        job, new_job = (
            await create_or_get_active_job(session, existing)
            if existing.status in {"failed", "pending"}
            else (None, False)
        )
        if job is None:
            job = await session.scalar(
                select(IndexingJob)
                .where(IndexingJob.repository_id == existing.id)
                .order_by(IndexingJob.created_at.desc())
            )
        return existing, job, False, new_job  # type: ignore[return-value]

    gh_owner, name = full_name.split("/", 1)
    repo = Repository(
        owner_id=user.id, source="github", gh_owner=gh_owner, name=name, full_name=full_name, url=f"https://github.com/{full_name}",
        description=info.get("description"), default_branch=info.get("default_branch") or "main", primary_language=info.get("language"),
        stars=info.get("stargazers_count"), size_kb=info.get("size"), status="pending",
    )  # fmt: skip
    session.add(repo)
    await session.flush()
    job = IndexingJob(repository_id=repo.id, status="queued", phase="queued")
    session.add(job)
    await session.commit()
    return repo, job, True, True
