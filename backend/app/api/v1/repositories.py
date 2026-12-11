from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select

from app.api.deps import CurrentUser, SessionDep
from app.core.errors import ConflictError, NotFoundError
from app.core.rate_limit import rate_limit
from app.models import CodeChunk, CodeSymbol, IndexingJob, Repository, RepositoryFile
from app.schemas.repository import (
    ConnectRepositoryRequest,
    ConnectResponse,
    FileDetailOut,
    FileEntryOut,
    IndexingJobOut,
    RepositoryOut,
    SymbolOut,
)
from app.schemas.search import SearchRequest, SearchResponse
from app.services import repositories as repo_service
from app.services.embeddings.providers import get_embedding_provider
from app.services.github.client import GitHubClient
from app.services.ingestion.worker import cancel_indexing, enqueue_indexing
from app.services.retrieval.query import preprocess_query
from app.services.retrieval.search import hybrid_search

router = APIRouter(prefix="/repositories", tags=["repositories"])


@router.post(
    "",
    response_model=ConnectResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(rate_limit("connect", "rate_limit_llm_per_minute"))],
)
async def connect_repository(body: ConnectRepositoryRequest, user: CurrentUser, session: SessionDep) -> ConnectResponse:
    """Connect a public GitHub repository and start indexing in the background (idempotent)."""
    async with GitHubClient() as client:
        repo, job, created, new_job = await repo_service.connect_repository(session, user, body.url, client)
    if new_job:
        enqueue_indexing(repo.id, job.id)
    return ConnectResponse(
        repository=RepositoryOut.model_validate(repo),
        job=IndexingJobOut.model_validate(job),
        already_connected=not created,
    )


