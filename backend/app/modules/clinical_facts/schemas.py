from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Section = Literal["subjective", "objective", "assessment", "plan", "history", "course"]


class ManualFactInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    statement: str = Field(min_length=1, max_length=500)
    section: Section
    concept: str = Field(min_length=1, max_length=80)
    subject: Literal["patient", "family", "other"] = "patient"
    temporal: Literal["current", "history", "future"] = "current"
    polarity: Literal["positive", "negative", "unknown"] = "unknown"
    certainty: Literal["certain", "suspected", "unknown"] = "certain"
    event_state: Literal["observed", "planned", "ordered", "in_progress", "completed", "result", "cancelled"] = "observed"
    round_id: str | None = None


class FactDecisionInput(BaseModel):
    status: Literal["confirmed", "rejected"]


class ExtractionInput(BaseModel):
    revision_id: str


class TextExtractionInput(BaseModel):
    expected_revision: int = Field(ge=0)


class SnapshotInput(BaseModel):
    encounter_id: str
    expected_version: int = Field(ge=0)
    fact_ids: list[str] = Field(max_length=200)
