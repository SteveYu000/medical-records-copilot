# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import re

from sqlalchemy import select

from app.core.errors import fail
from app.modules.clinical_facts.service import current_snapshot
from app.modules.documents.service import require_document
from app.modules.patients.service import require_encounter


def evidence_context(db, document, snapshot):
    """Sources from this encounter/round, never a closed list of allowed text."""
    evidence = []
    round_item = None
    if document.round_id:
        from app.modules.rounds.models import Round
        round_item = db.get(Round, document.round_id)
    for fact in (snapshot.facts if snapshot else [])[:40]:
        source = fact.get("source", {})
        if round_item and (source.get("round_id") != round_item.id or
                (source.get("kind") == "round_input" and source.get("input_revision") != round_item.input_revision)):
            continue
        statement = (fact.get("statement") or "").strip()
        if not statement or statement.startswith(("#", "**")) or re.fullmatch(r"[-*]\s*", statement):
            continue
        evidence.append({
            "id": fact["id"], "kind": "confirmed_fact", "text": statement[:500],
            **{key: fact[key] for key in ("section", "subject", "temporal", "certainty", "polarity", "event_state")},
            "snapshot_id": snapshot.id,
        })
    round_version, transcript_ids = None, []
    if document.round_id:
        from app.modules.recordings.models import Recording
        from app.modules.review.models import Confirmation, ReviewHead, Revision
        from app.modules.rounds.models import Round
        from app.modules.transcription.models import Transcript

        round_item = db.get(Round, document.round_id)
        if round_item and round_item.encounter_id == document.encounter_id:
            round_version = round_item.input_revision
            if round_item.input_text.strip():
                evidence.append({"id": f"round:{round_item.id}:{round_version}", "kind": "round_input",
                    "text": round_item.input_text[:3000], "reviewed": False,
                    "occurred_at": round_item.occurred_at or round_item.created_at})
            rows = db.execute(select(Revision, Recording.id)
                .join(Transcript, Transcript.id == Revision.transcript_id)
                .join(Recording, Recording.id == Transcript.recording_id)
                .join(ReviewHead, ReviewHead.current_revision_id == Revision.id)
                .join(Confirmation, Confirmation.revision_id == Revision.id)
                .where(Recording.round_id == round_item.id, Recording.encounter_id == document.encounter_id)
                .order_by(Transcript.version.desc(), Revision.created_at.desc()).limit(8))
            seen = set()
            for revision, recording_id in rows:
                if recording_id in seen:
                    continue
                seen.add(recording_id)
                transcript_ids.append(revision.id)
                evidence.append({"id": f"transcript:{revision.id}", "kind": "confirmed_transcript",
                                 "text": revision.text[:3000]})
                if len(seen) == 2:
                    break
    return evidence, round_version, transcript_ids


def build_context(db, user, document_id, body):
    document = require_document(db, user, document_id)
    if document.revision != body.document_revision:
        fail(409, "病历版本已改变，请刷新后重试")
    sections = {section["id"]: section for section in document.sections}
    if body.section_id not in sections:
        fail(422, "章节不属于当前文书")
    if body.snapshot_id != document.snapshot_id:
        fail(409, "病历事实绑定已改变，请刷新后重试")
    supplied = {section.id: section.text for section in body.document_sections}
    if len(supplied) != len(body.document_sections) or set(supplied) - sections.keys():
        fail(422, "上下文章节不属于当前文书或含重复项")
    encounter = require_encounter(db, user, document.encounter_id)
    snapshot = current_snapshot(db, document.encounter_id)
    evidence, round_version, transcript_ids = evidence_context(db, document, snapshot)
    context = body.model_dump(mode="json")
    context.update(
        encounter_id=document.encounter_id, document_type=document.document_type,
        department=encounter.department, section_title=sections[body.section_id]["title"],
        # The active section is represented only by its current prefix/suffix.
        # Do not leak its saved full text after the doctor has deleted a passage.
        other_sections=[{"id": key, "title": section["title"], "text": supplied.get(key, section["text"])[:4000]}
                        for key, section in sections.items() if key != body.section_id],
        evidence_snapshot_id=snapshot.id if snapshot else None,
        round_id=document.round_id, round_input_revision=round_version,
        transcript_revision_ids=transcript_ids, generation_version=2,
    )
    # Unsaved text in other sections is usable context, with its own explicit origin.
    # It remains doctor-authored text, not a confirmed clinical fact.
    evidence.extend({"id": f"section:{section['id']}", "kind": "editor_section", "reviewed": False,
                     "text": section["text"], "section": section["id"]}
                    for section in context["other_sections"] if section["text"].strip())
    return context, evidence