@router.get("", response_model=list[RepositoryOut])
async def list_repositories(
    user: CurrentUser, session: SessionDep, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)
) -> list[Repository]:
    rows = await session.scalars(
        select(Repository)
        .where(Repository.owner_id == user.id)
        .order_by(Repository.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows)


@router.get("/{repo_id}", response_model=RepositoryOut)
async def get_repository(repo_id: UUID, user: CurrentUser, session: SessionDep) -> Repository:
    return await repo_service.get_owned_repository(session, user, repo_id)


@router.delete("/{repo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_repository(repo_id: UUID, user: CurrentUser, session: SessionDep) -> None:
    repo = await repo_service.get_owned_repository(session, user, repo_id)
    await session.delete(repo)
    await session.commit()


@router.post("/{repo_id}/reindex", response_model=IndexingJobOut, status_code=status.HTTP_202_ACCEPTED)
async def reindex(repo_id: UUID, user: CurrentUser, session: SessionDep) -> IndexingJob:
    repo = await repo_service.get_owned_repository(session, user, repo_id)
    job, created = await repo_service.create_or_get_active_job(session, repo)
    if created:
        enqueue_indexing(repo.id, job.id)
    return job


@router.post("/{repo_id}/cancel", response_model=IndexingJobOut, status_code=status.HTTP_202_ACCEPTED)
async def cancel(repo_id: UUID, user: CurrentUser, session: SessionDep) -> IndexingJob:
    """Cancel the queued/running indexing job. Only works while the job runs in this API process."""
    repo = await repo_service.get_owned_repository(session, user, repo_id)
    job = await session.scalar(
        select(IndexingJob).where(IndexingJob.repository_id == repo.id, IndexingJob.status.in_(["queued", "running"]))
    )
    if job is None:
        raise ConflictError("There is no active indexing job to cancel")
    if not await cancel_indexing(job.id):
        raise ConflictError("The job is not running in this API process (multi-worker setups cannot cancel remotely)")
    await session.refresh(job)
    return job


@router.get("/{repo_id}/jobs/latest", response_model=IndexingJobOut)
async def latest_job(repo_id: UUID, user: CurrentUser, session: SessionDep) -> IndexingJob:
    repo = await repo_service.get_owned_repository(session, user, repo_id)
    job = await session.scalar(
        select(IndexingJob).where(IndexingJob.repository_id == repo.id).order_by(IndexingJob.created_at.desc()).limit(1)
    )
    if job is None:
        raise NotFoundError("No indexing job found")
    return job


@router.get("/{repo_id}/tree", response_model=list[FileEntryOut])
async def file_tree(
    repo_id: UUID, user: CurrentUser, session: SessionDep, include_skipped: bool = True
) -> list[RepositoryFile]:
    repo = await repo_service.get_owned_repository(session, user, repo_id)
    q = select(RepositoryFile).where(RepositoryFile.repository_id == repo.id)
    if not include_skipped:
        q = q.where(RepositoryFile.status == "indexed")
    return list((await session.scalars(q.order_by(RepositoryFile.path))).all())


@router.get("/{repo_id}/file", response_model=FileDetailOut)
async def get_file(
    repo_id: UUID, user: CurrentUser, session: SessionDep, path: str = Query(min_length=1, max_length=1024)
) -> FileDetailOut:
    """The actual indexed file content (secrets redacted at ingestion), with symbols and metadata."""
    repo = await repo_service.get_owned_repository(session, user, repo_id)
    f = await session.scalar(
        select(RepositoryFile).where(RepositoryFile.repository_id == repo.id, RepositoryFile.path == path)
    )
    if f is None:
        raise NotFoundError("File not found in this repository")
    symbols = (
        await session.scalars(select(CodeSymbol).where(CodeSymbol.file_id == f.id).order_by(CodeSymbol.start_line))
    ).all()
    chunk_count = (
        await session.scalar(select(func.count()).select_from(CodeChunk).where(CodeChunk.file_id == f.id)) or 0
    )
    return FileDetailOut(
        path=f.path, language=f.language, size_bytes=f.size_bytes, line_count=f.line_count, status=f.status, skip_reason=f.skip_reason,
        commit_sha=f.commit_sha, content=f.content, parse_method=f.parse_method, parse_error=f.parse_error, imports=f.imports or [],
        has_redactions=f.has_redactions, symbols=[SymbolOut.model_validate(s) for s in symbols], chunk_count=chunk_count,
    )  # fmt: skip


@router.get("/{repo_id}/symbols", response_model=list[SymbolOut])
async def list_symbols(
    repo_id: UUID,
    user: CurrentUser,
    session: SessionDep,
    q: str | None = Query(None, max_length=100),
    limit: int = Query(50, ge=1, le=200),
) -> list[CodeSymbol]:
    repo = await repo_service.get_owned_repository(session, user, repo_id)
    stmt = select(CodeSymbol).where(CodeSymbol.repository_id == repo.id)
    if q:
        stmt = stmt.where(CodeSymbol.qualified_name.ilike(f"%{q.replace('%', '').replace('_', r'\_')}%"))
    return list((await session.scalars(stmt.order_by(CodeSymbol.file_path, CodeSymbol.start_line).limit(limit))).all())


@router.post("/{repo_id}/search", response_model=SearchResponse)
async def search_code(repo_id: UUID, body: SearchRequest, user: CurrentUser, session: SessionDep) -> SearchResponse:
    """Hybrid code search (vector + keyword + symbol/path) with a per-signal score breakdown."""
    repo = await repo_service.get_owned_repository(session, user, repo_id)
    if repo.status != "ready":
        raise ConflictError(f"Repository is {repo.status}; search is available once indexing has finished")
    provider = get_embedding_provider()
    pq = preprocess_query(body.query)
    res = await hybrid_search(
        session, repo.id, pq, provider, top_k=body.top_k, language=body.language, path_prefix=body.path_prefix,
        mode=body.mode, do_rerank=body.rerank, total_chunks=repo.chunk_count,
    )  # fmt: skip
    return SearchResponse(
        results=[c.to_dict() for c in res.chunks], evidence=res.evidence, timings_ms={k: round(v, 2) for k, v in res.timings_ms.items()},
        candidate_counts=res.candidate_counts, query={"keywords": pq.keywords, "identifiers": pq.identifiers, "paths": pq.paths}, embedding=provider.describe(),
    )  # fmt: skip
