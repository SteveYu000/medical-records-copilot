# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import time

from sqlalchemy import or_, select, update

from app.core import db as db_core
from app.core.config import get_settings
from app.core.db import insert_if_missing
from app.core.errors import fail
from app.modules.clinical_facts.service import current_snapshot
from app.modules.completion.models import CompletionRun, CompletionSession, InferenceSlot
from app.modules.documents.models import ClinicalDocument
from app.modules.identity.models import User
from app.modules.patients.service import require_encounter
from app.modules.text_model.adapters import PROMPT_VERSION


def advance_session(db, document_id, actor_id, session_id, seq, local_version):
    keys = {"document_id": document_id, "actor_id": actor_id, "editor_session_id": str(session_id)}
    insert_if_missing(db, CompletionSession, {**keys, "input_seq": seq, "local_version": local_version}, list(keys))
    db.execute(update(CompletionSession).where(*(getattr(CompletionSession, k) == v for k, v in keys.items()),
        CompletionSession.input_seq < seq).values(input_seq=seq, local_version=local_version))
    head = db.scalar(select(CompletionSession).where(*(getattr(CompletionSession, k) == v for k, v in keys.items()))
                     .execution_options(populate_existing=True))
    if head.input_seq != seq or head.local_version != local_version:
        fail(409, "输入位置已改变，已丢弃旧请求")
    db.execute(update(CompletionRun).where(CompletionRun.document_id == document_id,
        CompletionRun.actor_id == actor_id, CompletionRun.editor_session_id == str(session_id),
        CompletionRun.input_seq < seq, CompletionRun.status == "running")
        .values(status="cancelled", finished_at=time.time()))


def begin(db, user, document_id, mode, context):
    advance_session(db, document_id, user.id, context["editor_session_id"], context["input_seq"], context["local_version"])
    if db.get(CompletionRun, context["request_id"]):
        fail(409, "补全请求 ID 已使用")
    run = CompletionRun(id=context["request_id"], document_id=document_id, actor_id=user.id,
        editor_session_id=context["editor_session_id"], input_seq=context["input_seq"], mode=mode,
        context=context, status="running")
    db.add(run)
    db.flush()
    return run


def valid(db, run, allow_ready=False):
    if not run or run.status not in ({"running", "ready"} if allow_ready else {"running"}):
        return False
    doc = db.get(ClinicalDocument, run.document_id)
    user = db.get(User, run.actor_id)
    head = db.get(CompletionSession, (run.document_id, run.actor_id, run.editor_session_id))
    if not doc or not user or not user.active or not head:
        return False
    try:
        require_encounter(db, user, doc.encounter_id)
    except Exception as error:
        from fastapi import HTTPException
        if isinstance(error, HTTPException):
            return False
        raise
    snapshot_valid = doc.snapshot_id == run.context["snapshot_id"]
    latest = current_snapshot(db, doc.encounter_id)
    snapshot_valid = snapshot_valid and run.context.get("evidence_snapshot_id") == (latest.id if latest else None)
    if run.context.get("round_id"):
        from app.modules.rounds.models import Round
        round_item = db.get(Round, run.context["round_id"])
        if not round_item or round_item.input_revision != run.context["round_input_revision"]:
            return False
    if run.context.get("transcript_revision_ids"):
        from app.modules.review.models import ReviewHead
        for revision_id in run.context["transcript_revision_ids"]:
            if not db.scalar(select(ReviewHead.id).where(ReviewHead.current_revision_id == revision_id)):
                return False
    return (head.input_seq == run.input_seq and head.local_version == run.context["local_version"]
        and doc.revision == run.context["document_revision"]
        and snapshot_valid
        and run.context.get("generation_version") == 2
        and run.context.get("prompt_version") == PROMPT_VERSION)


def is_active(request_id):
    with db_core.session_factory()() as db:
        return valid(db, db.get(CompletionRun, request_id))


def accepted(request_id):
    with db_core.session_factory()() as db:
        run = db.get(CompletionRun, request_id)
        return bool(run and (run.result or {}).get("accepted_candidate_id"))


def finish(request_id, status, result=None):
    with db_core.session_factory().begin() as db:
        run = db.get(CompletionRun, request_id)
        if not run or run.status != "running":
            return False
        if status == "ready" and not valid(db, run):
            status, result = "cancelled", None
        count = db.execute(update(CompletionRun).where(CompletionRun.id == request_id, CompletionRun.status == "running")
            .values(status=status, result=result, finished_at=time.time())).rowcount
        return count == 1 and status == "ready"


def acquire_slot(request_id):
    settings = get_settings()
    with db_core.session_factory().begin() as db:
        now = time.time()
        for index in range(settings.text_model_max_concurrency):
            insert_if_missing(db, InferenceSlot, {"id": index, "lease_until": 0}, ["id"])
            count = db.execute(update(InferenceSlot).where(InferenceSlot.id == index,
                or_(InferenceSlot.owner_id.is_(None), InferenceSlot.lease_until < now))
                .values(owner_id=request_id, lease_until=now + settings.text_model_timeout_seconds + 10)).rowcount
            if count == 1:
                return index
    return None


def release_slot(request_id, index):
    with db_core.session_factory().begin() as db:
        db.execute(update(InferenceSlot).where(InferenceSlot.id == index, InferenceSlot.owner_id == request_id)
                   .values(owner_id=None, lease_until=0))

