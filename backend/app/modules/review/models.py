# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import time

from sqlalchemy import JSON, Float, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, new_id


class ReviewHead(Base):
    __tablename__ = "review_heads"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    transcript_id: Mapped[str] = mapped_column(ForeignKey("transcripts.id"), unique=True)
    revision: Mapped[int] = mapped_column(default=0)
    current_revision_id: Mapped[str | None] = mapped_column(String(36))


class Revision(Base):
    __tablename__ = "review_revisions"
    __table_args__ = (UniqueConstraint("transcript_id", "number"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    transcript_id: Mapped[str] = mapped_column(ForeignKey("transcripts.id"), index=True)
    number: Mapped[int] = mapped_column()
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("review_revisions.id"))
    text: Mapped[str] = mapped_column(Text)
    changes: Mapped[list] = mapped_column(JSON)
    author_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class Confirmation(Base):
    __tablename__ = "review_confirmations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    revision_id: Mapped[str] = mapped_column(ForeignKey("review_revisions.id"), unique=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    acknowledged_change_ids: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class CorrectionSuggestion(Base):
    __tablename__ = "correction_suggestions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    transcript_id: Mapped[str] = mapped_column(ForeignKey("transcripts.id"), index=True)
    original: Mapped[str] = mapped_column(String(200))
    replacement: Mapped[str] = mapped_column(String(200))
    start: Mapped[int] = mapped_column()
    end: Mapped[int] = mapped_column()
    basis: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    decided_revision_id: Mapped[str | None] = mapped_column(ForeignKey("review_revisions.id"))
