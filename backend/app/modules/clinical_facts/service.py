# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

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
    source = {"kind": "manual", "actor_id": user.id}
    if body.round_id:
        from app.modules.rounds.service import require_round
        round_item = require_round(db, user, body.round_id, write=True)
        if round_item.encounter_id != encounter_id or round_item.status != "open":
            fail(422, "人工事实必须绑定本次住院的开放查房")
        source.update(round_id=round_item.id, input_revision=round_item.input_revision,
                      occurred_at=round_item.occurred_at or round_item.created_at)
    item = ClinicalFact(encounter_id=encounter_id, **body.model_dump(exclude={"round_id"}), author_id=user.id,
                        source=source, status="pending")
    db.add(item)
    db.flush()
    item.source = {**item.source, "id": item.id, "text": item.statement}
    audit(db, user.id, "fact_create", "fact", item.id)
    return fact_view(item)


def update_pending(db, user, fact_id, body):
    item = db.scalar(select(ClinicalFact).where(ClinicalFact.id == fact_id).with_for_update())
    if not item:
        fail(404, "事实不存在")
    require_encounter(db, user, item.encounter_id)
    if item.status != "pending":
        fail(409, "已裁定事实不可覆盖，请新增更正事实")
    if not body.statement.strip() or body.event_state == "ordered":
        fail(422, "文本不能为空；已下医嘱必须由医嘱系统提供")
    if body.round_id != item.source.get("round_id"):
        fail(422, "不能改变事实的查房来源")
    changes = body.model_dump(exclude={"round_id"})
    changes["source"] = {**item.source, "edited_by": user.id}
    changed = db.execute(update(ClinicalFact).where(ClinicalFact.id == item.id, ClinicalFact.status == "pending")
                         .values(**changes))
    if changed.rowcount != 1:
        fail(409, "事实已被裁定，请刷新")
    db.refresh(item)
    audit(db, user.id, "fact_edit", "fact", item.id)
    return fact_view(item)


def classify_statement(statement):
    # Proposals only: verbatim text remains authoritative until physician review.
    planned = bool(re.search(r"拟|计划|明日|待完善|建议.*(?:复查|检查|治疗)", statement))
    section, concept = "subjective", "其他"
    if planned:
        section, concept = "plan", "计划"
    else:
        for pattern, target, name in (
            (r"神志|意识|瞳孔|肌力|巴宾斯基|GCS|血压|体温|呼吸音", "objective", "查体"),
            (r"既往|过敏史", "history", "病史"),
            (r"诊断|疑似|待排|考虑", "assessment", "评估"),
            (r"头痛|头晕|疼痛|呕吐|恶心|咳嗽", "subjective", "症状"),
        ):
            if re.search(pattern, statement, re.I):
                section, concept = target, name
                break
    return {"section": section, "concept": concept,
            "subject": "family" if re.search(r"其父|其母|家族|父亲|母亲", statement) else "patient",
            "temporal": "future" if planned else ("history" if re.search(r"既往|曾|以前|昨日.*(?:记录|检查)", statement) else "current"),
            "polarity": "negative" if re.search(r"否认|未见|未诉|无|阴性", statement) else "unknown",
            "certainty": "suspected" if re.search(r"疑似|待排|考虑", statement) else "certain",
            "event_state": "planned" if planned else ("cancelled" if re.search(r"取消", statement) else "observed")}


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


def generation_sources(db, user, round_id, *, lock=False):
    """Only current input and the latest, confirmed transcription per recording."""
    from app.modules.recordings.models import Recording
    from app.modules.review.models import Confirmation, ReviewHead, Revision
    from app.modules.rounds.service import require_round
    from app.modules.transcription.models import Transcript

    item = require_round(db, user, round_id, write=True, lock=lock)
    if item.status != "open":
        fail(409, "本次查房已结束，请新建病历")
    sources = []
    if item.input_text.strip():
        sources.append({"id": f"round:{item.id}:{item.input_revision}", "kind": "round_input",
                        "text": item.input_text, "round_id": item.id, "input_revision": item.input_revision,
                        "occurred_at": item.occurred_at or item.created_at, "is_demo": False})
    recordings = db.scalars(select(Recording).where(Recording.round_id == item.id)
                           .order_by(Recording.created_at, Recording.id)).all()
    for recording in recordings:
        transcript = db.scalar(select(Transcript).where(Transcript.recording_id == recording.id)
                               .order_by(Transcript.version.desc()).limit(1))
        if transcript is None:
            continue
        statement = select(ReviewHead).where(ReviewHead.transcript_id == transcript.id)
        if lock:
            statement = statement.with_for_update()
        head = db.scalar(statement)
        if not head or not head.current_revision_id:
            continue
        revision = db.get(Revision, head.current_revision_id)
        if not revision or not db.scalar(select(Confirmation.id).where(Confirmation.revision_id == revision.id)):
            continue
        sources.append({"id": f"transcript:{revision.id}", "kind": "transcript_revision",
                        "text": revision.text, "round_id": item.id, "revision_id": revision.id,
                        "transcript_id": transcript.id, "recording_id": recording.id,
                        "input_revision": item.input_revision, "is_demo": transcript.is_demo})
    if not sources:
        fail(422, "请填写本次记录，或先保存并确认录音转写")
    if len(sources) > 30 or sum(len(source["text"]) for source in sources) > 40000:
        fail(422, "本次资料过多，请分次查房整理")
    if get_settings().app_env == "production" and any(source["is_demo"] for source in sources):
        fail(422, "生产环境不能使用演示转写生成病历")
    return item, sources


def persist_extracted(db, user, encounter_id, result):
    """Machine extraction remains pending until a doctor decides it explicitly."""
    require_encounter(db, user, encounter_id)
    items = []
    for unit in result["facts"]:
        source = unit["source"]
        fact = ClinicalFact(encounter_id=encounter_id, statement=unit["statement"],
            **{key: unit[key] for key in ("section", "concept", "subject", "temporal", "polarity", "certainty", "event_state")},
            source={**{key: value for key, value in source.items() if key not in {"id", "text", "is_demo"}},
                    "text": unit["statement"], "start": unit["start"], "end": unit["end"],
                    "extractor": result["extractor"]},
            author_id=user.id, status="pending", is_demo=source["is_demo"])
        db.add(fact)
        items.append(fact)
    db.flush()
    return [fact_view(item) for item in items]
