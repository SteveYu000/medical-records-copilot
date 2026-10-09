import time

from sqlalchemy import JSON, Float, ForeignKey, String, UniqueConstraint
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
