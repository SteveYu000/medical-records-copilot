import time
from datetime import UTC, datetime

from sqlalchemy import select, update

from app.core.db import lock_row
from app.core.errors import fail
from app.modules.audit.service import audit
from app.modules.clinical_facts.models import FactSnapshot
from app.modules.clinical_facts.service import current_snapshot
from app.modules.documents.models import ClinicalDocument, DocumentConfirmation, DocumentRevision
from app.modules.patients.service import require_encounter

TEMPLATES = {
    "rounds": [("subjective", "主诉与症状"), ("objective", "查体"), ("assessment", "评估"), ("plan", "计划")],
    "admission": [("subjective", "主诉与现病史"), ("history", "既往史"), ("objective", "查体"), ("assessment", "评估"), ("plan", "计划")],
    "transfer": [("course", "病程摘要"), ("assessment", "转科评估"), ("plan", "转科计划")],
    "discharge": [("course", "住院经过"), ("assessment", "出院评估"), ("plan", "出院安排")],
}


def plain_document(text=""):
    return {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}] if text else [{"type": "paragraph"}]}


def editor_text(node, depth=0, count=None):
    if count is None:
        count = [0]
    count[0] += 1
    if depth > 12 or count[0] > 5000 or not isinstance(node, dict):
        fail(422, "编辑器内容结构无效或过大")
    kind = node.get("type")
    if kind not in {"doc", "paragraph", "text", "hardBreak"} or set(node) - {"type", "content", "text"}:
        fail(422, "测试编辑器仅支持纯文本段落，不接受 HTML 或未知节点")
    if kind == "text":
        if not isinstance(node.get("text"), str) or "content" in node:
            fail(422, "文本节点无效")
        return node["text"]
    if kind == "hardBreak":
        if set(node) != {"type"}:
            fail(422, "换行节点无效")
        return "\n"
    children = node.get("content", [])
    if not isinstance(children, list):
        fail(422, "段落结构无效")
    allowed_children = {"paragraph"} if kind == "doc" else {"text", "hardBreak"}
    if "text" in node or any(not isinstance(child, dict) or child.get("type") not in allowed_children for child in children):
        fail(422, "编辑器节点层级无效")
    parts = [editor_text(child, depth + 1, count) for child in children]
    return ("\n" if kind == "doc" else "").join(parts)


def require_document(db, user, document_id, *, lock=False):
    item = lock_row(db, ClinicalDocument, document_id) if lock else db.get(ClinicalDocument, document_id)
    if not item:
        fail(404, "病历文书不存在")
    require_encounter(db, user, item.encounter_id)
    return item


def document_view(db, item):
    history = db.scalars(select(DocumentRevision).where(DocumentRevision.document_id == item.id)
                         .order_by(DocumentRevision.number.desc()).limit(50))
    confirmation = db.scalar(select(DocumentConfirmation).where(DocumentConfirmation.document_id == item.id,
                                                                 DocumentConfirmation.revision == item.revision))
    return {"id": item.id, "encounter_id": item.encounter_id, "document_type": item.document_type,
            "revision": item.revision, "snapshot_id": item.snapshot_id, "sections": item.sections,
            "owner_id": item.owner_id, "updated_at": item.updated_at, "round_id": item.round_id,
            "pending_note": item.pending_note, "confirmation": confirmation_view(confirmation) if confirmation else None,
            "history": [{"id": r.id, "number": r.number, "created_at": r.created_at} for r in history]}


def create_document(db, user, encounter_id, body):
    require_encounter(db, user, encounter_id)
    previous = db.scalar(select(ClinicalDocument).where(ClinicalDocument.owner_id == user.id,
                                                       ClinicalDocument.client_key == body.client_key))
    if previous:
        if previous.encounter_id != encounter_id or previous.document_type != body.document_type or previous.round_id != body.round_id:
            fail(409, "幂等键已用于其他文书")
        return document_view(db, previous)
    if body.round_id:
        from app.modules.rounds.service import require_round
        round_item = require_round(db, user, body.round_id, write=True)
        if round_item.encounter_id != encounter_id or round_item.status != "open":
            fail(422, "文书必须绑定本次住院的开放查房")
    snapshot = current_snapshot(db, encounter_id)
    item = ClinicalDocument(encounter_id=encounter_id, owner_id=user.id, client_key=body.client_key,
        document_type=body.document_type, snapshot_id=snapshot.id if snapshot else None, round_id=body.round_id,
        sections=[{"id": key, "title": title, "editor_json": plain_document(), "text": "", "bindings": []}
                  for key, title in TEMPLATES[body.document_type]])
    db.add(item)
    db.flush()
    audit(db, user.id, "document_create", "document", item.id)
    return document_view(db, item)


