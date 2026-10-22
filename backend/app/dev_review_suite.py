# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Generate a 50-case review test matrix with controlled defects.

The cases cover complete records, history inconsistencies, missing content,
diagnosis/exam/imaging inconsistencies, fact-support thresholds, timelines and
normative fields. Expected findings are derived from the same rule predicates
the review service uses, so the report can distinguish missed detections from
unexpected extra findings.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import session_factory
from app.dev_review_cases import _encounter, _reset
from app.modules.clinical_facts.models import ClinicalFact
from app.modules.identity.models import User
from app.modules.patients.models import Patient

SUITE_PREFIX = "review-suite-"
CATEGORY_LABELS = {
    "good_history": "合理·有既往史",
    "good_no_history": "合理·无既往史",
    "history_hypertension": "病史不一致·高血压未核对",
    "history_allergy": "病史不一致·青霉素过敏冲突",
    "history_both": "病史不一致·高血压+过敏",
    "missing_chief": "完整性·缺主诉",
    "missing_exam": "完整性·缺查体",
    "missing_both": "完整性·缺主诉+查体",
    "triad_exam": "三方一致·缺神经查体",
    "triad_imaging": "三方一致·缺影像",
    "fact_support": "事实支持率",
    "timeline": "时间线",
    "norm": "书写规范",
}


def _spec(index: int, category: str, label: str, **overrides) -> dict:
    spec = {
        "key": f"suite-{index:02d}",
        "category": category,
        "label": label,
        "diagnosis": "脑膜瘤",
        "chief": "头痛伴右侧肢体乏力",
        "duration": "3天",
        "has_chief": True,
        "has_present_illness": True,
        "has_exam": True,
        "exam_heading_only": False,
        "has_imaging": True,
        "has_diagnosis_heading": True,
        "time_words": True,
        "has_bp": True,
        "penicillin": False,
        "history": False,
        "history_hypertension": False,
        "history_penicillin": False,
        "facts": None,
        "plan": None,
        "narrative": None,
    }
    spec.update(overrides)
    spec["index"] = index
    spec["name"] = f"测试50-{index:02d}-{label}"
    spec["bed"] = f"{5 + index:02d}"
    base = datetime(2026, 9, 1, 9, 0, tzinfo=timezone(timedelta(hours=8)))
    current = base + timedelta(days=index - 1)
    history = datetime(2025, 1, 1, 9, 0, tzinfo=timezone(timedelta(hours=8))) + timedelta(days=(index - 1) * 3)
    spec["current_admitted"] = current.isoformat()
    spec["history_admitted"] = history.isoformat()
    spec["history_discharged"] = (history + timedelta(days=7)).isoformat()
    spec["expected"] = expected_codes(spec)
    return spec


def _facts(spec: dict) -> list[tuple[str, str, str]]:
    if spec.get("facts"):
        return spec["facts"]
    return [(f"{spec['diagnosis']}。", "confirmed", "assessment"),
            (f"{spec['chief']}。", "confirmed", "subjective")]


def current_sections(spec: dict) -> dict[str, str]:
    if spec.get("narrative"):
        narrative = spec["narrative"]
    elif spec["time_words"]:
        narrative = f"患者{spec['duration']}前出现{spec['chief']}，无恶心呕吐，无发热。"
    else:
        narrative = f"患者出现{spec['chief']}，无恶心呕吐，无发热。"
    chief = ""
    if spec["has_chief"]:
        chief = f"主诉：{spec['chief']}{spec['duration'] + '。' if spec['time_words'] else '。'}"
    if spec["has_present_illness"]:
        subjective = (chief + "\n" if chief else "") + f"现病史：{narrative}"
    else:
        subjective = (chief + "\n" if chief else "") + narrative
    if spec["history"]:
        subjective += "既往史详见既往病历。"

    if spec["has_exam"]:
        objective = "查体：神志清，GCS15分，双侧瞳孔等大等圆，对光反射灵敏，四肢肌力Ⅴ级。"
    elif spec["exam_heading_only"]:
        objective = "查体：体温36.8℃，双肺呼吸音清。"
    else:
        objective = "体温36.8℃，双肺呼吸音清。"
    if spec["has_bp"]:
        objective += "血压138/82mmHg。"

    assessment = (f"初步诊断：{spec['diagnosis']}。" if spec["has_diagnosis_heading"]
                  else f"考虑{spec['diagnosis']}。")

    if spec.get("plan"):
        plan = spec["plan"]
    elif spec["has_imaging"]:
        if spec["diagnosis"] in ("脑出血", "脑梗死", "颅脑损伤"):
            plan = "诊疗计划：完善头颅CT检查，监测生命体征，必要时手术治疗。"
        else:
            plan = "诊疗计划：完善头颅MRI增强扫描，择期手术治疗。"
    else:
        plan = "诊疗计划：对症支持治疗，必要时手术治疗。"
    if spec["penicillin"]:
        plan = "诊疗计划：予青霉素480万U静脉滴注抗感染；" + plan.removeprefix("诊疗计划：")
    return {"subjective": subjective, "objective": objective, "assessment": assessment, "plan": plan}


