from typing import Any, Literal

from pydantic import BaseModel, Field


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    top_k: int = Field(8, ge=1, le=30)
    language: str | None = Field(None, max_length=32)
    path_prefix: str | None = Field(None, max_length=300)
    mode: Literal["hybrid", "vector", "keyword"] = "hybrid"
    rerank: bool | None = None


class SearchResponse(BaseModel):
    results: list[dict[str, Any]]
    evidence: str
    timings_ms: dict[str, float]
    candidate_counts: dict[str, int]
    query: dict[str, Any]
    embedding: dict[str, Any]
