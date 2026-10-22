# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""One-click, source-bound draft generation with optimistic concurrency."""

import hashlib
import json

from fastapi import HTTPException
from sqlalchemy import select

from app.core.errors import fail
from app.modules.audit.service import audit
from app.modules.clinical_facts import extraction
from app.modules.clinical_facts.service import generation_sources, persist_extracted
from app.modules.documents import normalization
from app.modules.documents.models import DocumentGeneration
from app.modules.documents.schemas import DocumentSave, DocumentSection
from app.modules.documents.service import (
    TEMPLATES,
    document_view,
    plain_document,
    require_document,
    save_document,
)


def signature(sources):
    return hashlib.sha256(json.dumps(sources, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def latest_generation(db, item):
    return db.scalar(select(DocumentGeneration).where(DocumentGeneration.document_id == item.id,
        DocumentGeneration.document_revision <= item.revision)
        .order_by(DocumentGeneration.document_revision.desc()).limit(1))


def generation_view(item):
    return {"id": item.id, "input_revision": item.input_revision, "document_revision": item.document_revision,
            "fact_ids": item.fact_ids, "fact_count": len(item.fact_ids), "extractor": item.extractor,
            "model_id": item.model_id, "warnings": item.warnings, "created_at": item.created_at,
            "normalization": item.normalization or {}}


def _repeated(db, user, item, body):
    previous = db.scalar(select(DocumentGeneration).where(
        DocumentGeneration.actor_id == user.id, DocumentGeneration.request_key == body.request_key))
    if previous is None:
        return None
    if previous.document_id != item.id or previous.input_revision != body.expected_input_revision:
        fail(409, "生成请求标识已用于其他资料")
    if item.revision != previous.document_revision:
        fail(409, "此请求已完成，病历已有后续修订，请刷新查看")
    return {"document": document_view(db, item), "generation": generation_view(previous), "reused": True}


def prepare(db, user, document_id, body):
    from app.modules.patients.models import Patient
    from app.modules.patients.service import require_encounter

    item = require_document(db, user, document_id)
    if item.owner_id != user.id or not item.round_id:
        fail(403, "只能整理本人本次查房的病历")
    round_item, sources = generation_sources(db, user, item.round_id)
    repeated = _repeated(db, user, item, body)
    if repeated:
        return repeated
    if item.revision != body.expected_revision or round_item.input_revision != body.expected_input_revision:
        fail(409, "病历或本次输入已改变，请保存后重新整理")
    encounter = require_encounter(db, user, item.encounter_id)
    patient = db.get(Patient, encounter.patient_id)
    return {"sources": sources, "source_signature": signature(sources),
            "excluded": [patient.name, patient.hospital_no, patient.id, encounter.id, user.name]}


def run(db, user, document_id, body):
    prepared = prepare(db, user, document_id, body)
    if "document" in prepared:
        return prepared
    # Release read transactions before waiting for a remote model. Revalidate on write.
    db.commit()
    result = extraction.extract(prepared["sources"])
    wording = normalization.normalize(result["facts"], excluded=prepared["excluded"])
    if not any(text.strip() for text in wording["texts"].values()):
        fail(422, "去除语气词后没有有效记录，请补充本次病情再整理")
    db.expire_all()
    item = require_document(db, user, document_id, lock=True)
    round_item, sources = generation_sources(db, user, item.round_id, lock=True)
    repeated = _repeated(db, user, item, body)
    if repeated:
        return repeated
    if (item.revision != body.expected_revision or round_item.input_revision != body.expected_input_revision
            or signature(sources) != prepared["source_signature"]):
        fail(409, "整理期间资料已改变，未覆盖病历，请保存后重试")
    facts = persist_extracted(db, user, item.encounter_id, result)
    template = TEMPLATES[item.document_type]
    supported = {key for key, _ in template}
    sections = {key: [] for key, _ in template}
    for fact, unit in zip(facts, result["facts"], strict=True):
        target = fact["section"]
        if target not in supported:
            target = "course" if "course" in supported else "subjective"
        text = wording["texts"][unit["id"]]
        if text and text not in sections[target]:
            sections[target].append(text)
    saved = save_document(db, user, item.id, DocumentSave(expected_revision=body.expected_revision,
        snapshot_id=None, pending_note=item.pending_note,
        sections=[DocumentSection(id=key, editor_json=plain_document("\n".join(sections[key]))) for key, _ in template]))
    generation = DocumentGeneration(document_id=item.id, round_id=item.round_id, actor_id=user.id,
        request_key=body.request_key, input_revision=round_item.input_revision,
        document_revision=saved["revision"], source_signature=prepared["source_signature"],
        sources=sources, fact_ids=[fact["id"] for fact in facts], extractor=result["extractor"],
        model_id=result["model_id"], warnings=list(dict.fromkeys(result["warnings"] + wording["warnings"])),
        normalization=wording["report"])
    db.add(generation)
    db.flush()
    audit(db, user.id, "document_auto_generate", "document_generation", generation.id,
          document_id=item.id, revision=saved["revision"], input_revision=round_item.input_revision,
          fact_count=len(facts), extractor=result["extractor"],
          normalized_count=len(wording["report"]["changes"]),
          terminology_pending=len(wording["report"]["suggestions"]))
    saved["generation"] = generation_view(generation)
    return {"document": saved, "generation": generation_view(generation), "reused": False}


def validate_sources(db, user, item):
    previous = latest_generation(db, item)
    if not previous:
        return
    try:
        round_item, sources = generation_sources(db, user, previous.round_id, lock=True)
    except HTTPException as error:
        if error.status_code in {409, 422}:
            fail(409, "生成时的资料来源已经改变，请重新整理病历后完成编辑")
        raise
    if round_item.input_revision != previous.input_revision or signature(sources) != previous.source_signature:
        fail(409, "本次输入或转写来源已改变，请重新整理病历后完成编辑")
