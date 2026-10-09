import time

from sqlalchemy import JSON, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, new_id


class CompletionRun(Base):
    __tablename__ = "completion_runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("clinical_documents.id"), index=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    editor_session_id: Mapped[str] = mapped_column(String(36), index=True)
    input_seq: Mapped[int] = mapped_column(Integer)
    mode: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="running", index=True)
    context: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[float] = mapped_column(Float, default=time.time, index=True)
    finished_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class CompletionSession(Base):
    __tablename__ = "completion_sessions"
    document_id: Mapped[str] = mapped_column(ForeignKey("clinical_documents.id"), primary_key=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    editor_session_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    input_seq: Mapped[int] = mapped_column(Integer)
    local_version: Mapped[int] = mapped_column(Integer)


class CompletionFeedback(Base):
    __tablename__ = "completion_feedback"
    __table_args__ = (UniqueConstraint("request_id", "action", "candidate_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    request_id: Mapped[str] = mapped_column(ForeignKey("completion_runs.id"), index=True)
    action: Mapped[str] = mapped_column(String(20))
    candidate_id: Mapped[str] = mapped_column(String(36), default="")
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class InferenceSlot(Base):
    __tablename__ = "inference_slots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    lease_until: Mapped[float] = mapped_column(Float, default=0)

