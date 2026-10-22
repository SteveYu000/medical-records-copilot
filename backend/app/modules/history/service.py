# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Retrieve a patient's confirmed historical records for review and reference.

Only signed (confirmed) revisions are returned. Drafts, the current encounter,
and encounters admitted after the current encounter are excluded. Results are
ordered by encounter recency and bounded by a character budget so the review
prompt stays predictable.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from app.modules.documents.models import ClinicalDocument, DocumentConfirmation, DocumentRevision
from app.modules.patients.models import Encounter


DOCUMENT_LABELS = {
    "admission": "入院记录",
    "discharge": "出院记录",
    "transfer": "转科记录",
    "rounds": "日常病程记录",
}

SECTION_PRIORITY = {
    "admission": ("history", "subjective", "assessment", "objective", "plan"),
    "discharge": ("course", "assessment", "plan"),
    "transfer": ("course", "assessment", "plan"),
    "rounds": ("subjective", "objective", "assessment", "plan"),
}

DEFAULT_MAX_CHARS = 4000
DEFAULT_LIMIT = 3


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        result = datetime.fromisoformat(value)
    except ValueError:
        return None
    return result if result.tzinfo else result.replace(tzinfo=timezone.utc)


def _document_text(revision: DocumentRevision, document_type: str, budget: int) -> tuple[str, bool]:
    order = SECTION_PRIORITY.get(document_type, SECTION_PRIORITY["rounds"])
    sections = {section.get("id"): section for section in revision.sections if isinstance(section, dict)}
    parts = []
    for key in order:
        section = sections.get(key)
        text = (section or {}).get("text", "").strip()
        if text:
            label = section.get("title") or key
            parts.append(text if text.startswith((f"{label}：", f"{label}:")) else f"{label}：{text}")
    for section in revision.sections:
        if not isinstance(section, dict) or section.get("id") in order:
            continue
        text = (section.get("text") or "").strip()
        if text:
            label = section.get("title") or section.get("id")
            parts.append(text if text.startswith((f"{label}：", f"{label}:")) else f"{label}：{text}")
    text = "\n".join(parts).strip()
    if len(text) <= budget:
        return text, False
    return text[:max(0, budget - 1)].rstrip() + "…", True


def _timeline(items: list[dict], current_admitted: datetime | None) -> list[dict]:
    """Chronological view of the selected history items (oldest → newest)."""
    ordered = sorted(items, key=lambda item: (
        _parse(item.get("admitted_at")) or datetime.min.replace(tzinfo=timezone.utc),
        item.get("admitted_at") or ""))
    timeline = []
    for sequence, item in enumerate(ordered, 1):
        entry = dict(item)
        entry["sequence"] = sequence
        admitted = _parse(item.get("admitted_at"))
        entry["days_before_current"] = (
            (current_admitted - admitted).days
            if current_admitted is not None and admitted is not None else None
        )
        timeline.append(entry)
    return timeline


def _confirmed_documents(db, encounter_id: str):
    documents = db.scalars(
        select(ClinicalDocument).where(ClinicalDocument.encounter_id == encounter_id)
        .order_by(ClinicalDocument.updated_at.desc())
    ).all()
    for document in documents:
        confirmation = db.scalar(
            select(DocumentConfirmation).where(DocumentConfirmation.document_id == document.id)
            .order_by(DocumentConfirmation.revision.desc()).limit(1)
        )
        if confirmation is None:
            continue
        revision = db.get(DocumentRevision, confirmation.revision_id)
        if revision is None:
            continue
        yield document, revision, confirmation


def history_bundle(db, encounter: Encounter, *, limit: int = DEFAULT_LIMIT,
                   max_chars: int = DEFAULT_MAX_CHARS) -> dict:
    """Return prior confirmed records for the patient of ``encounter``.

    The current encounter is always excluded. Only encounters admitted before
    the current admission are considered; if the current admission timestamp is
    unparseable, all other encounters are considered.
    """
    if limit < 1:
        limit = 1
    if max_chars < 200:
        max_chars = 200
    current_admitted = _parse(encounter.admitted_at)
    others = db.scalars(select(Encounter).where(
        Encounter.patient_id == encounter.patient_id,
        Encounter.id != encounter.id,
    )).all()
    if current_admitted is not None:
        others = [item for item in others
                  if (parsed := _parse(item.admitted_at)) is not None and parsed < current_admitted]
    others.sort(key=lambda item: (_parse(item.admitted_at) or datetime.min.replace(tzinfo=timezone.utc),
                                  item.admitted_at), reverse=True)

    items: list[dict] = []
    remaining = max_chars
    truncated = False
    for prior in others:
        if len(items) >= limit or remaining < 200:
            break
        for document, revision, confirmation in _confirmed_documents(db, prior.id):
            text, clipped = _document_text(revision, document.document_type, min(remaining, 2000))
            if not text:
                continue
            if clipped:
                truncated = True
            items.append({
                "encounter_id": prior.id,
                "department": prior.department,
                "admitted_at": prior.admitted_at,
                "discharged_at": prior.discharged_at,
                "document_id": document.id,
                "document_type": document.document_type,
                "document_label": DOCUMENT_LABELS.get(document.document_type, document.document_type),
                "revision": revision.number,
                "confirmed_at": confirmation.created_at,
                "text": text,
            })
            remaining -= len(text)
            break
    if len(others) > len(items):
        truncated = truncated or remaining < max_chars
    body = "\n\n".join(
        f"[{item['admitted_at'][:10]} / {item['department']} / {item['document_label']} / "
        f"已确认 v{item['revision']}]\n{item['text']}"
        for item in items
    )
    return {
        "available": bool(items),
        "patient_id": encounter.patient_id,
        "encounter_id": encounter.id,
        "items": items,
        "timeline": _timeline(items, current_admitted),
        "text": body,
        "truncated": truncated,
    }


def history_text(db, encounter: Encounter | None, *, max_chars: int = DEFAULT_MAX_CHARS) -> str:
    if encounter is None:
        return ""
    return history_bundle(db, encounter, max_chars=max_chars)["text"]
