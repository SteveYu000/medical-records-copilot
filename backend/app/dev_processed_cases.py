# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Import the processed_data review set into the local development database.

The dataset lives outside the repository at ``<workspace>/processed_data``.
Each clean/current/history case becomes a separate local patient for the
``doctor`` account so it can be inspected in the workstation UI.

Usage:
    python -m app.cli seed-processed-cases --reset
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.db import session_factory
from app.dev_review_cases import _encounter
from app.modules.clinical_facts.models import ClinicalFact, FactHead, FactSnapshot
from app.modules.completion.models import (
    CompletionFeedback,
    CompletionMemory,
    CompletionRun,
    CompletionSession,
)
from app.modules.documents.models import (
    ClinicalDocument,
    DocumentConfirmation,
    DocumentGeneration,
    DocumentRevision,
)
from app.modules.documents.service import TEMPLATES, plain_document
from app.modules.identity.models import User
from app.modules.patients.models import Encounter, EncounterGrant, Patient
from app.modules.reasonableness.models import (
    ReasonablenessFinding,
    ReasonablenessGuideline,
    ReasonablenessRecallQuery,
    ReasonablenessRun,
    ReasonablenessTerm,
)
from app.modules.rounds.models import Round

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "processed_data"
PATIENT_PREFIX = "processed-patient-"
ENCOUNTER_PREFIX = "processed-encounter-"
ROUND_PREFIX = "processed-round-"
DOC_PREFIX = "processed-doc-"

SOURCES = (
    ("clean", "clean/cases.jsonl"),
    ("current", "defects/current/cases.jsonl"),
    ("history", "defects/history/cases.jsonl"),
)

SECTION_GROUPS = {
    "subjective": {"chief_complaint", "present_illness", "past_history",
                    "personal_history", "marital_history", "family_history"},
    "objective": {"admission_status", "discharge_status"},
    "assessment": {"admission_diagnosis", "preop_diagnosis", "intraop_diagnosis"},
    "plan": {"hospital_course", "operation_note", "discharge_orders"},
}
CATEGORY_SECTION = {
    "diagnosis": "assessment",
    "symptom": "subjective",
    "plan": "plan",
    "exam": "objective",
    "lab": "objective",
}


def _iso(value: str | None) -> str | None:
    if not value:
        return None
    text = value.strip()
    if len(text) == 10:
        text += "T09:00:00+08:00"
    return text


def _timestamp(value: str | None, fallback: float | None = None) -> float:
    text = _iso(value)
    if text:
        try:
            parsed = datetime.fromisoformat(text)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone(timedelta(hours=8)))
            return parsed.timestamp()
        except ValueError:
            pass
    return fallback if fallback is not None else time.time()


def _round_texts(case: dict) -> dict[str, str]:
    groups: dict[str, list[str]] = {key: [] for key in SECTION_GROUPS}
    for section in case.get("sections", []):
        text = (section.get("text") or "").strip()
        if not text:
            continue
        section_id = section.get("id")
        for group, ids in SECTION_GROUPS.items():
            if section_id in ids:
                groups[group].append(text)
                break
    return {key: "\n".join(parts) for key, parts in groups.items()}


def _sections(document_type: str, texts: dict[str, str]) -> list[dict]:
    return [
        {
            "id": key,
            "title": title,
            "editor_json": plain_document(texts.get(key, "")),
            "text": texts.get(key, ""),
            "bindings": [],
        }
        for key, title in TEMPLATES[document_type]
    ]


def _patient(db, doctor: User, case: dict, variant: str, index: int) -> Patient:
    case_id = str(case["case_id"])
    external_id = f"{PATIENT_PREFIX}{variant}-{case_id}"[:80]
    patient = db.scalar(select(Patient).where(Patient.external_id == external_id))
    subtype = str(case.get("subtype") or "脑血管病")
    name = f"PD-{variant}-{case_id}-{subtype}"[:80]
    hospital_no = f"PD{variant[0].upper()}-{case_id}"[:80]
    if patient is None:
        patient = Patient(external_id=external_id, hospital_no=hospital_no, name=name,
                          sex="男" if index % 2 else "女", birth_date="1970-01-01")
        db.add(patient)
        db.flush()
    else:
        patient.hospital_no = hospital_no
        patient.name = name
        patient.sex = "男" if index % 2 else "女"
        patient.birth_date = "1970-01-01"
    return patient


