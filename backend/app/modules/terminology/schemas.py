from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.clinical_facts.schemas import Section


class TermCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    department: str = Field(default="*", min_length=1, max_length=80)
    document_types: list[Literal["rounds", "admission", "transfer", "discharge"]] = Field(min_length=1, max_length=4)
    sections: list[Section] = Field(min_length=1, max_length=6)
    concept: str = Field(min_length=1, max_length=80)
    trigger: str = Field(min_length=1, max_length=100)
    text: str = Field(min_length=1, max_length=500)
    mutual_group: str | None = Field(default=None, max_length=80)
    source: str = Field(min_length=1, max_length=200)


class TermDecision(BaseModel):
    status: Literal["approved", "rejected", "disabled"]

