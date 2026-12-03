import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, request_id_var
from app.db.session import dispose_engine

logger = logging.getLogger("devmind")


@asynccontextmanager
async def lifespan(_: FastAPI):
    s = get_settings()
    configure_logging(s.log_level, s.log_json)
    logger.info(
        "DevMind API starting (env=%s, embeddings=%s/%s, llm=%s)",
        s.environment,
        s.embedding_provider,
        s.embedding_model,
        s.llm_provider,
    )
    try:
        from app.services.ingestion.worker import recover_interrupted_jobs

        await recover_interrupted_jobs()
    except Exception:  # startup must not fail because recovery failed; surfaced in logs
        logger.exception("Could not recover interrupted indexing jobs")
    try:
        from app.services.investigation.pipeline import recover_interrupted_investigations

        if n := await recover_interrupted_investigations():
            logger.warning("Marked %d interrupted investigation(s) as failed", n)
    except Exception:
        logger.exception("Could not recover interrupted investigations")
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(
        title="DevMind API",
        version="0.1.0",
        description="Repository intelligence: ingest GitHub repos, search code, chat with RAG, investigate issues.",
        lifespan=lifespan,
        docs_url="/docs",
        openapi_url="/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def _request_context(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        request_id_var.set(rid)
        start = time.perf_counter()
        response = await call_next(request)
        response.headers["x-request-id"] = rid
        response.headers["x-content-type-options"] = "nosniff"
        response.headers["referrer-policy"] = "no-referrer"
        logger.info(
            "%s %s -> %s (%.0fms)",
            request.method,
            request.url.path,
            response.status_code,
            (time.perf_counter() - start) * 1000,
        )
        return response

    register_exception_handlers(app)
    app.include_router(api_router, prefix=s.api_prefix)
    return app


app = create_app()
