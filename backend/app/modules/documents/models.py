# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import time

from sqlalchemy import JSON, Float, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, new_id


class ClinicalDocument(Base):
    __tablename__ = "clinical_documents"
    __table_args__ = (UniqueConstraint("owner_id", "client_key"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    encounter_id: Mapped[str] = mapped_column(ForeignKey("encounters.id"), index=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    client_key: Mapped[str] = mapped_column(String(80))
    document_type: Mapped[str] = mapped_column(String(32))
    revision: Mapped[int] = mapped_column(default=0)
    snapshot_id: Mapped[str | None] = mapped_column(ForeignKey("fact_snapshots.id"))
    sections: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    updated_at: Mapped[float] = mapped_column(Float, default=time.time)
    round_id: Mapped[str | None] = mapped_column(ForeignKey("rounds.id"), index=True)
    pending_note: Mapped[str] = mapped_column(Text, default="")


class DocumentRevision(Base):
    __tablename__ = "document_revisions"
    __table_args__ = (UniqueConstraint("document_id", "number"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    document_id: Mapped[str] = mapped_column(ForeignKey("clinical_documents.id"), index=True)
    number: Mapped[int] = mapped_column()
    snapshot_id: Mapped[str | None] = mapped_column(ForeignKey("fact_snapshots.id"))
    sections: Mapped[list] = mapped_column(JSON)
    author_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    pending_note: Mapped[str] = mapped_column(Text, default="")


class DocumentConfirmation(Base):
    __tablename__ = "document_confirmations"
    __table_args__ = (UniqueConstraint("document_id", "revision"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    document_id: Mapped[str] = mapped_column(ForeignKey("clinical_documents.id"), index=True)
    revision: Mapped[int] = mapped_column()
    revision_id: Mapped[str] = mapped_column(ForeignKey("document_revisions.id"))
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    patient_context: Mapped[dict] = mapped_column(JSON)
    export_text: Mapped[str] = mapped_column(Text)


class DocumentGeneration(Base):
    __tablename__ = "document_generations"
    __table_args__ = (UniqueConstraint("actor_id", "request_key"),
                      UniqueConstraint("document_id", "document_revision"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    document_id: Mapped[str] = mapped_column(ForeignKey("clinical_documents.id"), index=True)
    round_id: Mapped[str] = mapped_column(ForeignKey("rounds.id"))
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    request_key: Mapped[str] = mapped_column(String(80))
    input_revision: Mapped[int] = mapped_column()
    document_revision: Mapped[int] = mapped_column()
    source_signature: Mapped[str] = mapped_column(String(64))
    sources: Mapped[list] = mapped_column(JSON)
    fact_ids: Mapped[list] = mapped_column(JSON)
    extractor: Mapped[str] = mapped_column(String(80))
    model_id: Mapped[str | None] = mapped_column(String(200))
    warnings: Mapped[list] = mapped_column(JSON)
    normalization: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
