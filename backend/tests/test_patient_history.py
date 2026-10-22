# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import time

from sqlalchemy import select

from app.modules.documents.models import ClinicalDocument, DocumentConfirmation, DocumentRevision
from app.modules.identity.models import User
from app.modules.patients.models import Encounter


def _doctor_and_current(environment):
    with environment.begin() as db:
        doctor = db.scalar(select(User).where(User.username == "doctor"))
        current = db.scalar(select(Encounter).where(Encounter.department == doctor.department).limit(1))
        return doctor.id, current.id, current.patient_id, current.admitted_at


def _seed_prior(environment, doctor_id, patient_id, *, admitted, text, confirmed=True):
    with environment.begin() as db:
        encounter = Encounter(external_id=f"test-history-{time.time_ns()}", patient_id=patient_id,
                              department="神经外科", ward="测试病区", bed="01",
                              admitted_at=admitted, discharged_at="2025-12-31T10:00:00+08:00",
                              synced_at=time.time())
        db.add(encounter)
        db.flush()
        sections = [{"id": "history", "title": "既往史", "editor_json": {"type": "doc"},
                     "text": text, "bindings": []}]
        document = ClinicalDocument(encounter_id=encounter.id, owner_id=doctor_id,
                                    client_key=f"test-history-doc-{time.time_ns()}",
                                    document_type="admission", revision=1, sections=sections,
                                    created_at=time.time() - 3600, updated_at=time.time() - 3600,
                                    pending_note="")
        db.add(document)
        db.flush()
        revision = DocumentRevision(document_id=document.id, number=1, sections=sections,
                                    author_id=doctor_id, created_at=time.time() - 3600, pending_note="")
        db.add(revision)
        db.flush()
        if confirmed:
            db.add(DocumentConfirmation(document_id=document.id, revision=1, revision_id=revision.id,
                                        actor_id=doctor_id, created_at=time.time() - 3600,
                                        patient_context={}, export_text=text))
        return encounter.id, document.id


def _seed_current_document(environment, doctor_id, encounter_id, text, revision=2):
    with environment.begin() as db:
        document = ClinicalDocument(encounter_id=encounter_id, owner_id=doctor_id,
                                    client_key=f"test-current-{time.time_ns()}", document_type="admission",
                                    revision=revision,
                                    sections=[{"id": "subjective", "title": "主诉与现病史",
                                               "editor_json": {"type": "doc"}, "text": text, "bindings": []}],
                                    pending_note="", updated_at=time.time())
        db.add(document)
        db.flush()
        return document.id


def test_history_returns_confirmed_prior_records_only(client, environment):
    doctor_id, current_id, patient_id, _ = _doctor_and_current(environment)
    _, older_doc = _seed_prior(environment, doctor_id, patient_id,
                               admitted="2024-01-01T09:00:00+08:00", text="既往高血压10年。")
    _, newer_doc = _seed_prior(environment, doctor_id, patient_id,
                               admitted="2025-06-01T09:00:00+08:00", text="既往2型糖尿病5年。")
    _, draft_doc = _seed_prior(environment, doctor_id, patient_id,
                               admitted="2025-09-01T09:00:00+08:00", text="未确认草稿。",
                               confirmed=False)

    response = client.get(f"/api/encounters/{current_id}/history")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["available"] is True
    ids = [item["document_id"] for item in data["items"]]
    assert ids == [newer_doc, older_doc]
    assert draft_doc not in ids
    assert "糖尿病" in data["text"] and "高血压" in data["text"]
    assert current_id not in {item["encounter_id"] for item in data["items"]}
    timeline = data["timeline"]
    assert [item["document_id"] for item in timeline] == [older_doc, newer_doc]
    assert [item["sequence"] for item in timeline] == [1, 2]
    assert all(item["days_before_current"] is not None for item in timeline)


def test_review_loads_confirmed_patient_history(client, environment):
    doctor_id, current_id, patient_id, _ = _doctor_and_current(environment)
    _seed_prior(environment, doctor_id, patient_id, admitted="2025-06-01T09:00:00+08:00",
                text="既往史：高血压10年，未规律服药。")
    document_id = _seed_current_document(environment, doctor_id, current_id,
                                         "诊断：脑出血。患者诉头痛3小时。")

    result = client.post(f"/api/documents/{document_id}/reasonableness").json()
    codes = {finding["code"] for finding in result["findings"]}
    assert "history_hypertension_unverified" in codes
    assert "history_unavailable" not in (result["degrade_reason"] or "")
    assert result["history_timeline"] and result["history_timeline"][0]["sequence"] == 1
    assert "高血压" in result["history_evidence"]["queries"]
