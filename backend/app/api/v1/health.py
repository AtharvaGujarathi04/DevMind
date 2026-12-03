from fastapi import APIRouter
from sqlalchemy import text

from app.api.deps import SessionDep
from app.core.config import get_settings

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@router.get("/health/ready")
async def ready(session: SessionDep) -> dict:
    """Readiness: database reachable and pgvector installed."""
    await session.execute(text("SELECT 1"))
    ext = await session.scalar(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'"))
    s = get_settings()
    return {
        "status": "ok" if ext else "degraded",
        "database": "ok",
        "pgvector": ext or "missing",
        "embedding": {
            "provider": s.embedding_provider,
            "model": s.embedding_model,
            "dimensions": s.embedding_dimensions,
        },
        "llm": {"provider": s.llm_provider, "configured": s.llm_provider != "local" and bool(s.llm_api_key)},
    }