def save_document(db, user, document_id, body):
    item = require_document(db, user, document_id)
    expected = dict(TEMPLATES[item.document_type])
    if len(body.sections) != len(expected) or {s.id for s in body.sections} != set(expected):
        fail(422, "章节必须与当前文书模板一致，不能重复或遗漏")
    snapshot = db.get(FactSnapshot, body.snapshot_id) if body.snapshot_id else None
    if body.snapshot_id and (not snapshot or snapshot.encounter_id != item.encounter_id):
        fail(422, "事实快照不属于本次住院")
    from app.modules.completion.models import CompletionFeedback, CompletionRun
    existing_bindings = {(section["id"], binding["request_id"]): binding
                         for section in item.sections for binding in section.get("bindings", [])}
    sections = []
    for section in body.sections:
        if section.editor_json.get("type") != "doc":
            fail(422, "编辑器根节点必须是 doc")
        text = editor_text(section.editor_json)
        if len(text) > 20000:
            fail(422, "章节文字过长")
        bindings = []
        for binding in section.bindings:
            run = db.get(CompletionRun, binding.request_id)
            existing = existing_bindings.get((section.id, binding.request_id))
            retained = bool(existing and existing.get("text") == binding.text and existing.get("fact_ids") == binding.fact_ids)
            if not run or run.document_id != item.id or run.mode != "continuation" or (run.actor_id != user.id and not retained):
                fail(422, "来源绑定不属于本病历的续写结果")
            if run.context.get("section_id") != section.id or not db.scalar(select(CompletionFeedback.id).where(
                CompletionFeedback.request_id == run.id, CompletionFeedback.action == "accepted")):
                fail(422, "来源绑定必须是本章节已接受的续写")
            result = run.result or {}
            if (binding.text != result.get("text") or binding.fact_ids != result.get("fact_ids")
                or binding.source_ids != result.get("source_ids", [])):
                fail(422, "来源绑定与已校验续写不符")
            bindings.append({**binding.model_dump(), "requires_review": True,
                             "source_snapshot_id": run.context.get("evidence_snapshot_id", run.context.get("snapshot_id")),
                             "text_present": binding.text in text})
        sections.append({"id": section.id, "title": expected[section.id], "editor_json": section.editor_json,
                         "text": text, "bindings": bindings})
    result = db.execute(update(ClinicalDocument).where(ClinicalDocument.id == item.id,
                                                       ClinicalDocument.revision == body.expected_revision)
        .values(revision=body.expected_revision + 1, snapshot_id=body.snapshot_id, sections=sections,
                pending_note=body.pending_note, updated_at=time.time()))
    if result.rowcount != 1:
        fail(409, "病历版本已改变，请刷新并合并修改")
    db.add(DocumentRevision(document_id=item.id, number=body.expected_revision + 1,
                           snapshot_id=body.snapshot_id, sections=sections, pending_note=body.pending_note, author_id=user.id))
    audit(db, user.id, "document_save", "document", item.id, revision=body.expected_revision + 1)
    db.flush()
    db.refresh(item)
    return document_view(db, item)


def validate_round_sources(db, item, snapshot):
    if not item.round_id or not snapshot:
        return
    from app.modules.rounds.models import Round
    round_item = db.scalar(select(Round).where(Round.id == item.round_id).with_for_update())
    for fact in snapshot.facts:
        source = fact.get("source", {})
        if source.get("round_id") != item.round_id:
            fail(422, "事实快照含有其他查房或未绑定来源，请重新核对本次事实")
        if source.get("kind") == "round_input" and source.get("input_revision") != round_item.input_revision:
            fail(409, "本次输入已经修改，请重新整理事实并生成草稿")


