# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import time

from sqlalchemy import JSON, Float, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, new_id


class ClinicalFact(Base):
    __tablename__ = "clinical_facts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    encounter_id: Mapped[str] = mapped_column(ForeignKey("encounters.id"), index=True)
    statement: Mapped[str] = mapped_column(Text)
    section: Mapped[str] = mapped_column(String(32))
    concept: Mapped[str] = mapped_column(String(80))
    subject: Mapped[str] = mapped_column(String(20))
    temporal: Mapped[str] = mapped_column(String(20))
    polarity: Mapped[str] = mapped_column(String(20))
    certainty: Mapped[str] = mapped_column(String(20))
    event_state: Mapped[str] = mapped_column(String(20))
    source: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    is_demo: Mapped[bool] = mapped_column(default=False)
    author_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    reviewer_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class FactHead(Base):
    __tablename__ = "fact_heads"
    encounter_id: Mapped[str] = mapped_column(ForeignKey("encounters.id"), primary_key=True)
    version: Mapped[int] = mapped_column(default=0)
    snapshot_id: Mapped[str | None] = mapped_column(String(36))


class FactSnapshot(Base):
    __tablename__ = "fact_snapshots"
    __table_args__ = (UniqueConstraint("encounter_id", "version"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    encounter_id: Mapped[str] = mapped_column(ForeignKey("encounters.id"), index=True)
    version: Mapped[int] = mapped_column()
    facts: Mapped[list] = mapped_column(JSON)
    author_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
