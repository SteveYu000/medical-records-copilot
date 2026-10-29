# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import time



from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, String, Text, UniqueConstraint

from sqlalchemy.orm import Mapped, mapped_column



from app.core.db import Base, new_id





class ReasonablenessRun(Base):

    """一次病历合理性审查（幂等键：document_id + state_version）。"""



    __tablename__ = "reasonableness_runs"

    __table_args__ = (UniqueConstraint("document_id", "state_version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)

    encounter_id: Mapped[str] = mapped_column(ForeignKey("encounters.id"), index=True)

    document_id: Mapped[str] = mapped_column(ForeignKey("clinical_documents.id"), index=True)

    state_version: Mapped[int] = mapped_column(Integer)

    total_score: Mapped[int] = mapped_column(Integer, default=0)

    grade: Mapped[str] = mapped_column(String(8), default="存疑")

    factor_scores: Mapped[list] = mapped_column(JSON, default=list)

    evidence_graph: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    exam_comparison: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    selection: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    history_timeline: Mapped[list | None] = mapped_column(JSON, nullable=True)

    history_evidence: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    imaging_evidence: Mapped[list | None] = mapped_column(JSON, nullable=True)

    degraded: Mapped[bool] = mapped_column(Boolean, default=False)

    degrade_reason: Mapped[str | None] = mapped_column(String(80))

    model_id: Mapped[str | None] = mapped_column(String(80))

    scored_at: Mapped[float] = mapped_column(Float, default=time.time)





class ReasonablenessTerm(Base):

    """S2 病名拆分结果。"""



    __tablename__ = "reasonableness_terms"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)

    run_id: Mapped[str] = mapped_column(ForeignKey("reasonableness_runs.id"), index=True)

    std_term: Mapped[str] = mapped_column(String(80))

    raw_text: Mapped[str] = mapped_column(String(200))

    category: Mapped[str] = mapped_column(String(24))

    negated: Mapped[bool] = mapped_column(Boolean, default=False)

    certainty: Mapped[str] = mapped_column(String(16), default="unknown")

    kind: Mapped[str] = mapped_column(String(12))

    span_start: Mapped[int] = mapped_column(Integer, default=0)

    span_end: Mapped[int] = mapped_column(Integer, default=0)

    retrieval_keys: Mapped[list] = mapped_column(JSON, default=list)





class ReasonablenessGuideline(Base):

    """S3–S5 命中的指南父块依据。"""



    __tablename__ = "reasonableness_guidelines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)

    run_id: Mapped[str] = mapped_column(ForeignKey("reasonableness_runs.id"), index=True)

    parent_chunk_id: Mapped[str] = mapped_column(String(64))

    doc_id: Mapped[str | None] = mapped_column(String(80))

    heading_path: Mapped[str | None] = mapped_column(String(300))

    parent_content: Mapped[str] = mapped_column(Text, default="")

    matched_child_ids: Mapped[list] = mapped_column(JSON, default=list)

    matched_child_texts: Mapped[list] = mapped_column(JSON, default=list)

    relevance: Mapped[float] = mapped_column(Float, default=0.0)

    relevance_label: Mapped[str] = mapped_column(String(12), default="不相关")

    scores: Mapped[list] = mapped_column(JSON, default=list)

    seeds: Mapped[list] = mapped_column(JSON, default=list)

    low_confidence: Mapped[bool] = mapped_column(Boolean, default=False)





class ReasonablenessRecallQuery(Base):

    """S3 召回链路快照：病名 → 查询 → 命中子块（用于前端图形化追溯）。"""



    __tablename__ = "reasonableness_recall_queries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)

    run_id: Mapped[str] = mapped_column(ForeignKey("reasonableness_runs.id"), index=True)

    scope: Mapped[str] = mapped_column(String(12), default="current")

    term: Mapped[str] = mapped_column(String(80), index=True)

    query: Mapped[str] = mapped_column(String(120))

    query_kind: Mapped[str] = mapped_column(String(16), default="standard")

    query_index: Mapped[int] = mapped_column(Integer, default=0)

    hit_count: Mapped[int] = mapped_column(Integer, default=0)

    error: Mapped[str | None] = mapped_column(String(200), nullable=True)

    hits: Mapped[list] = mapped_column(JSON, default=list)





class ReasonablenessFinding(Base):

    """S6 审查发现（分级提示）。"""



    __tablename__ = "reasonableness_findings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)

    run_id: Mapped[str] = mapped_column(ForeignKey("reasonableness_runs.id"), index=True)

    code: Mapped[str] = mapped_column(String(64))

    severity: Mapped[str] = mapped_column(String(8), default="green")

    factor: Mapped[str] = mapped_column(String(24))

    message: Mapped[str] = mapped_column(Text)

    location: Mapped[str | None] = mapped_column(String(120))

    evidence: Mapped[list] = mapped_column(JSON, default=list)

    suggestion: Mapped[str | None] = mapped_column(Text)

    highlight_start: Mapped[int | None] = mapped_column(Integer)

    highlight_end: Mapped[int | None] = mapped_column(Integer)

    review_status: Mapped[str] = mapped_column(String(16), default="open")

