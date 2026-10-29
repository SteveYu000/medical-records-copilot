# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from typing import Literal



from pydantic import BaseModel, ConfigDict, Field





class ImagingStudyView(BaseModel):

    model_config = ConfigDict(from_attributes=True)

    id: str

    encounter_id: str

    document_id: str | None = None

    kind: str

    filename: str

    note: str = ""

    model_id: str | None = None

    prompt_version: str = ""

    request_id: str = ""

    sha256: str = ""

    mime: str = ""

    width: int = 0

    height: int = 0

    original_width: int = 0

    original_height: int = 0

    bytes: int = 0

    findings: str

    impression: str

    quality: str = ""

    status: str = "draft"

    degraded: bool

    error_code: str = ""

    latency_ms: int = 0

    reviewed_at: float | None = None

    created_at: float





class ImagingAnalysis(BaseModel):

    study: ImagingStudyView

    text: str = Field(description="可直接写入病历的所见/印象文本")

    reused: bool = False





class ImagingDecision(BaseModel):

    status: Literal["confirmed", "rejected"]