def generate_document(db, user, document_id, body):
    from app.modules.documents.schemas import DocumentSave, DocumentSection
    item = require_document(db, user, document_id, lock=True)
    snapshot = db.get(FactSnapshot, body.snapshot_id)
    if not snapshot or snapshot.encounter_id != item.encounter_id or not snapshot.facts:
        fail(422, "请先发布本次住院的已确认事实快照")
    latest = current_snapshot(db, item.encounter_id)
    if not latest or latest.id != snapshot.id:
        fail(409, "事实快照已更新，请重新核对")
    validate_round_sources(db, item, snapshot)
    template = TEMPLATES[item.document_type]
    supported = {key for key, _ in template}
    if any(f["section"] not in supported for f in snapshot.facts):
        fail(422, "所选事实章节不适用于当前文书，请核对章节或切换模板")
    # Preserve source wording and state. No model guesses or history-to-current conversion.
    sections = []
    for key, _ in template:
        facts = [f for f in snapshot.facts if f["section"] == key]
        text = "\n".join(f["statement"] for f in facts)
        sections.append(DocumentSection(id=key, editor_json=plain_document(text)))
    saved = save_document(db, user, item.id, DocumentSave(expected_revision=body.expected_revision,
        snapshot_id=snapshot.id, sections=sections, pending_note=item.pending_note))
    audit(db, user.id, "document_generate", "document", item.id, snapshot_id=snapshot.id, provider="fact-template")
    return saved


def confirmation_view(item):
    return {"id": item.id, "document_id": item.document_id, "revision": item.revision,
            "revision_id": item.revision_id, "actor_id": item.actor_id, "created_at": item.created_at,
            "patient_context": item.patient_context, "text": item.export_text}


def confirm_document(db, user, document_id, body):
    from app.modules.patients.models import Patient
    from app.modules.rounds.models import Round
    item = require_document(db, user, document_id)
    if not body.acknowledged:
        fail(422, "请先核对并勾选确认声明")
    # Serialize confirmation with saves on PostgreSQL; CAS also protects SQLite.
    changed = db.execute(update(ClinicalDocument).where(ClinicalDocument.id == item.id,
        ClinicalDocument.revision == body.expected_revision).values(revision=body.expected_revision))
    if changed.rowcount != 1:
        fail(409, "病历版本已经改变，请重新核对当前文本")
    existing = db.scalar(select(DocumentConfirmation).where(DocumentConfirmation.document_id == item.id,
                                                            DocumentConfirmation.revision == body.expected_revision))
    if existing:
        return confirmation_view(existing)
    revision = db.scalar(select(DocumentRevision).where(DocumentRevision.document_id == item.id,
                                                        DocumentRevision.number == body.expected_revision))
    if not revision or not any(s["text"].strip() for s in revision.sections):
        fail(422, "请先保存非空病历草稿")
    snapshot = db.get(FactSnapshot, revision.snapshot_id) if revision.snapshot_id else None
    validate_round_sources(db, item, snapshot)
    encounter = require_encounter(db, user, item.encounter_id)
    patient = db.get(Patient, encounter.patient_id)
    round_item = db.get(Round, item.round_id) if item.round_id else None
    occurred_at = (round_item.occurred_at or round_item.created_at) if round_item else item.created_at
    context = {"encounter_id": encounter.id, "patient_id": patient.id, "name": patient.name,
               "hospital_no": patient.hospital_no, "department": encounter.department, "bed": encounter.bed,
               "occurred_at": occurred_at, "actor_name": user.name}
    titles = {"rounds": "日常病程记录", "admission": "入院记录", "transfer": "转科记录", "discharge": "出院记录"}
    timestamp = datetime.fromtimestamp(occurred_at, UTC).isoformat()
    text = (f"智写病历·神外明证 · 助手确认版（未写回医院）\n{titles[item.document_type]}\n"
            f"患者：{patient.name} / 住院号：{patient.hospital_no}\n就诊标识：{encounter.id}\n"
            f"科室：{encounter.department} / 床号：{encounter.bed}\n查房时间：{timestamp}\n\n")
    text += "\n\n".join(f"{s['title']}\n{s['text'] or '［本次未记录］'}" for s in revision.sections)
    text += f"\n\n未处理事项：{revision.pending_note or '无另行说明，请核对全文。'}\n确认人：{user.name} / 修订 v{revision.number}"
    confirmed = DocumentConfirmation(document_id=item.id, revision=revision.number, revision_id=revision.id,
        actor_id=user.id, patient_context=context, export_text=text)
    db.add(confirmed)
    db.flush()
    audit(db, user.id, "document_confirm", "document_confirmation", confirmed.id, revision=revision.number)
    return confirmation_view(confirmed)
