from pydantic import BaseModel, ConfigDict, Field


class ImagingStudyView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    encounter_id: str
    kind: str
    filename: str
    model_id: str | None = None
    findings: str
    impression: str
    degraded: bool
    created_at: float


class ImagingAnalysis(BaseModel):
    study: ImagingStudyView
    text: str = Field(description="可直接写入病历的所见/印象文本")
