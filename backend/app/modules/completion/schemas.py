from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.clinical_facts.schemas import Section


class SectionContext(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Section
    text: str = Field(max_length=4000)


class CompletionContext(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    editor_session_id: UUID
    input_seq: int = Field(ge=0, le=1000000000)
    local_version: int = Field(ge=0, le=1000000000)
    document_revision: int = Field(ge=0)
    section_id: Section
    prefix: str = Field(default="", max_length=8000)
    suffix: str = Field(default="", max_length=1000)
    cursor: int = Field(ge=0, le=1000000)
    snapshot_id: str | None = Field(default=None, max_length=36)
    document_sections: list[SectionContext] = Field(default_factory=list, max_length=6)
    # Compatibility only; completion neither reads nor depends on the term list.
    term_version: int | None = Field(default=None, ge=0, deprecated=True)
    remaining_budget_ms: int = Field(default=8000, ge=1, le=15000)


class CancelInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    editor_session_id: UUID
    input_seq: int = Field(ge=0, le=1000000000)
    local_version: int = Field(ge=0, le=1000000000)


class FeedbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["accepted", "rejected", "ignored", "undone", "modified"]
    candidate_id: str = Field(default="", max_length=36)


class AcceptInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate_id: str = Field(min_length=1, max_length=36)