def current_text(spec: dict) -> str:
    return "\n".join(current_sections(spec).values())


def history_sections(spec: dict) -> dict[str, str]:
    lines = []
    if spec["history_hypertension"]:
        lines.append("高血压10年，未规律服药")
    if spec["history_penicillin"]:
        lines.append("青霉素过敏史（曾出现皮疹）")
    history = "既往史：" + ("；".join(lines) + "。" if lines else "既往体健，否认糖尿病及药物过敏史。")
    return {
        "subjective": "主诉：头晕伴血压升高1周。\n现病史：患者1周前出现头晕，自测血压偏高。",
        "history": history,
        "objective": "查体：神志清，GCS15分，双侧瞳孔等大等圆，对光反射灵敏，四肢肌力Ⅴ级。血压135/85mmHg。",
        "assessment": "初步诊断：高血压病2级。" if spec["history_hypertension"] else "初步诊断：药物过敏史待查。",
        "plan": "诊疗计划：规律服药，监测血压。" if spec["history_hypertension"] else "诊疗计划：避免使用青霉素类药物。",
    }


def expected_codes(spec: dict) -> list[str]:
    text = current_text(spec)
    codes = []
    if "主诉" not in text:
        codes.append("missing_chief_complaint")
    if not re.search(r"神志|意识|瞳孔|肌力|GCS|查体", text):
        codes.append("missing_physical_exam")
    if spec["diagnosis"] and not re.search(r"瞳孔|意识|GCS|神志", text):
        codes.append("triad_missing_exam")
    if spec["diagnosis"] in ("脑出血", "脑梗死", "颅脑损伤") and not spec["has_imaging"]:
        codes.append("triad_missing_imaging")
    if spec["history_hypertension"] and "血压" not in text:
        codes.append("history_hypertension_unverified")
    if spec["history_penicillin"] and "青霉素" in text:
        codes.append("history_allergy_conflict")
    facts = _facts(spec)
    confirmed = sum(1 for _, status, _ in facts if status == "confirmed")
    if facts and confirmed / len(facts) < 0.5:
        codes.append("low_fact_support")
    required = ("主诉", "现病史", "查体", "诊断")
    missing = [name for name in required if name not in text]
    if missing and len(missing) < len(required):
        codes.append("norm_missing_fields")
    if spec["diagnosis"] and not re.search(r"起病|发病|小时|天|周|月|年", text):
        codes.append("timeline_missing_onset")
    return codes


