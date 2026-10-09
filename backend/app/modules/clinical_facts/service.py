import re

from sqlalchemy import select, update

from app.core.config import get_settings
from app.core.db import insert_if_missing
from app.core.errors import fail
from app.modules.audit.service import audit
from app.modules.clinical_facts.models import ClinicalFact, FactHead, FactSnapshot
from app.modules.patients.service import require_encounter


def fact_view(item):
    return {name: getattr(item, name) for name in (
        "id", "encounter_id", "statement", "section", "concept", "subject", "temporal", "polarity",
        "certainty", "event_state", "source", "status", "is_demo", "author_id", "reviewer_id", "created_at")}


def current_snapshot(db, encounter_id):
    head = db.get(FactHead, encounter_id)
    return db.get(FactSnapshot, head.snapshot_id) if head and head.snapshot_id else None


def snapshot_view(item):
    if not item:
        return None
    return {"id": item.id, "encounter_id": item.encounter_id, "version": item.version,
            "facts": item.facts, "author_id": item.author_id, "created_at": item.created_at}


def list_facts(db, user, encounter_id):
    require_encounter(db, user, encounter_id)
    items = db.scalars(select(ClinicalFact).where(ClinicalFact.encounter_id == encounter_id)
                       .order_by(ClinicalFact.created_at.desc()).limit(500))
    head = db.get(FactHead, encounter_id)
    return {"items": [fact_view(item) for item in items], "version": head.version if head else 0,
            "snapshot": snapshot_view(current_snapshot(db, encounter_id))}


def create_manual(db, user, encounter_id, body):
    require_encounter(db, user, encounter_id)
    if not body.statement.strip():
        fail(422, "事实文本不能为空")
    # A manual assertion is physician input, not an inferred patient state.
    if body.event_state == "ordered":
        fail(422, "已下医嘱状态只能来自医嘱系统回执，手工补充请选择计划或其他状态")
    item = ClinicalFact(encounter_id=encounter_id, **body.model_dump(), author_id=user.id,
                        source={"kind": "manual", "actor_id": user.id}, status="pending")
    db.add(item)
    db.flush()
    item.source = {**item.source, "id": item.id, "text": item.statement}
    audit(db, user.id, "fact_create", "fact", item.id)
    return fact_view(item)


def decide_fact(db, user, fact_id, status):
    item = db.scalar(select(ClinicalFact).where(ClinicalFact.id == fact_id).with_for_update())
    if not item:
        fail(404, "事实不存在")
    require_encounter(db, user, item.encounter_id)
    if item.status == status:
        return fact_view(item)
    if item.status != "pending":
        fail(409, "已裁定事实不可覆盖；修改时请新增事实并发布新快照")
    changed = db.execute(update(ClinicalFact).where(ClinicalFact.id == item.id, ClinicalFact.status == "pending")
                         .values(status=status, reviewer_id=user.id))
    if changed.rowcount != 1:
        fail(409, "事实已被其他操作裁定，请刷新")
    db.refresh(item)
    audit(db, user.id, "fact_decide", "fact", item.id, status=status)
    return fact_view(item)


def publish_snapshot(db, user, body):
    require_encounter(db, user, body.encounter_id)
    if len(set(body.fact_ids)) != len(body.fact_ids):
        fail(422, "事实列表含重复项")
    insert_if_missing(db, FactHead, {"encounter_id": body.encounter_id, "version": 0}, ["encounter_id"])
    head = db.scalar(select(FactHead).where(FactHead.encounter_id == body.encounter_id).with_for_update())
    if head.version != body.expected_version:
        fail(409, "事实快照已改变，请刷新后发布", current_version=head.version)
    items = list(db.scalars(select(ClinicalFact).where(ClinicalFact.id.in_(body.fact_ids)))) if body.fact_ids else []
    if len(items) != len(body.fact_ids) or any(item.encounter_id != body.encounter_id or item.status != "confirmed" for item in items):
        fail(422, "只能引用本次住院的已确认事实")
    if get_settings().app_env == "production" and any(item.is_demo for item in items):
        fail(422, "生产环境不能发布演示事实")
    by_id = {item.id: item for item in items}
    snapshot = FactSnapshot(encounter_id=body.encounter_id, version=head.version + 1,
                            facts=[fact_view(by_id[key]) for key in body.fact_ids], author_id=user.id)
    db.add(snapshot)
    db.flush()
    result = db.execute(update(FactHead).where(FactHead.encounter_id == body.encounter_id,
                                              FactHead.version == body.expected_version)
                        .values(version=snapshot.version, snapshot_id=snapshot.id))
    if result.rowcount != 1:
        fail(409, "事实快照发布冲突，请刷新")
    audit(db, user.id, "fact_snapshot_publish", "fact_snapshot", snapshot.id,
          version=snapshot.version, fact_count=len(items))
    return snapshot_view(snapshot)


