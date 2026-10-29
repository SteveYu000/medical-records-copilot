# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from typing import Literal



from pydantic import BaseModel, ConfigDict, Field





class TermView(BaseModel):

    model_config = ConfigDict(from_attributes=True)

    id: str

    std_term: str

    raw_text: str

    category: str

    negated: bool

    certainty: str

    kind: str

    span_start: int

    span_end: int

    retrieval_keys: list = Field(default_factory=list)





class GuidelineView(BaseModel):

    model_config = ConfigDict(from_attributes=True)

    id: str

    parent_chunk_id: str

    doc_id: str | None = None

    heading_path: str | None = None

    parent_content: str

    matched_child_ids: list = Field(default_factory=list)

    matched_child_texts: list = Field(default_factory=list)

    relevance: float

    relevance_label: str

    scores: list = Field(default_factory=list)

    seeds: list = Field(default_factory=list)

    low_confidence: bool

    source: str | None = None

    source_label: str | None = None

    similarity: float | None = None

    similarity_label: str | None = None

    similarity_type: str | None = None

    similarity_threshold: float | None = None





class FindingView(BaseModel):

    model_config = ConfigDict(from_attributes=True)

    id: str

    code: str

    severity: str

    factor: str

    message: str

    location: str | None = None

    evidence: list = Field(default_factory=list)

    suggestion: str | None = None

    highlight_start: int | None = None

    highlight_end: int | None = None

    review_status: str

    source: str | None = None

    source_label: str | None = None

    similarity: float | None = None

    similarity_type: str | None = None





class ReviewRunView(BaseModel):

    model_config = ConfigDict(from_attributes=True)

    id: str

    encounter_id: str

    document_id: str

    state_version: int

    total_score: int

    grade: str

    factor_scores: list = Field(default_factory=list)

    degraded: bool

    degrade_reason: str | None = None

    no_evidence: bool = False

    model_id: str | None = None

    scored_at: float

    terms: list[TermView] = Field(default_factory=list)

    guidelines: list[GuidelineView] = Field(default_factory=list)

    findings: list[FindingView] = Field(default_factory=list)

    evidence_graph: dict | None = None

    provenance: dict | None = None

    exam_comparison: dict | None = None

    selection: dict | None = None

    history_timeline: list[dict] | None = None

    history_evidence: dict | None = None

    imaging_evidence: list[dict] | None = None





class RecallQueryView(BaseModel):

    term: str

    query: str

    query_kind: str

    scope: str = "current"

    query_index: int

    hit_count: int

    error: str | None = None





class RecallChainView(BaseModel):

    run_id: str

    mode: str

    summary: str

    nodes: list[dict] = Field(default_factory=list)

    edges: list[dict] = Field(default_factory=list)

    queries: list[RecallQueryView] = Field(default_factory=list)





FactorName = Literal["timeline", "completeness", "triad_consistency",

                     "history_consistency", "fact_support", "norm_conformance"]





class FindingDecisionInput(BaseModel):

    review_status: Literal["acknowledged", "not_applicable", "open"] = "acknowledged"





class QuestionDecisionInput(BaseModel):

    status: Literal["deferred", "open", "supplemented"] = "deferred"

    note: str | None = None

