# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DocumentCreate(BaseModel):
    document_type: Literal["rounds", "admission", "transfer", "discharge"] = "rounds"
    client_key: str = Field(min_length=1, max_length=80)
    round_id: str | None = None


class EvidenceBinding(BaseModel):
    request_id: str
    text: str = Field(max_length=1000)
    fact_ids: list[str] = Field(max_length=20)
    source_ids: list[str] = Field(default_factory=list, max_length=4)
    requires_review: bool = True


class DocumentSection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(max_length=32)
    editor_json: dict
    bindings: list[EvidenceBinding] = Field(default_factory=list, max_length=200)


class DocumentSave(BaseModel):
    expected_revision: int = Field(ge=0)
    snapshot_id: str | None = None
    sections: list[DocumentSection] = Field(min_length=1, max_length=10)
    pending_note: str = Field(default="", max_length=2000)


class DocumentOrganize(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0)
    expected_input_revision: int = Field(ge=0)
    request_key: str = Field(min_length=1, max_length=80)


class DocumentConfirm(BaseModel):
    expected_revision: int = Field(ge=1)
    acknowledged: bool
