# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Archived term-list schema for existing databases and migration metadata.

Completion uses the text model and corpus; the retired term-list API is removed.
Keep these mappings so upgrades preserve previously stored rows.
"""

import time

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, new_id


class TermEntry(Base):
    __tablename__ = "term_entries"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    department: Mapped[str] = mapped_column(String(80), index=True)
    document_types: Mapped[list] = mapped_column(JSON)
    sections: Mapped[list] = mapped_column(JSON)
    concept: Mapped[str] = mapped_column(String(80))
    trigger: Mapped[str] = mapped_column(String(100))
    text: Mapped[str] = mapped_column(Text)
    mutual_group: Mapped[str | None] = mapped_column(String(80), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    source: Mapped[str] = mapped_column(String(200))
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewer_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class TermVersion(Base):
    __tablename__ = "term_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version: Mapped[int] = mapped_column(Integer, default=0)

