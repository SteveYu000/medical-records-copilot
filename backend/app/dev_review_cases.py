# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Generate deterministic review test cases for local development.

Creates active encounters with editable draft documents plus optional prior
encounters, so the reasonableness review can be exercised against a controlled
mix of correct and deliberately faulty records. Never run in production.
"""

from __future__ import annotations

import time
from datetime import datetime

from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.db import session_factory
from app.modules.clinical_facts.models import ClinicalFact
from app.modules.completion.models import CompletionFeedback, CompletionMemory, CompletionRun, CompletionSession
from app.modules.documents.models import ClinicalDocument, DocumentConfirmation, DocumentRevision
from app.modules.documents.service import TEMPLATES, plain_document
from app.modules.identity.models import User
from app.modules.patients.models import Encounter, EncounterGrant, Patient
from app.modules.reasonableness.models import (
    ReasonablenessFinding,
    ReasonablenessGuideline,
    ReasonablenessRun,
    ReasonablenessTerm,
)

PATIENT_PREFIX = "review-patient-"
ENCOUNTER_PREFIX = "review-encounter-"

CASES = [
    {
        "key": "good",
        "label": "合理病历（有既往史）",
        "name": "审查测试-合理病历",
        "sex": "男",
        "birth_date": "1961-03-08",
        "bed": "91",
        "admitted": "2026-10-12T09:00:00+08:00",
        "history": {
            "admitted": "2025-03-10T10:00:00+08:00",
            "discharged": "2025-03-18T10:00:00+08:00",
            "sections": {
                "subjective": "主诉：头晕伴血压升高1周。\n现病史：患者1周前自测血压升高，最高160/95mmHg，伴轻度头晕，无恶心呕吐。",
                "history": "既往史：高血压10年，长期口服氨氯地平5mg每日一次，血压控制在130-140/80-90mmHg。否认糖尿病、冠心病。否认青霉素过敏史。",
                "objective": "查体：神志清，GCS15分，双侧瞳孔等大等圆，对光反射灵敏，四肢肌力Ⅴ级。血压135/85mmHg。",
                "assessment": "初步诊断：高血压病2级（中危）。",
                "plan": "诊疗计划：继续口服氨氯地平，监测血压。",
            },
        },
        "sections": {
            "subjective": "主诉：头痛伴右侧肢体乏力3天。\n现病史：患者3天前无明显诱因出现头痛，伴右侧肢体乏力，无恶心呕吐，无发热。既往高血压10年，长期口服氨氯地平，血压控制可；否认药物过敏史。",
            "objective": "查体：神志清，GCS15分，双侧瞳孔等大等圆，对光反射灵敏，右侧肢体肌力Ⅳ级，左侧Ⅴ级，右侧巴氏征阳性。血压138/82mmHg。",
            "assessment": "初步诊断：左侧额叶脑膜瘤。",
            "plan": "诊疗计划：完善头颅MRI增强扫描，监测血压，择期手术治疗。",
        },
        "facts": [
            ("头痛伴右侧肢体乏力3天。", "confirmed", "subjective"),
            ("既往高血压10年。", "confirmed", "subjective"),
            ("左侧额叶脑膜瘤。", "confirmed", "assessment"),
        ],
        "expected": "无审查提示，总分应为 100（优）；指南检索应命中脑膜瘤/颅内肿瘤。",
    },
    {
        "key": "bad-history",
        "label": "不合理病历（既往史冲突）",
        "name": "审查测试-既往冲突",
        "sex": "男",
        "birth_date": "1956-07-21",
        "bed": "92",
        "admitted": "2026-10-13T09:00:00+08:00",
        "history": {
            "admitted": "2025-05-20T10:00:00+08:00",
            "discharged": "2025-05-28T10:00:00+08:00",
            "sections": {
                "subjective": "主诉：血压控制不佳1月。\n现病史：患者1月来自测血压波动于150-170/90-100mmHg。",
                "history": "既往史：高血压10年，未规律服药；青霉素过敏史（曾出现皮疹）。",
                "objective": "查体：神志清，血压165/98mmHg，心肺腹未见明显异常。",
                "assessment": "初步诊断：高血压病3级（高危）。",
                "plan": "诊疗计划：调整降压方案，监测血压。",
            },
        },
        "sections": {
            "subjective": "主诉：发热伴咳嗽3天。\n现病史：患者3天前受凉后出现发热，最高38.5℃，伴咳嗽、咳黄痰。既往史详见既往病历。",
            "objective": "体温38.2℃，双肺呼吸音粗，右下肺可闻及湿啰音。",
            "assessment": "初步诊断：右下肺肺炎。",
            "plan": "诊疗计划：予青霉素480万U静脉滴注抗感染，补液对症。",
        },
        "facts": [
            ("发热伴咳嗽3天。", "confirmed", "subjective"),
            ("右下肺肺炎。", "confirmed", "assessment"),
        ],
        "expected": "应出现：既往高血压本次未记录血压（黄）、既往青霉素过敏但本次使用青霉素（红）、缺少神经系统查体（黄）、书写规范缺查体（绿）。",
    },
    {
        "key": "incomplete",
        "label": "不合理病历（信息不完整）",
        "name": "审查测试-不完整病历",
        "sex": "女",
        "birth_date": "1968-11-02",
        "bed": "93",
        "admitted": "2026-10-14T09:00:00+08:00",
        "history": None,
        "sections": {
            "subjective": "患者头痛，未按规范记录。",
            "objective": "",
            "assessment": "诊断：考虑脑出血。",
            "plan": "观察。",
        },
        "facts": [
            ("头痛。", "pending", "subjective"),
            ("脑出血。", "pending", "assessment"),
        ],
        "expected": "应出现：缺主诉、缺查体、诊断缺神经查体与影像、事实未确认、书写规范缺项、未记录起病时间；并标记无既往病历。",
    },
    {
        "key": "fact-support",
        "label": "不合理病历（事实支持不足）",
        "name": "审查测试-事实支持不足",
        "sex": "男",
        "birth_date": "1964-01-16",
        "bed": "94",
        "admitted": "2026-10-15T09:00:00+08:00",
        "history": {
            "admitted": "2025-08-01T10:00:00+08:00",
            "discharged": "2025-08-10T10:00:00+08:00",
            "sections": {
                "subjective": "主诉：多饮多尿1月。\n现病史：患者1月前出现多饮多尿，自测空腹血糖偏高。",
                "history": "既往史：2型糖尿病5年，口服二甲双胍0.5g每日两次，血糖控制一般。否认冠心病。否认青霉素过敏史。",
                "objective": "查体：神志清，GCS15分，双侧瞳孔等大等圆，对光反射灵敏，四肢肌力Ⅴ级。BMI 27.0。",
                "assessment": "初步诊断：2型糖尿病。",
                "plan": "诊疗计划：继续二甲双胍治疗，监测血糖。",
            },
        },
        "sections": {
            "subjective": "主诉：发现血糖升高1周。\n现病史：患者1周前体检发现空腹血糖9.2mmol/L，无明显多饮多尿。既往2型糖尿病5年。",
            "objective": "查体：神志清，GCS15分，双侧瞳孔等大等圆，对光反射灵敏，四肢肌力Ⅴ级。BMI 27.5。",
            "assessment": "初步诊断：2型糖尿病。",
            "plan": "诊疗计划：二甲双胍0.5g每日两次，监测血糖。",
        },
        "facts": [
            ("2型糖尿病。", "confirmed", "assessment"),
            ("空腹血糖9.2mmol/L。", "pending", "subjective"),
            ("二甲双胍治疗。", "pending", "plan"),
        ],
        "expected": "应出现：已确认事实占比偏低（1/3，黄）；其余因素应基本正常。",
    },
    {
        "key": "good-no-history",
        "label": "合理病历（无既往史）",
        "name": "审查测试-合理无既往",
        "sex": "女",
        "birth_date": "1978-05-30",
        "bed": "95",
        "admitted": "2026-10-16T09:00:00+08:00",
        "history": None,
        "sections": {
            "subjective": "主诉：反复头痛1月。\n现病史：患者1月前出现反复头痛，以双侧颞部为主，无恶心呕吐，无肢体无力。",
            "objective": "查体：神志清，GCS15分，双侧瞳孔等大等圆，对光反射灵敏，四肢肌力Ⅴ级，病理征阴性。",
            "assessment": "初步诊断：右侧额叶脑膜瘤。",
            "plan": "诊疗计划：完善头颅MRI增强扫描，择期手术治疗。",
        },
        "facts": [
            ("反复头痛1月。", "confirmed", "subjective"),
            ("右侧额叶脑膜瘤。", "confirmed", "assessment"),
        ],
        "expected": "无审查提示，总分应为 100（优）；会标记无既往病历，指南检索应命中脑膜瘤。",
    },
]


def _timestamp(value: str) -> float:
    return datetime.fromisoformat(value).timestamp()


def _sections(document_type: str, texts: dict[str, str]) -> list[dict]:
    return [{"id": key, "title": title, "editor_json": plain_document(texts.get(key, "")),
             "text": texts.get(key, ""), "bindings": []}
            for key, title in TEMPLATES[document_type]]


def _document_text(sections: list[dict]) -> str:
    return "\n\n".join(f"{section['title']}\n{section['text']}" for section in sections if section["text"])


def _encounter(db, patient: Patient, *, external_id: str, department: str, ward: str, bed: str,
               admitted_at: str, discharged_at: str | None, doctor: User) -> Encounter:
    encounter = db.scalar(select(Encounter).where(Encounter.external_id == external_id))
    if encounter is None:
        encounter = Encounter(external_id=external_id, patient_id=patient.id, department=department,
                              ward=ward, bed=bed, admitted_at=admitted_at, discharged_at=discharged_at,
                              synced_at=time.time())
        db.add(encounter)
        db.flush()
    else:
        encounter.patient_id = patient.id
        encounter.department = department
        encounter.ward = ward
        encounter.bed = bed
        encounter.admitted_at = admitted_at
        encounter.discharged_at = discharged_at
    grant = db.scalar(select(EncounterGrant).where(
        EncounterGrant.encounter_id == encounter.id, EncounterGrant.user_id == doctor.id))
    if grant is None:
        db.add(EncounterGrant(encounter_id=encounter.id, user_id=doctor.id))
    return encounter


def _document(db, doctor: User, encounter: Encounter, *, client_key: str, document_type: str,
              texts: dict[str, str], created_at: float, confirmed: bool) -> ClinicalDocument:
    sections = _sections(document_type, texts)
    document = db.scalar(select(ClinicalDocument).where(
        ClinicalDocument.owner_id == doctor.id, ClinicalDocument.client_key == client_key))
    if document is None:
        document = ClinicalDocument(encounter_id=encounter.id, owner_id=doctor.id, client_key=client_key,
                                    document_type=document_type, revision=1, snapshot_id=None,
                                    sections=sections, created_at=created_at, updated_at=created_at,
                                    round_id=None, pending_note="")
        db.add(document)
        db.flush()
    else:
        return document

    revision = DocumentRevision(document_id=document.id, number=1, snapshot_id=None, sections=sections,
                                author_id=doctor.id, created_at=created_at, pending_note="")
    db.add(revision)
    db.flush()
    if confirmed:
        snapshot = db.get(Patient, encounter.patient_id)
        db.add(DocumentConfirmation(
            document_id=document.id, revision=1, revision_id=revision.id, actor_id=doctor.id,
            created_at=created_at,
            patient_context={"encounter_id": encounter.id, "patient_id": encounter.patient_id,
                             "name": snapshot.name, "hospital_no": snapshot.hospital_no,
                             "department": encounter.department, "bed": encounter.bed,
                             "occurred_at": created_at, "actor_name": doctor.name},
            export_text=f"历史病历（只读）\n患者：{snapshot.name} / 住院号：{snapshot.hospital_no}\n\n"
                        + _document_text(sections),
        ))
    return document


def _reset(db, prefix: str = PATIENT_PREFIX) -> None:
    patients = list(db.scalars(select(Patient).where(Patient.external_id.like(f"{prefix}%"))))
    if not patients:
        return
    patient_ids = [item.id for item in patients]
    encounters = list(db.scalars(select(Encounter).where(Encounter.patient_id.in_(patient_ids))))
    encounter_ids = [item.id for item in encounters]
    documents = list(db.scalars(select(ClinicalDocument).where(ClinicalDocument.encounter_id.in_(encounter_ids))))
    document_ids = [item.id for item in documents]
    if document_ids:
        run_ids = list(db.scalars(select(ReasonablenessRun.id).where(
            ReasonablenessRun.document_id.in_(document_ids))))
        if run_ids:
            for model in (ReasonablenessTerm, ReasonablenessGuideline, ReasonablenessFinding):
                db.execute(delete(model).where(model.run_id.in_(run_ids)))
            db.execute(delete(ReasonablenessRun).where(ReasonablenessRun.id.in_(run_ids)))
        completion_ids = list(db.scalars(select(CompletionRun.id).where(
            CompletionRun.document_id.in_(document_ids))))
        if completion_ids:
            db.execute(delete(CompletionFeedback).where(CompletionFeedback.request_id.in_(completion_ids)))
            db.execute(delete(CompletionRun).where(CompletionRun.id.in_(completion_ids)))
        db.execute(delete(CompletionSession).where(CompletionSession.document_id.in_(document_ids)))
        db.execute(delete(DocumentConfirmation).where(DocumentConfirmation.document_id.in_(document_ids)))
        db.execute(delete(DocumentRevision).where(DocumentRevision.document_id.in_(document_ids)))
        db.execute(delete(ClinicalDocument).where(ClinicalDocument.id.in_(document_ids)))
    if encounter_ids:
        db.execute(delete(CompletionMemory).where(CompletionMemory.patient_scope.in_(encounter_ids)))
        db.execute(delete(ClinicalFact).where(ClinicalFact.encounter_id.in_(encounter_ids)))
        db.execute(delete(EncounterGrant).where(EncounterGrant.encounter_id.in_(encounter_ids)))
        db.execute(delete(Encounter).where(Encounter.id.in_(encounter_ids)))
    db.execute(delete(Patient).where(Patient.id.in_(patient_ids)))


def _seed_case(db, doctor: User, case: dict) -> tuple[Encounter, ClinicalDocument]:
    external_id = f"{PATIENT_PREFIX}{case['key']}"
    patient = db.scalar(select(Patient).where(Patient.external_id == external_id))
    if patient is None:
        patient = Patient(external_id=external_id, hospital_no=f"REVIEW-{case['key'].upper()}",
                          name=case["name"], sex=case["sex"], birth_date=case["birth_date"])
        db.add(patient)
        db.flush()
    else:
        patient.hospital_no = f"REVIEW-{case['key'].upper()}"
        patient.name = case["name"]
        patient.sex = case["sex"]
        patient.birth_date = case["birth_date"]

    department = doctor.department or "神经外科"
    current_at = _timestamp(case["admitted"])
    current = _encounter(db, patient, external_id=f"{ENCOUNTER_PREFIX}{case['key']}-current",
                         department=department, ward="审查测试病区", bed=case["bed"],
                         admitted_at=case["admitted"], discharged_at=None, doctor=doctor)
    current_document = _document(db, doctor, current, client_key=f"review-{case['key']}-current-doc",
                                 document_type="rounds", texts=case["sections"],
                                 created_at=current_at + 3600, confirmed=False)

    if case.get("history"):
        history = case["history"]
        history_encounter = _encounter(db, patient, external_id=f"{ENCOUNTER_PREFIX}{case['key']}-history",
                                       department=department, ward="审查测试病区", bed=case["bed"],
                                       admitted_at=history["admitted"], discharged_at=history["discharged"],
                                       doctor=doctor)
        history_at = _timestamp(history["admitted"])
        _document(db, doctor, history_encounter, client_key=f"review-{case['key']}-history-doc",
                  document_type="admission", texts=history["sections"],
                  created_at=history_at + 3600, confirmed=True)

    for index, (statement, status, section) in enumerate(case["facts"]):
        exists = db.scalar(select(ClinicalFact.id).where(
            ClinicalFact.encounter_id == current.id, ClinicalFact.statement == statement))
        if exists is None:
            db.add(ClinicalFact(
                encounter_id=current.id, statement=statement, section=section,
                concept=statement[:80], subject="patient", temporal="current",
                polarity="positive", certainty="certain", event_state="observed",
                source={"kind": "manual", "dev_case": case["key"]}, status=status,
                is_demo=True, author_id=doctor.id,
                reviewer_id=doctor.id if status == "confirmed" else None,
                created_at=current_at + 7200 + index,
            ))
    return current, current_document


def seed_review_cases(*, reset: bool = False) -> None:
    if get_settings().app_env == "production":
        raise SystemExit("生产环境禁止导入审查测试数据")
    with session_factory().begin() as db:
        doctor = db.scalar(select(User).where(User.username == "doctor"))
        if doctor is None:
            raise SystemExit("缺少 doctor 账号，请先运行 seed-demo")
        if reset:
            _reset(db)
            db.flush()
        rows = []
        for case in CASES:
            encounter, document = _seed_case(db, doctor, case)
            rows.append((case, encounter, document))
        db.flush()
        print(f"审查测试数据已导入：{len(rows)} 个活动住院，使用账号 doctor / demo-change-me。")
        print("如需重建，运行：python -m app.cli seed-review-cases --reset")
        for case, encounter, document in rows:
            print(f"\n[{case['label']}] {case['name']}  床号 {case['bed']}")
            print(f"  住院ID: {encounter.id}")
            print(f"  文书ID: {document.id}")
            print(f"  预期: {case['expected']}")