def _build_specs() -> list[dict]:
    specs: list[dict] = []
    index = 0

    def add(category: str, label: str, **overrides):
        nonlocal index
        index += 1
        specs.append(_spec(index, category, label, **overrides))

    good_diagnoses = ["脑膜瘤", "胶质瘤", "垂体瘤", "听神经瘤", "脑膜瘤"]
    for diagnosis in good_diagnoses:
        add("good_history", f"合理有既往-{diagnosis}", diagnosis=diagnosis, history=True,
            history_hypertension=True, has_bp=True)
    for diagnosis in good_diagnoses:
        add("good_no_history", f"合理无既往-{diagnosis}", diagnosis=diagnosis)

    for diagnosis in good_diagnoses:
        add("history_hypertension", f"高血压未核对-{diagnosis}", diagnosis=diagnosis, history=True,
            history_hypertension=True, has_bp=False)
    for diagnosis in ["脑膜瘤", "胶质瘤", "垂体瘤"]:
        add("history_allergy", f"青霉素冲突-{diagnosis}", diagnosis=diagnosis, history=True,
            history_penicillin=True, penicillin=True, has_bp=True)
    for diagnosis in ["脑膜瘤", "胶质瘤"]:
        add("history_both", f"高血压加过敏-{diagnosis}", diagnosis=diagnosis, history=True,
            history_hypertension=True, history_penicillin=True, has_bp=False, penicillin=True)

    for diagnosis in ["脑膜瘤", "胶质瘤", "垂体瘤", "听神经瘤"]:
        add("missing_chief", f"缺主诉-{diagnosis}", diagnosis=diagnosis, has_chief=False)
    for diagnosis in ["脑膜瘤", "胶质瘤"]:
        add("missing_exam", f"缺查体-{diagnosis}", diagnosis=diagnosis, has_exam=False)
    for diagnosis in ["脑膜瘤", "胶质瘤"]:
        add("missing_both", f"缺主诉查体-{diagnosis}", diagnosis=diagnosis, has_chief=False,
            has_exam=False)

    for diagnosis in ["脑膜瘤", "胶质瘤", "垂体瘤", "听神经瘤"]:
        add("triad_exam", f"仅缺神经查体-{diagnosis}", diagnosis=diagnosis, has_exam=False,
            exam_heading_only=True)
    for diagnosis in ["脑出血", "脑梗死", "颅脑损伤", "脑出血"]:
        add("triad_imaging", f"缺影像-{diagnosis}", diagnosis=diagnosis, has_imaging=False)

    for confirmed, total in [(0, 1), (0, 2), (1, 3), (2, 5)]:
        facts = [(f"事实{i}。", "confirmed" if i < confirmed else "pending", "assessment")
                 for i in range(total)]
        add("fact_support", f"事实不足{confirmed}/{total}", diagnosis="脑膜瘤", facts=facts)
    for confirmed, total in [(1, 2), (2, 4)]:
        facts = [(f"边界事实{i}。", "confirmed" if i < confirmed else "pending", "assessment")
                 for i in range(total)]
        add("fact_support", f"事实边界{confirmed}/{total}", diagnosis="脑膜瘤", facts=facts)

    for _ in range(2):
        add("timeline", "缺起病时间", diagnosis="脑膜瘤", time_words=False)
    for _ in range(2):
        add("timeline", "时间完整", diagnosis="脑膜瘤", time_words=True)

    add("norm", "缺诊断标题", diagnosis="脑膜瘤", has_diagnosis_heading=False)
    add("norm", "缺现病史", diagnosis="脑膜瘤", has_present_illness=False)
    add("norm", "缺主诉和诊断标题", diagnosis="脑膜瘤", has_chief=False, has_diagnosis_heading=False)
    add("norm", "规范完整", diagnosis="脑膜瘤")
    return specs


SPECS = _build_specs()


def _seed(db, doctor: User, spec: dict) -> None:
    external_id = f"{SUITE_PREFIX}patient-{spec['key']}"
    patient = db.scalar(select(Patient).where(Patient.external_id == external_id))
    if patient is None:
        patient = Patient(external_id=external_id, hospital_no=f"SUITE-{spec['index']:03d}",
                          name=spec["name"], sex="男" if spec["index"] % 2 else "女",
                          birth_date=f"19{50 + spec['index'] % 40}-0{1 + spec['index'] % 9}-1{spec['index'] % 9}")
        db.add(patient)
        db.flush()
    current = _encounter(db, patient, external_id=f"{SUITE_PREFIX}{spec['key']}-current",
                         department=doctor.department or "神经外科", ward="测试50病区",
                         bed=spec["bed"], admitted_at=spec["current_admitted"], discharged_at=None,
                         doctor=doctor)
    current_at = datetime.fromisoformat(spec["current_admitted"]).timestamp()
    _seed_current_document(db, doctor, current, spec, current_at + 3600)
    if spec["history"]:
        history = _encounter(db, patient, external_id=f"{SUITE_PREFIX}{spec['key']}-history",
                             department=doctor.department or "神经外科", ward="测试50病区",
                             bed=spec["bed"], admitted_at=spec["history_admitted"],
                             discharged_at=spec["history_discharged"], doctor=doctor)
        history_at = datetime.fromisoformat(spec["history_admitted"]).timestamp()
        _seed_history_document(db, doctor, history, spec, history_at)
    for i, (statement, status, section) in enumerate(_facts(spec)):
        exists = db.scalar(select(ClinicalFact.id).where(
            ClinicalFact.encounter_id == current.id, ClinicalFact.statement == statement))
        if exists is None:
            db.add(ClinicalFact(
                encounter_id=current.id, statement=statement, section=section,
                concept=statement[:80], subject="patient", temporal="current",
                polarity="positive", certainty="certain", event_state="observed",
                source={"kind": "manual", "suite": spec["key"]}, status=status,
                is_demo=True, author_id=doctor.id,
                reviewer_id=doctor.id if status == "confirmed" else None,
                created_at=current_at + 7200 + i,
            ))


