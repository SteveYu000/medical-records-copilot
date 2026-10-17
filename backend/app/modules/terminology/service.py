import re

from sqlalchemy import select, update

from app.core.config import get_settings
from app.core.db import insert_if_missing
from app.core.errors import fail
from app.modules.audit.service import audit
from app.modules.terminology.models import TermEntry, TermVersion


def version(db):
    return db.scalar(select(TermVersion.version).where(TermVersion.id == 1)) or 0


def bump_version(db):
    insert_if_missing(db, TermVersion, {"id": 1, "version": 0}, ["id"])
    db.execute(update(TermVersion).where(TermVersion.id == 1).values(version=TermVersion.version + 1))


def term_view(item):
    return {key: getattr(item, key) for key in ("id", "department", "document_types", "sections", "concept",
        "trigger", "text", "mutual_group", "status", "source", "is_demo", "reviewer_id")}


def create_term(db, user, body):
    if not body.text.strip() or not body.trigger.strip():
        fail(422, "词条和触发词不能为空白")
    item = TermEntry(**body.model_dump(), author_id=user.id)
    db.add(item)
    db.flush()
    audit(db, user.id, "term_create", "term", item.id)
    return term_view(item)


def decide_term(db, user, term_id, body):
    item = db.scalar(select(TermEntry).where(TermEntry.id == term_id).with_for_update())
    if not item:
        fail(404, "词条不存在")
    if item.status == body.status:
        return term_view(item)
    if item.status != "pending" and not (item.status == "approved" and body.status == "disabled"):
        fail(409, "词条内容不可覆盖，请新建版本并审核")
    changed = db.execute(update(TermEntry).where(TermEntry.id == item.id, TermEntry.status == item.status)
                         .values(status=body.status, reviewer_id=user.id))
    if changed.rowcount != 1:
        fail(409, "词条状态已改变，请刷新")
    db.refresh(item)
    bump_version(db)
    audit(db, user.id, "term_review", "term", item.id, status=body.status)
    return term_view(item)


def candidates(db, user, document_type, section, prefix, limit=8):
    # Suggestions are choices, never an assertion about this patient's state.
    clause = re.split(r"[。！？；\n]", prefix)[-1].strip()
    if not clause or re.search(r"暂未检查|未查|家属|其父|其母|昨日|既往", clause):
        return []
    rows = db.scalars(select(TermEntry).where(TermEntry.status == "approved",
        TermEntry.department.in_(["*", user.department])).order_by(TermEntry.id))
    found = []
    for item in rows:
        if document_type not in item.document_types or section not in item.sections:
            continue
        if item.is_demo and get_settings().app_env == "production":
            continue
        longest = 0
        for size in range(1, min(len(clause), len(item.text), 100) + 1):
            fragment = clause[-size:]
            if item.text.casefold().startswith(fragment.casefold()) and fragment.casefold() != item.text.casefold():
                longest = size
        if not longest and clause.casefold().endswith(item.trigger.casefold()) and item.trigger.casefold() != item.text.casefold():
            longest = len(item.trigger)
        if not longest:
            continue
        # Do not turn an already negated statement into a positive finding.
        preceding = clause[:-longest]
        if re.search(r"(?:否认|未见|没有|无|未)$", preceding):
            continue
        matched = clause[-longest:]
        found.append({"id": item.id, "text": item.text, "replace_chars": len(matched.encode("utf-16-le")) // 2,
            "concept": item.concept, "mutual_group": item.mutual_group, "fact_ids": [],
            "source": item.source, "requires_review": True, "match_length": longest})
    found.sort(key=lambda item: (-item["match_length"], item["text"]))
    # Several reviewed triggers can point to one expression. Keep its strongest match
    # and the matching entry ID so acceptance still refers to an audited candidate.
    unique = {}
    for item in found:
        unique.setdefault((item["text"], item["concept"], item["mutual_group"]), item)
    return [{k: v for k, v in item.items() if k != "match_length"} for item in list(unique.values())[:limit]]


def seed_terms(db):
    samples = [
        ("神志", "神志清楚", "objective", "意识状态"), ("神志", "神志不清", "objective", "意识状态"),
        ("神智", "神志清楚", "objective", "意识状态"), ("神智", "神志不清", "objective", "意识状态"),
        ("头", "头痛", "subjective", "症状"), ("头", "头晕", "subjective", "症状"),
        ("肌", "肌力", "objective", None), ("瞳", "瞳孔", "objective", None),
        ("呼吸", "呼吸音", "objective", None), ("拟", "拟完善检查", "plan", None),
        ("过敏", "过敏史", "history", None),
    ]
    changed = False
    for trigger, text, section, group in samples:
        if db.scalar(select(TermEntry.id).where(TermEntry.text == text, TermEntry.trigger == trigger,
                                              TermEntry.is_demo.is_(True))):
            continue
        db.add(TermEntry(department="*", document_types=["rounds", "admission", "transfer", "discharge"],
            sections=[section], concept="神志" if trigger == "神智" else trigger, trigger=trigger, text=text, mutual_group=group,
            status="approved", source="内置测试词表；上线前需院内审核", is_demo=True))
        changed = True
    if changed:
        bump_version(db)

