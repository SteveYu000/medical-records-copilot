import re

from app.core.errors import fail
from app.modules.clinical_facts.service import current_snapshot
from app.modules.documents.service import require_document
from app.modules.terminology.service import version as term_version


def build_context(db, user, document_id, body):
    document = require_document(db, user, document_id)
    if document.revision != body.document_revision:
        fail(409, "病历版本已改变，请刷新后重试")
    if body.section_id not in {s["id"] for s in document.sections}:
        fail(422, "章节不属于当前文书")
    latest = current_snapshot(db, document.encounter_id)
    latest_id = latest.id if latest else None
    if body.snapshot_id != document.snapshot_id or body.snapshot_id != latest_id:
        fail(409, "事实快照已改变，请绑定最新快照并保存病历")
    if body.term_version != term_version(db):
        fail(409, "词表版本已改变，请刷新词表")
    context = body.model_dump(mode="json")
    context.update(encounter_id=document.encounter_id, document_type=document.document_type)
    return context, latest.facts if latest else []


def continuation_options(context, facts):
    """Evidence-preserving short clauses. A model can select, but cannot invent a finding."""
    prefix, suffix, section = context["prefix"], context["suffix"], context["section_id"]
    if suffix.strip():
        return []  # First version only continues at the end of a paragraph/section.
    clause = re.split(r"[。！？；\n]", prefix)[-1].strip()
    if re.search(r"暂未检查|未查|家属|其父|其母|昨日", clause):
        return []
    options = []
    neutral = {
        "subjective": {"患者诉", "患者今日诉", "今日诉", "主诉："},
        "objective": {"查体：", "查体示", "查体", "患者"},
        "assessment": {"评估：", "诊断："},
        "plan": {"计划："}, "history": {"既往史："}, "course": {"病程："},
    }
    for fact in facts:
        if fact["section"] != section or fact["subject"] != "patient" or fact["certainty"] != "certain":
            continue
        if fact["event_state"] in {"cancelled", "ordered"}:
            continue
        if section == "history":
            if fact["temporal"] != "history":
                continue
        elif section == "plan":
            if fact["event_state"] != "planned" or fact["temporal"] != "future":
                continue
        elif fact["temporal"] != "current" or fact["event_state"] == "planned":
            continue
        statement = fact["statement"].strip()
        if not statement or statement in prefix or len(statement) > 300:
            continue
        canonical = statement if statement[-1:] in "。！？；" else statement + "。"
        if not clause:
            text = canonical
        elif canonical.startswith(clause):
            text = canonical[len(clause):]
        elif clause in neutral.get(section, set()):
            text = canonical
        else:
            continue
        if text:
            options.append({"text": text, "fact_ids": [fact["id"]], "requires_review": True,
                            "source_snapshot_id": context["snapshot_id"]})
    # Conflicting confirmed findings for the same concept need a doctor decision first.
    concepts = {}
    for fact in facts:
        if fact["section"] == section and fact["subject"] == "patient" and fact["temporal"] == "current":
            concepts.setdefault(fact["concept"], set()).add((fact["polarity"], fact["statement"]))
    conflicting = {f["id"] for f in facts if len(concepts.get(f["concept"], set())) > 1}
    return [o for o in options if not set(o["fact_ids"]) & conflicting][:20]

