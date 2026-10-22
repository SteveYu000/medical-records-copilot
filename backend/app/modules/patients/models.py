# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, new_id


class Patient(Base):
    __tablename__ = "patients"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    external_id: Mapped[str] = mapped_column(String(80), unique=True)
    hospital_no: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(80), index=True)
    sex: Mapped[str] = mapped_column(String(10))
    birth_date: Mapped[str] = mapped_column(String(10))


class Encounter(Base):
    __tablename__ = "encounters"
    __table_args__ = (Index("ix_encounter_department_discharge", "department", "discharged_at"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    external_id: Mapped[str] = mapped_column(String(80), unique=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    department: Mapped[str] = mapped_column(String(80))
    ward: Mapped[str] = mapped_column(String(80))
    bed: Mapped[str] = mapped_column(String(20))
    admitted_at: Mapped[str] = mapped_column(String(32))
    discharged_at: Mapped[str | None] = mapped_column(String(32))
    synced_at: Mapped[float] = mapped_column()


class EncounterGrant(Base):
    __tablename__ = "encounter_grants"
    __table_args__ = (UniqueConstraint("encounter_id", "user_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    encounter_id: Mapped[str] = mapped_column(ForeignKey("encounters.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
