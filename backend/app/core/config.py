"""Application configuration, loaded from environment variables (see .env.example)."""

from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_DEFAULT_SECRET = "dev-insecure-secret-change-me-please-0123456789"  # noqa: S105  (dev-only default; rejected in production)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- general -----------------------------------------------------------
    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    log_json: bool = False
    api_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:3000"

    # --- database ----------------------------------------------------------
    database_url: str = "postgresql+asyncpg://devmind:devmind@localhost:5432/devmind"

    # --- auth --------------------------------------------------------------
    secret_key: str = _INSECURE_DEFAULT_SECRET
    access_token_expire_minutes: int = 60 * 24
    cookie_name: str = "devmind_session"
    cookie_secure: bool = False
    password_min_length: int = 10

    # --- GitHub ------------------------------------------------------------
    github_token: str | None = None  # server-side only, never sent to the frontend
    github_api_url: str = "https://api.github.com"
    github_raw_url: str = "https://raw.githubusercontent.com"
    github_timeout_seconds: float = 20.0
    github_max_retries: int = 3
    github_fetch_concurrency: int = 8

    # --- ingestion limits --------------------------------------------------
    max_file_bytes: int = 200_000
    max_repo_files: int = 3_000
    max_repo_bytes: int = 60_000_000
    max_chunk_lines: int = 120
    max_chunk_chars: int = 6_000
    fallback_chunk_lines: int = 60
    fallback_chunk_overlap: int = 8

    # --- embeddings --------------------------------------------------------
    embedding_provider: Literal["local-hash", "openai", "sentence-transformers"] = "local-hash"
    embedding_model: str = "devmind-hash-v1"
    embedding_dimensions: int = 384
    embedding_batch_size: int = 64
    embedding_api_key: str | None = None
    embedding_base_url: str = "https://api.openai.com/v1"
    embedding_max_retries: int = 3

    # --- LLM ---------------------------------------------------------------
    llm_provider: Literal["groq", "openai", "local"] = "local"
    llm_model: str | None = None
    llm_api_key: str | None = None
    llm_base_url: str | None = None
    llm_timeout_seconds: float = 90.0
    llm_max_retries: int = 2
    llm_temperature: float = 0.1
    llm_max_output_tokens: int = 2048

    # --- retrieval / RAG ---------------------------------------------------
    retrieval_top_k: int = 8
    retrieval_candidates: int = 40
    retrieval_rrf_k: int = 60
    retrieval_rerank: bool = True
    retrieval_exact_scan_max_chunks: int = 30_000  # below this, vector search is an exact scan (no HNSW recall loss)
    retrieval_hnsw_ef_search: int = 400
    retrieval_max_per_file: int = 4
    context_max_chunk_lines: int = 90
    context_max_chars: int = 24_000
    context_max_chunks: int = 10
    chat_history_turns: int = 6

    # --- rate limiting -----------------------------------------------------
    rate_limit_enabled: bool = True
    rate_limit_auth_per_minute: int = 10
    rate_limit_default_per_minute: int = 120
    rate_limit_llm_per_minute: int = 20

    @model_validator(mode="after")
    def _check_production_secrets(self) -> "Settings":
        if self.environment == "production":
            if self.secret_key == _INSECURE_DEFAULT_SECRET or len(self.secret_key) < 32:
                raise ValueError("SECRET_KEY must be set to a random value of >= 32 chars in production")
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true in production")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def sync_database_url(self) -> str:
        return (
            self.database_url.replace("+asyncpg", "+psycopg") if "+asyncpg" in self.database_url else self.database_url
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
