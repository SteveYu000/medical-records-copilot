from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


EventType = Literal[
    "chief_complaint", "symptom", "history", "allergy", "physical_exam",
    "test", "diagnosis", "medication", "treatment", "plan", "follow_up",
]
ReviewStatus = Literal["pending", "confirmed", "rejected"]
TestStatus = Literal[
    "discussed", "planned", "ordered", "in_progress", "completed", "resulted", "cancelled",
]


class EncounterCreate(BaseModel):
    patient_ref: str = Field(min_length=1, max_length=128)
    department: str = Field(min_length=1, max_length=80)


class EncounterOut(EncounterCreate):
    model_config = ConfigDict(from_attributes=True)
    id: str
    doctor_id: str
    version: int


class TranscriptCreate(BaseModel):
    text: str = Field(min_length=1, max_length=30000)


class TranscriptUpdate(TranscriptCreate):
    pass


class TranscriptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    encounter_id: str
    raw_text: str
    corrected_text: str
    source: str


class ExtractedEvent(BaseModel):
    type: EventType
    text: str = Field(min_length=1, max_length=1000)
    source_quote: str = Field(min_length=1, max_length=1000)
    status: TestStatus | None = None
    polarity: Literal["positive", "negative", "unknown"] = "unknown"
    certainty: Literal["confirmed", "suspected", "unknown"] = "unknown"


class ExtractionResult(BaseModel):
    events: list[ExtractedEvent]


class ManualEventCreate(ExtractedEvent):
    transcript_id: str


class EventReview(BaseModel):
    review_status: Literal["confirmed", "rejected"]


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    encounter_id: str
    transcript_id: str
    type: str
    text: str
    status: str | None
    polarity: str
    certainty: str
    source_quote: str
    review_status: ReviewStatus


class NoteSentence(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    evidence_event_ids: list[str] = Field(min_length=1)


class NoteSection(BaseModel):
    title: str = Field(min_length=1, max_length=50)
    sentences: list[NoteSentence]


class GeneratedNote(BaseModel):
    sections: list[NoteSection] = Field(min_length=1)


class DraftOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    encounter_id: str
    version: int
    state_version: int
    content: str
    evidence_map: list
    model_id: str | None
    confirmed: bool


class DraftEdit(BaseModel):
    content: str = Field(min_length=1, max_length=50000)
    expected_version: int


class ConfirmDraft(BaseModel):
    expected_version: int


class QualityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    draft_id: str
    code: str
    severity: str
    message: str
    resolved: bool


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    encounter_id: str
    kind: str
    status: str
    result_ref: str | None
    error: str | None


class CandidateRequest(BaseModel):
    prefix: str = Field(min_length=1, max_length=30)
    section: str = Field(default="", max_length=50)


class CandidateOut(BaseModel):
    display_text: str
    insert_text: str
    concept_key: str
    concept_value: str