def extract_from_revision(db, user, round_id, revision_id):
    from app.modules.recordings.service import require_recording
    from app.modules.review.models import Confirmation, Revision
    from app.modules.rounds.service import require_round
    from app.modules.transcription.service import require_transcript

    round_item = require_round(db, user, round_id)
    revision = db.get(Revision, revision_id)
    if not revision:
        fail(404, "转写修订不存在")
    transcript = require_transcript(db, user, revision.transcript_id)
    recording = require_recording(db, user, transcript.recording_id)
    if recording.round_id != round_item.id:
        fail(422, "转写修订不属于本次查房")
    if not db.scalar(select(Confirmation.id).where(Confirmation.revision_id == revision.id)):
        fail(409, "请先确认转写修订，再抽取待核对事实")
    previous = list(db.scalars(select(ClinicalFact).where(ClinicalFact.encounter_id == round_item.encounter_id)))
    found = [item for item in previous if item.source.get("revision_id") == revision.id]
    if found:
        return {"items": [fact_view(item) for item in found], "extractor": "verbatim-rules-v1"}
    items = []
    # Keep verbatim clauses and evidence; classification is only a proposal for doctor review.
    for match in re.finditer(r"[^。！？；\n]+[。！？；]?", revision.text):
        statement = match.group().strip()
        if not statement or len(statement) > 500:
            continue
        section, concept = "subjective", "其他"
        for pattern, target, name in (
            (r"神志|意识|瞳孔|肌力|巴宾斯基|GCS|血压|体温", "objective", "查体"),
            (r"既往|过敏史", "history", "病史"), (r"考虑|计划|拟|建议|复查|完善", "plan", "计划"),
            (r"诊断|疑似|待排", "assessment", "诊断"), (r"头痛|头晕|疼痛|呕吐|恶心|咳嗽", "subjective", "症状"),
        ):
            if re.search(pattern, statement, re.I):
                section, concept = target, name
                break
        temporal = "history" if re.search(r"昨日|既往|曾|以前", statement) else (
            "future" if re.search(r"拟|计划|考虑做|建议", statement) else "current")
        item = ClinicalFact(encounter_id=round_item.encounter_id, statement=statement, section=section,
            concept=concept, subject="family" if re.search(r"其父|其母|家族|父亲|母亲", statement) else "patient",
            temporal=temporal, polarity="negative" if re.search(r"否认|未见|无|阴性", statement) else "unknown",
            certainty="suspected" if re.search(r"疑似|待排|考虑", statement) else "certain",
            event_state="planned" if temporal == "future" else "observed", status="pending",
            source={"kind": "transcript_revision", "revision_id": revision.id, "transcript_id": transcript.id,
                    "recording_id": recording.id, "start": match.start(), "end": match.end(),
                    "text": statement, "audio_segments": transcript.segments},
            is_demo=transcript.is_demo, author_id=user.id)
        db.add(item)
        items.append(item)
        if len(items) >= 200:
            break
    db.flush()
    audit(db, user.id, "fact_extract", "round", round_id, revision_id=revision.id, fact_count=len(items))
    return {"items": [fact_view(item) for item in items], "extractor": "verbatim-rules-v1"}
