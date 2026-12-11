import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ConnectRepositoryRequest(BaseModel):
    url: str = Field(min_length=3, max_length=300)


class RepositoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source: str
    gh_owner: str
    name: str
    full_name: str
    url: str
    description: str | None
    default_branch: str
    head_sha: str | None
    primary_language: str | None
    stars: int | None
    size_kb: int | None
    status: str
    status_message: str | None
    tree_file_count: int
    indexed_file_count: int
    skipped_file_count: int
    symbol_count: int
    chunk_count: int
    indexed_bytes: int
    skip_summary: dict[str, Any]
    language_stats: dict[str, Any]
    is_truncated: bool
    embedding_model: str | None
    embedding_dimensions: int | None
    embedding_semantic: bool | None
    last_indexed_at: datetime | None
    created_at: datetime


class IndexingJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID
    status: str
    phase: str
    commit_sha: str | None
    files_total: int
    files_done: int
    files_unchanged: int
    chunks_total: int
    chunks_embedded: int
    chunks_reused: int
    progress_ratio: float
    error: str | None
    report: dict[str, Any]
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class ConnectResponse(BaseModel):
    repository: RepositoryOut
    job: IndexingJobOut
    already_connected: bool = False


class FileEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    path: str
    language: str | None
    size_bytes: int
    line_count: int
    status: str
    skip_reason: str | None


class SymbolOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    qualified_name: str
    kind: str
    parent_name: str | None
    start_line: int
    end_line: int
    signature: str | None
    docstring: str | None
    calls: list[str]
    file_path: str


class FileDetailOut(BaseModel):
    path: str
    language: str | None
    size_bytes: int
    line_count: int
    status: str
    skip_reason: str | None
    commit_sha: str | None
    content: str | None
    parse_method: str | None
    parse_error: str | None
    imports: list[str]
    has_redactions: bool
    symbols: list[SymbolOut]
    chunk_count: int


class Page(BaseModel):
    items: list[Any]
    total: int
    limit: int
    offset: int
