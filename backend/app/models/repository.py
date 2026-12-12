import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    Computed,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.config import get_settings
from app.db.base import UUIDPK, Base, Timestamps

EMBEDDING_DIM = get_settings().embedding_dimensions


class Repository(Base, UUIDPK, Timestamps):
    __tablename__ = "repositories"
    __table_args__ = (UniqueConstraint("owner_id", "full_name", name="uq_repositories_owner_full_name"),)

    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    source: Mapped[str] = mapped_column(String(16), default="github")  # github | local (eval/tests only)
    gh_owner: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(100))
    full_name: Mapped[str] = mapped_column(String(201))
    url: Mapped[str] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_branch: Mapped[str] = mapped_column(String(255), default="main")
    head_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    primary_language: Mapped[str | None] = mapped_column(String(64), nullable=True)
    stars: Mapped[int | None] = mapped_column(Integer, nullable=True)
    size_kb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # pending | indexing | ready | failed
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    status_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    tree_file_count: Mapped[int] = mapped_column(Integer, default=0)
    indexed_file_count: Mapped[int] = mapped_column(Integer, default=0)
    skipped_file_count: Mapped[int] = mapped_column(Integer, default=0)
    symbol_count: Mapped[int] = mapped_column(Integer, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    indexed_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    skip_summary: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    language_stats: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    is_truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    embedding_model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    embedding_dimensions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    embedding_semantic: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RepositoryFile(Base, UUIDPK, Timestamps):
    __tablename__ = "repository_files"
    __table_args__ = (
        UniqueConstraint("repository_id", "path", name="uq_repository_files_repo_path"),
        Index("ix_repository_files_repo_status", "repository_id", "status"),
    )

    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), index=True
    )
    path: Mapped[str] = mapped_column(String(1024))
    language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    blob_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    line_count: Mapped[int] = mapped_column(Integer, default=0)
    # indexed | skipped | failed
    status: Mapped[str] = mapped_column(String(16), default="indexed")
    skip_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parse_method: Mapped[str | None] = mapped_column(String(24), nullable=True)  # ast | tree-sitter | fallback
    parse_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    imports: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    has_redactions: Mapped[bool] = mapped_column(Boolean, default=False)
    pipeline_version: Mapped[int] = mapped_column(Integer, default=1)


class CodeSymbol(Base, UUIDPK, Timestamps):
    __tablename__ = "code_symbols"
    __table_args__ = (
        Index("ix_code_symbols_repo_name", "repository_id", "name"),
        Index("ix_code_symbols_calls", "calls", postgresql_using="gin"),
    )

    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), index=True
    )
    file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repository_files.id", ondelete="CASCADE"), index=True
    )
    file_path: Mapped[str] = mapped_column(String(1024))
    name: Mapped[str] = mapped_column(String(300))
    qualified_name: Mapped[str] = mapped_column(String(600))
    kind: Mapped[str] = mapped_column(String(24))  # class | function | method | interface | enum | module
    parent_name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    start_line: Mapped[int] = mapped_column(Integer)
    end_line: Mapped[int] = mapped_column(Integer)
    signature: Mapped[str | None] = mapped_column(Text, nullable=True)
    docstring: Mapped[str | None] = mapped_column(Text, nullable=True)
    calls: Mapped[list[Any]] = mapped_column(JSONB, default=list)


class CodeChunk(Base, UUIDPK, Timestamps):
    """Retrievable unit of code. Embeddings live in `chunk_embeddings` so text/metadata stay separate."""

    __tablename__ = "code_chunks"
    __table_args__ = (
        UniqueConstraint("file_id", "chunk_index", name="uq_code_chunks_file_index"),
        Index("ix_code_chunks_repo_path", "repository_id", "file_path"),
        Index("ix_code_chunks_repo_symbol", "repository_id", "symbol_name"),
        Index("ix_code_chunks_tsv", "tsv", postgresql_using="gin"),
    )

    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), index=True
    )
    file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repository_files.id", ondelete="CASCADE"), index=True
    )
    symbol_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("code_symbols.id", ondelete="SET NULL"), nullable=True
    )
    commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    file_path: Mapped[str] = mapped_column(String(1024))
    language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    symbol_name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    symbol_kind: Mapped[str] = mapped_column(String(24))
    parent_name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    start_line: Mapped[int] = mapped_column(Integer)
    end_line: Mapped[int] = mapped_column(Integer)
    chunk_index: Mapped[int] = mapped_column(Integer)
    part: Mapped[int] = mapped_column(Integer, default=1)
    parts_total: Mapped[int] = mapped_column(Integer, default=1)
    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    search_text: Mapped[str] = mapped_column(Text)
    tsv: Mapped[Any] = mapped_column(
        TSVECTOR, Computed("to_tsvector('simple', search_text || ' ' || content)", persisted=True)
    )
    chunking_method: Mapped[str] = mapped_column(String(24), default="ast")


class ChunkEmbedding(Base):
    __tablename__ = "chunk_embeddings"
    __table_args__ = (
        Index("ix_chunk_embeddings_repo_input", "repository_id", "model", "input_hash"),
        Index(
            "ix_chunk_embeddings_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    chunk_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("code_chunks.id", ondelete="CASCADE"), primary_key=True
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), index=True
    )
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIM))
    model: Mapped[str] = mapped_column(String(120))
    dimensions: Mapped[int] = mapped_column(Integer)
    input_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class IndexingJob(Base, UUIDPK, Timestamps):
    __tablename__ = "indexing_jobs"
    __table_args__ = (
        # At most one active job per repository -> POST /repositories is idempotent under races.
        Index(
            "uq_indexing_jobs_active_per_repo",
            "repository_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )

    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), index=True
    )
    # queued | running | completed | failed
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    phase: Mapped[str] = mapped_column(String(32), default="queued")
    commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    files_total: Mapped[int] = mapped_column(Integer, default=0)
    files_done: Mapped[int] = mapped_column(Integer, default=0)
    chunks_total: Mapped[int] = mapped_column(Integer, default=0)
    chunks_embedded: Mapped[int] = mapped_column(Integer, default=0)
    chunks_reused: Mapped[int] = mapped_column(Integer, default=0)
    files_unchanged: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    report: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    progress_ratio: Mapped[float] = mapped_column(Float, default=0.0)