def _seed_current_document(db, doctor, encounter, spec, created_at):
    from app.modules.documents.models import ClinicalDocument, DocumentRevision
    from app.modules.documents.service import TEMPLATES, plain_document

    texts = current_sections(spec)
    sections = [{"id": key, "title": title, "editor_json": plain_document(texts.get(key, "")),
                 "text": texts.get(key, ""), "bindings": []}
                for key, title in TEMPLATES["rounds"]]
    doc = db.scalar(select(ClinicalDocument).where(
        ClinicalDocument.owner_id == doctor.id,
        ClinicalDocument.client_key == f"{SUITE_PREFIX}{spec['key']}-current-doc"))
    if doc is not None:
        return
    doc = ClinicalDocument(encounter_id=encounter.id, owner_id=doctor.id,
                           client_key=f"{SUITE_PREFIX}{spec['key']}-current-doc",
                           document_type="rounds", revision=1, sections=sections,
                           created_at=created_at, updated_at=created_at, pending_note="")
    db.add(doc)
    db.flush()
    db.add(DocumentRevision(document_id=doc.id, number=1, sections=sections,
                            author_id=doctor.id, created_at=created_at, pending_note=""))
    db.flush()


def _seed_history_document(db, doctor, encounter, spec, created_at):
    from app.modules.documents.models import ClinicalDocument, DocumentConfirmation, DocumentRevision
    from app.modules.documents.service import TEMPLATES, plain_document

    texts = history_sections(spec)
    sections = [{"id": key, "title": title, "editor_json": plain_document(texts.get(key, "")),
                 "text": texts.get(key, ""), "bindings": []}
                for key, title in TEMPLATES["admission"]]
    doc = db.scalar(select(ClinicalDocument).where(
        ClinicalDocument.owner_id == doctor.id,
        ClinicalDocument.client_key == f"{SUITE_PREFIX}{spec['key']}-history-doc"))
    if doc is not None:
        return
    doc = ClinicalDocument(encounter_id=encounter.id, owner_id=doctor.id,
                           client_key=f"{SUITE_PREFIX}{spec['key']}-history-doc",
                           document_type="admission", revision=1, sections=sections,
                           created_at=created_at, updated_at=created_at, pending_note="")
    db.add(doc)
    db.flush()
    revision = DocumentRevision(document_id=doc.id, number=1, sections=sections,
                                author_id=doctor.id, created_at=created_at, pending_note="")
    db.add(revision)
    db.flush()
    patient = db.get(Patient, encounter.patient_id)
    db.add(DocumentConfirmation(document_id=doc.id, revision=1, revision_id=revision.id,
                                actor_id=doctor.id, created_at=created_at,
                                patient_context={"encounter_id": encounter.id, "patient_id": patient.id,
                                                 "name": patient.name, "hospital_no": patient.hospital_no,
                                                 "department": encounter.department, "bed": encounter.bed,
                                                 "occurred_at": created_at, "actor_name": doctor.name},
                                export_text="历史病历（只读）\n" +
                                "\n".join(f"{s['title']}\n{s['text']}" for s in sections if s["text"])))


def seed_review_suite(*, reset: bool = False) -> None:
    if get_settings().app_env == "production":
        raise SystemExit("生产环境禁止导入审查测试数据")
    with session_factory().begin() as db:
        doctor = db.scalar(select(User).where(User.username == "doctor"))
        if doctor is None:
            raise SystemExit("缺少 doctor 账号，请先运行 seed-demo")
        if reset:
            _reset(db, SUITE_PREFIX)
            db.flush()
        for spec in SPECS:
            _seed(db, doctor, spec)
        db.flush()
    from collections import Counter
    counts = Counter(item["category"] for item in SPECS)
    print(f"50 份审查测试病例已导入，使用账号 doctor / demo-change-me。")
    for category, count in counts.items():
        print(f"  {CATEGORY_LABELS[category]}: {count}")
    print("运行：python scripts/run_review_suite.py")
