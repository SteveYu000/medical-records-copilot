# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import difflib
import hashlib
import re

from sqlalchemy import select

from app.core.db import new_id
from app.core.errors import fail
from app.modules.audit.service import audit
from app.modules.review.correction import GlossaryCorrection
from app.modules.review.models import Confirmation, CorrectionSuggestion, ReviewHead, Revision
from app.modules.transcription.service import require_transcript


def initialize_review(db, transcript):
    db.add(ReviewHead(transcript_id=transcript.id))
    for suggestion in GlossaryCorrection().suggest(transcript.text):
        db.add(CorrectionSuggestion(transcript_id=transcript.id, **suggestion))


def differences(original, revised, revision_id):
    changes = []
    for index, (tag, a, b, c, d) in enumerate(difflib.SequenceMatcher(None, original, revised, autojunk=False).get_opcodes()):
        if tag == "equal":
            continue
        before, after = original[a:b], revised[c:d]
        # Include context: replacing just the digit in '5 mg' must still be classified as dosage.
        context = original[max(0, a - 12):b + 12] + revised[max(0, c - 12):d + 12]
        risks = []
        if re.search(r"[左右]", context):
            risks.append("左右侧别")
        if re.search(r"[阴阳]性|未见|无|否认", context):
            risks.append("阴阳性或否定")
        if re.search(r"\d|mg|ml|μg|毫克|剂量|单位", context, re.I):
            risks.append("数值或剂量")
        if re.search(r"药|片|胶囊|注射|西林|头孢|胰岛素", context):
            risks.append("药物")
        changes.append({"id": hashlib.sha256(f"{revision_id}:{index}:{before}:{after}".encode()).hexdigest(),
                        "before": before, "after": after, "original_start": a, "revised_start": c,
                        "risks": risks or ["文本修改"], "requires_confirmation": True})
    return changes


def read_review(db, user, transcript_id):
    transcript = require_transcript(db, user, transcript_id)
    head = db.scalar(select(ReviewHead).where(ReviewHead.transcript_id == transcript_id))
    revision = db.get(Revision, head.current_revision_id) if head.current_revision_id else None
    confirmation = db.scalar(select(Confirmation).where(Confirmation.revision_id == revision.id)) if revision else None
    suggestions = list(db.scalars(select(CorrectionSuggestion).where(CorrectionSuggestion.transcript_id == transcript_id)))
    history = list(db.scalars(select(Revision).where(Revision.transcript_id == transcript_id)
                              .order_by(Revision.number.desc()).limit(100)))
    return {"transcript_id": transcript.id, "revision": head.revision, "revision_id": head.current_revision_id,
            "text": revision.text if revision else transcript.text, "changes": revision.changes if revision else [],
            "confirmation": confirmation, "suggestions": suggestions,
            "history": [{"id": r.id, "number": r.number, "author_id": r.author_id,
                         "created_at": r.created_at} for r in history]}


def save_review(db, user, transcript_id, expected_revision, text, decisions):
    transcript = require_transcript(db, user, transcript_id)
    head = db.scalar(select(ReviewHead).where(ReviewHead.transcript_id == transcript_id).with_for_update())
    if head.revision != expected_revision:
        fail(409, "修订版本已改变，请重新加载后合并修改", current_revision=head.revision)
    revision_id = new_id()
    revision = Revision(id=revision_id, transcript_id=transcript_id, number=head.revision + 1,
                        parent_id=head.current_revision_id, text=text, author_id=user.id,
                        changes=differences(transcript.text, text, revision_id))
    db.add(revision)
    db.flush()
    for decision in decisions:
        suggestion = db.get(CorrectionSuggestion, decision.suggestion_id)
        if suggestion is None or suggestion.transcript_id != transcript_id:
            fail(422, "纠错建议与转写版本不匹配")
        if suggestion.status != "pending":
            fail(409, "纠错建议已处理，请重新加载")
        if decision.status == "accepted" and suggestion.replacement not in text:
            fail(422, "修订文本尚未包含接受的纠错建议")
        suggestion.status, suggestion.decided_revision_id = decision.status, revision_id
        audit(db, user.id, "correction_decision", "suggestion", suggestion.id, status=decision.status,
              revision_id=revision_id)
    head.revision, head.current_revision_id = revision.number, revision_id
    audit(db, user.id, "review_save", "revision", revision_id, number=revision.number)
    return read_review(db, user, transcript_id)


def confirm_review(db, user, transcript_id, revision_id, acknowledged):
    require_transcript(db, user, transcript_id)
    head = db.scalar(select(ReviewHead).where(ReviewHead.transcript_id == transcript_id).with_for_update())
    if head.current_revision_id != revision_id or not revision_id:
        fail(409, "请先保存，并确认当前修订版本")
    revision = db.get(Revision, revision_id)
    required = {change["id"] for change in revision.changes if change["requires_confirmation"]}
    if set(acknowledged) != required:
        fail(422, "请逐项确认本次修订的文本差异", missing=sorted(required - set(acknowledged)))
    previous = db.scalar(select(Confirmation).where(Confirmation.revision_id == revision_id))
    if previous is None:
        db.add(Confirmation(revision_id=revision_id, actor_id=user.id, acknowledged_change_ids=sorted(required)))
        audit(db, user.id, "review_confirm", "revision", revision_id, change_count=len(required))
        db.flush()
    return read_review(db, user, transcript_id)
