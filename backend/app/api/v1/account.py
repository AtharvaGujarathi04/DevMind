"""Settings, dashboard and usage endpoints."""

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import CurrentUser, SessionDep
from app.core.config import get_settings
from app.core.errors import ValidationFailure
from app.core.security import encrypt_secret
from app.models import Conversation, IndexingJob, Investigation, Message, Repository, UserApiKey
from app.services.embeddings.providers import get_embedding_provider
from app.services.llm.openai_compat import DEFAULTS
from app.services.llm.resolve import resolve_llm

router = APIRouter(tags=["account"])


class LLMSettingsIn(BaseModel):
    provider: str | None = Field(None, description="groq | openai | null for server default / local mode")
    model: str | None = Field(None, max_length=120)
    api_key: str | None = Field(
        None, min_length=8, max_length=400, description="Write-only. Stored encrypted; never returned."
    )


@router.get("/settings/llm")
async def get_llm_settings(user: CurrentUser, session: SessionDep) -> dict:
    s = get_settings()
    keys = (await session.scalars(select(UserApiKey).where(UserApiKey.user_id == user.id))).all()
    handle = await resolve_llm(session, user)
    if handle.client is not None:
        await handle.client.aclose()
    return {
        "user_provider": user.llm_provider, "user_model": user.llm_model,
        "saved_keys": [{"provider": k.provider, "last4": k.last4} for k in keys],
        "active": handle.describe(),
        "server_default": {"provider": s.llm_provider, "configured": s.llm_provider != "local" and bool(s.llm_api_key)},
        "supported_providers": {p: {"default_model": m} for p, (_, m) in DEFAULTS.items()},
        "embedding": get_embedding_provider().describe(),
    }  # fmt: skip


@router.put("/settings/llm")
async def update_llm_settings(body: LLMSettingsIn, user: CurrentUser, session: SessionDep) -> dict:
    if body.provider is not None and body.provider not in DEFAULTS:
        raise ValidationFailure(f"Unsupported provider. Choose one of: {', '.join(DEFAULTS)}")
    user.llm_provider, user.llm_model = body.provider, (body.model or None)
    if body.api_key and body.provider:
        existing = await session.scalar(
            select(UserApiKey).where(UserApiKey.user_id == user.id, UserApiKey.provider == body.provider)
        )
        enc = encrypt_secret(body.api_key.strip())
        if existing:
            existing.encrypted_key, existing.last4 = enc, body.api_key.strip()[-4:]
        else:
            session.add(
                UserApiKey(user_id=user.id, provider=body.provider, encrypted_key=enc, last4=body.api_key.strip()[-4:])
            )
    await session.commit()
    return await get_llm_settings(user, session)


@router.delete("/settings/llm/keys/{provider}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_key(provider: str, user: CurrentUser, session: SessionDep) -> Response:
    key = await session.scalar(select(UserApiKey).where(UserApiKey.user_id == user.id, UserApiKey.provider == provider))
    if key:
        await session.delete(key)
        if user.llm_provider == provider:
            user.llm_provider = None
        await session.commit()
    return Response(status_code=204)


@router.get("/dashboard")
async def dashboard(user: CurrentUser, session: SessionDep) -> dict:
    """Real aggregates only: nothing is estimated or fabricated."""
    repos = (
        await session.scalars(
            select(Repository).where(Repository.owner_id == user.id).order_by(Repository.created_at.desc())
        )
    ).all()
    convs = (await session.execute(
        select(Conversation, Repository.full_name).join(Repository, Repository.id == Conversation.repository_id).where(Conversation.user_id == user.id).order_by(Conversation.updated_at.desc()).limit(6)
    )).all()  # fmt: skip
    invs = (await session.execute(
        select(Investigation, Repository.full_name).join(Repository, Repository.id == Investigation.repository_id).where(Investigation.user_id == user.id).order_by(Investigation.created_at.desc()).limit(6)
    )).all()  # fmt: skip
    jobs = (await session.execute(
        select(IndexingJob, Repository.full_name).join(Repository, Repository.id == IndexingJob.repository_id).where(Repository.owner_id == user.id).order_by(IndexingJob.created_at.desc()).limit(6)
    )).all()  # fmt: skip
    n_convs = await session.scalar(
        select(func.count()).select_from(Conversation).where(Conversation.user_id == user.id)
    )
    n_invs = await session.scalar(
        select(func.count()).select_from(Investigation).where(Investigation.user_id == user.id)
    )
    n_msgs = await session.scalar(
        select(func.count())
        .select_from(Message)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Conversation.user_id == user.id)
    )
    languages: dict[str, int] = {}
    for r in repos:
        for lang, st in (r.language_stats or {}).items():
            languages[lang] = languages.get(lang, 0) + int(st.get("files", 0))
    activity = [
        *({"type": "conversation", "id": str(c.id), "title": c.title, "repository": name, "repository_id": str(c.repository_id), "at": c.updated_at.isoformat()} for c, name in convs),
        *({"type": "investigation", "id": str(i.id), "title": f"#{i.issue_number} {i.issue_title}", "status": i.status, "repository": name, "repository_id": str(i.repository_id), "at": i.created_at.isoformat()} for i, name in invs),
        *({"type": "indexing", "id": str(j.id), "title": f"Indexing {name}", "status": j.status, "repository": name, "repository_id": str(j.repository_id), "at": (j.finished_at or j.created_at).isoformat()} for j, name in jobs),
    ]  # fmt: skip
    activity.sort(key=lambda a: a["at"], reverse=True)
    return {
        "totals": {
            "repositories": len(repos), "ready": sum(r.status == "ready" for r in repos), "indexed_files": sum(r.indexed_file_count for r in repos),
            "symbols": sum(r.symbol_count for r in repos), "chunks": sum(r.chunk_count for r in repos), "conversations": n_convs or 0,
            "messages": n_msgs or 0, "investigations": n_invs or 0,
        },
        "languages": languages,
        "recent_activity": activity[:10],
        "recent_conversations": [{"id": str(c.id), "title": c.title, "repository": name, "repository_id": str(c.repository_id), "updated_at": c.updated_at.isoformat()} for c, name in convs],
    }  # fmt: skip
