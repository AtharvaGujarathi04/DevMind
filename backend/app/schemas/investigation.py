import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class InvestigationCreate(BaseModel):
    issue_url: str | None = Field(None, max_length=300)
    issue_number: int | None = Field(None, ge=1, le=10_000_000)

    @model_validator(mode="after")
    def _one_of(self) -> "InvestigationCreate":
        if bool(self.issue_url) == bool(self.issue_number):
            raise ValueError("Provide exactly one of issue_url or issue_number")
        return self


class InvestigationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID
    issue_number: int
    issue_url: str
    issue_title: str
    issue_snapshot: dict[str, Any]
    status: str
    steps: list[Any]
    report: dict[str, Any] | None
    error: str | None
    commit_sha: str | None
    llm_provider: str | None
    llm_model: str | None
    created_at: datetime
    updated_at: datetime


class IssueSummary(BaseModel):
    number: int
    title: str
    state: str
    labels: list[str]
    comments: int
    url: str
    updated_at: str | None
    author: str | None