def _round(db, doctor: User, encounter: Encounter, variant: str, case: dict, occurred_at: float) -> Round:
    client_key = f"{ROUND_PREFIX}{variant}-{case['case_id']}"[:80]
    item = db.scalar(select(Round).where(Round.owner_id == doctor.id, Round.client_key == client_key))
    if item is None:
        item = Round(encounter_id=encounter.id, owner_id=doctor.id, client_key=client_key,
                     status="open", created_at=occurred_at, occurred_at=occurred_at,
                     input_revision=1, input_text=case.get("full_text") or "",
                     updated_at=occurred_at)
        db.add(item)
        db.flush()
    else:
        item.encounter_id = encounter.id
        item.input_revision = 1
        item.input_text = case.get("full_text") or ""
    return item


def _document(db, doctor: User, encounter: Encounter, round_item: Round | None, *,
              variant: str, case_id: str, suffix: str, document_type: str,
              texts: dict[str, str], created_at: float, confirmed: bool) -> ClinicalDocument:
    client_key = f"{DOC_PREFIX}{variant}-{case_id}-{suffix}"[:80]
    item = db.scalar(select(ClinicalDocument).where(
        ClinicalDocument.owner_id == doctor.id, ClinicalDocument.client_key == client_key))
    if item is not None:
        return item
    sections = _sections(document_type, texts)
    item = ClinicalDocument(encounter_id=encounter.id, owner_id=doctor.id, client_key=client_key,
                            document_type=document_type, revision=1, snapshot_id=None,
                            sections=sections, created_at=created_at, updated_at=created_at,
                            round_id=round_item.id if round_item else None, pending_note="")
    db.add(item)
    db.flush()
    revision = DocumentRevision(document_id=item.id, number=1, snapshot_id=None, sections=sections,
                                author_id=doctor.id, created_at=created_at, pending_note="")
    db.add(revision)
    db.flush()
    if confirmed:
        patient = db.get(Patient, encounter.patient_id)
        export = "\n".join(f"{section['title']}\n{section['text']}"
                           for section in sections if section["text"])
        db.add(DocumentConfirmation(
            document_id=item.id, revision=1, revision_id=revision.id, actor_id=doctor.id,
            created_at=created_at,
            patient_context={"encounter_id": encounter.id, "patient_id": patient.id,
                             "name": patient.name, "hospital_no": patient.hospital_no,
                             "department": encounter.department, "bed": encounter.bed,
                             "occurred_at": created_at, "actor_name": doctor.name},
            export_text="历史病历（只读）\n" + export,
        ))
    return item


def _facts(db, doctor: User, encounter: Encounter, case: dict, created_at: float) -> None:
    for fact in case.get("facts", []):
        statement = str(fact.get("text") or "").strip()
        if not statement:
            continue
        status = str(fact.get("status") or "confirmed")
        if status not in {"confirmed", "pending", "excluded"}:
            status = "confirmed"
        existing = db.scalar(select(ClinicalFact.id).where(
            ClinicalFact.encounter_id == encounter.id, ClinicalFact.statement == statement))
        if existing:
            continue
        db.add(ClinicalFact(
            encounter_id=encounter.id, statement=statement,
            section=CATEGORY_SECTION.get(str(fact.get("category") or ""), "subjective"),
            concept=statement[:80], subject="patient", temporal="current",
            polarity="positive", certainty="certain", event_state="observed",
            source={"kind": "processed", "case_id": case.get("case_id"),
                    "source": case.get("source", {})},
            status=status, is_demo=True, author_id=doctor.id,
            reviewer_id=doctor.id if status == "confirmed" else None,
            created_at=created_at,
        ))


