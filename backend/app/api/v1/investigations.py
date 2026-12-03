from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select

from app.api.deps import CurrentUser, SessionDep
from app.core.errors import ConflictError, NotFoundError, ValidationFailure
from app.core.rate_limit import rate_limit
from app.models import Investigation
from app.schemas.investigation import InvestigationCreate, InvestigationOut, IssueSummary
from app.services.github.client import GitHubClient
from app.services.github.urls import IssueRef, RepoRef, parse_issue_url
from app.services.investigation.pipeline import enqueue_investigation
from app.services.repositories import get_owned_repository

router = APIRouter(tags=["investigations"])


@router.get("/repositories/{repo_id}/issues", response_model=list[IssueSummary])
async def list_issues(
    repo_id: UUID,
    user: CurrentUser,
    session: SessionDep,
    state: str = Query("open", pattern="^(open|closed|all)$"),
    page: int = Query(1, ge=1, le=20),
) -> list[IssueSummary]:
    """Issues of the connected repository, fetched live from GitHub, to pick one for investigation."""
    repo = await get_owned_repository(session, user, repo_id)
    async with GitHubClient() as gh:
        issues = await gh.list_issues(repo.gh_owner, repo.name, state=state, page=page)
    return [
        IssueSummary(
            number=i["number"], title=i["title"], state=i["state"], labels=[lbl["name"] for lbl in i.get("labels", []) if isinstance(lbl, dict)],
            comments=i.get("comments", 0), url=i["html_url"], updated_at=i.get("updated_at"), author=(i.get("user") or {}).get("login"),
        )
        for i in issues
    ]  # fmt: skip


@router.post(
    "/repositories/{repo_id}/investigations",
    response_model=InvestigationOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(rate_limit("llm", "rate_limit_llm_per_minute"))],
)
async def start_investigation(
    repo_id: UUID, body: InvestigationCreate, user: CurrentUser, session: SessionDep
) -> Investigation:
    repo = await get_owned_repository(session, user, repo_id)
    if repo.status != "ready":
        raise ConflictError(f"Repository is {repo.status}. Investigations need a finished index.")
    if body.issue_url:
        ref: IssueRef = parse_issue_url(body.issue_url)
        if ref.repo.full_name.lower() != repo.full_name.lower():
            raise ValidationFailure(
                f"This issue belongs to {ref.repo.full_name}, but the selected repository is {repo.full_name}."
            )
    else:
        assert body.issue_number
        ref = IssueRef(RepoRef(repo.gh_owner, repo.name), body.issue_number)
    inv = Investigation(
        user_id=user.id,
        repository_id=repo.id,
        issue_number=ref.number,
        issue_url=ref.url,
        issue_title=f"Issue #{ref.number}",
        status="running",
        steps=[],
    )
    session.add(inv)
    await session.commit()
    enqueue_investigation(inv.id)
    return inv


@router.get("/repositories/{repo_id}/investigations", response_model=list[InvestigationOut])
async def list_investigations(
    repo_id: UUID,
    user: CurrentUser,
    session: SessionDep,
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    repo = await get_owned_repository(session, user, repo_id)
    q = (
        select(Investigation)
        .where(Investigation.repository_id == repo.id, Investigation.user_id == user.id)
        .order_by(Investigation.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return list((await session.scalars(q)).all())


async def _owned(session, user, inv_id: UUID) -> Investigation:
    inv = await session.scalar(
        select(Investigation).where(Investigation.id == inv_id, Investigation.user_id == user.id)
    )
    if inv is None:
        raise NotFoundError("Investigation not found")
    return inv


@router.get("/investigations/{inv_id}", response_model=InvestigationOut)
async def get_investigation(inv_id: UUID, user: CurrentUser, session: SessionDep) -> Investigation:
    return await _owned(session, user, inv_id)


@router.delete("/investigations/{inv_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_investigation(inv_id: UUID, user: CurrentUser, session: SessionDep) -> Response:
    inv = await _owned(session, user, inv_id)
    await session.delete(inv)
    await session.commit()
    return Response(status_code=204)