def reset_processed(db) -> None:
    patients = list(db.scalars(select(Patient).where(Patient.external_id.like(f"{PATIENT_PREFIX}%"))))
    if not patients:
        return
    patient_ids = [item.id for item in patients]
    encounters = list(db.scalars(select(Encounter).where(Encounter.patient_id.in_(patient_ids))))
    encounter_ids = [item.id for item in encounters]
    documents = list(db.scalars(select(ClinicalDocument).where(
        ClinicalDocument.encounter_id.in_(encounter_ids)))) if encounter_ids else []
    document_ids = [item.id for item in documents]
    if document_ids:
        run_ids = list(db.scalars(select(ReasonablenessRun.id).where(
            ReasonablenessRun.document_id.in_(document_ids))))
        if run_ids:
            for model in (ReasonablenessRecallQuery, ReasonablenessFinding,
                          ReasonablenessGuideline, ReasonablenessTerm):
                db.execute(delete(model).where(model.run_id.in_(run_ids)))
            db.execute(delete(ReasonablenessRun).where(ReasonablenessRun.id.in_(run_ids)))
        completion_ids = list(db.scalars(select(CompletionRun.id).where(
            CompletionRun.document_id.in_(document_ids))))
        if completion_ids:
            db.execute(delete(CompletionFeedback).where(
                CompletionFeedback.request_id.in_(completion_ids)))
            db.execute(delete(CompletionRun).where(CompletionRun.id.in_(completion_ids)))
        db.execute(delete(CompletionSession).where(
            CompletionSession.document_id.in_(document_ids)))
        db.execute(delete(DocumentGeneration).where(
            DocumentGeneration.document_id.in_(document_ids)))
        db.execute(delete(DocumentConfirmation).where(
            DocumentConfirmation.document_id.in_(document_ids)))
        db.execute(delete(DocumentRevision).where(
            DocumentRevision.document_id.in_(document_ids)))
        db.execute(delete(ClinicalDocument).where(ClinicalDocument.id.in_(document_ids)))
    if encounter_ids:
        db.execute(delete(CompletionMemory).where(
            CompletionMemory.patient_scope.in_(encounter_ids)))
        db.execute(delete(ClinicalFact).where(
            ClinicalFact.encounter_id.in_(encounter_ids)))
        db.execute(delete(FactHead).where(FactHead.encounter_id.in_(encounter_ids)))
        db.execute(delete(FactSnapshot).where(
            FactSnapshot.encounter_id.in_(encounter_ids)))
        db.execute(delete(Round).where(Round.encounter_id.in_(encounter_ids)))
        db.execute(delete(EncounterGrant).where(
            EncounterGrant.encounter_id.in_(encounter_ids)))
        db.execute(delete(Encounter).where(Encounter.id.in_(encounter_ids)))
    db.execute(delete(Patient).where(Patient.id.in_(patient_ids)))


def seed_processed_cases(*, reset: bool = False) -> None:
    if get_settings().app_env == "production":
        raise SystemExit("生产环境禁止导入 processed_data 测试病例")
    if not DATA.is_dir():
        raise SystemExit(f"未找到测试数据目录：{DATA}")

    with session_factory().begin() as db:
        doctor = db.scalar(select(User).where(User.username == "doctor"))
        if doctor is None:
            raise SystemExit("缺少 doctor 账号，请先运行 seed-demo")
        if reset:
            reset_processed(db)
            db.flush()

        counts = {"clean": 0, "current": 0, "history": 0}
        index = 0
        for variant, relative in SOURCES:
            path = DATA / relative
            if not path.is_file():
                raise SystemExit(f"缺少数据文件：{path}")
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                index += 1
                case = json.loads(line)
                case_id = str(case["case_id"])
                patient = _patient(db, doctor, case, variant, index)
                encounter_info = case.get("encounter") or {}
                admitted = _iso(encounter_info.get("admitted_at"))
                current_at = _timestamp(admitted)
                current = _encounter(
                    db, patient,
                    external_id=f"{ENCOUNTER_PREFIX}{variant}-{case_id}-current"[:80],
                    department=str(encounter_info.get("department") or case.get("department") or "神经外科"),
                    ward=f"PROCESSED-{variant.upper()}",
                    bed=f"P{index:03d}",
                    admitted_at=admitted or datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
                    discharged_at=None,
                    doctor=doctor,
                )
                round_item = _round(db, doctor, current, variant, case, current_at)
                _document(db, doctor, current, round_item, variant=variant, case_id=case_id,
                          suffix="rounds", document_type="rounds", texts=_round_texts(case),
                          created_at=current_at + 3600, confirmed=False)
                _facts(db, doctor, current, case, current_at + 7200)

                if variant == "history" and case.get("history"):
                    history = case["history"][0]
                    history_at = _timestamp(history.get("admitted_at"))
                    prior = _encounter(
                        db, patient,
                        external_id=f"{ENCOUNTER_PREFIX}{variant}-{case_id}-history"[:80],
                        department=str(history.get("department") or "神经外科"),
                        ward=f"PROCESSED-{variant.upper()}",
                        bed=f"P{index:03d}",
                        admitted_at=_iso(history.get("admitted_at")) or admitted or "",
                        discharged_at=_iso(history.get("discharged_at")),
                        doctor=doctor,
                    )
                    texts = {key: "" for key, _title in TEMPLATES["admission"]}
                    texts["history"] = str(history.get("full_text") or "").strip()
                    _document(db, doctor, prior, None, variant=variant, case_id=case_id,
                              suffix="history", document_type="admission", texts=texts,
                              created_at=history_at, confirmed=True)
                counts[variant] += 1
        db.flush()

    print(f"processed_data 已导入：{sum(counts.values())} 条（clean {counts['clean']} / "
          f"current {counts['current']} / history {counts['history']}）。")
    print("使用 doctor / demo-change-me 登录，搜索 PD-current / PD-history 查看。")
