import asyncio
import json
import logging
import time

import anyio
import httpx
from sqlalchemy import select, update

from app.core.config import get_settings
from app.core.db import insert_if_missing, new_id
from app.core.errors import fail
from app.modules.audit.service import audit
from app.modules.completion import registry
from app.modules.completion.context import build_context, continuation_options
from app.modules.completion.models import CompletionFeedback, CompletionRun
from app.modules.documents.service import require_document
from app.modules.terminology.service import candidates
from app.modules.text_model.adapters import text_provider


def envelope(context, **payload):
    return {"request_id": context["request_id"], "editor_session_id": context["editor_session_id"],
        "input_seq": context["input_seq"], "local_version": context["local_version"],
        "document_revision": context["document_revision"], "section_id": context["section_id"],
        "cursor": context["cursor"], "snapshot_id": context["snapshot_id"], "term_version": context["term_version"], **payload}


def base_candidates(db, user, document_id, body):
    context, _ = build_context(db, user, document_id, body)
    run = registry.begin(db, user, document_id, "candidates", context)
    result = {"candidates": candidates(db, user, context["document_type"], context["section_id"], context["prefix"]),
              "provider": "audited-terms", "status": "ready"}
    run.status, run.result, run.finished_at = "ready", result, time.time()
    return envelope(context, **result)


def prepare_inference(db, user, document_id, body, mode):
    context, facts = build_context(db, user, document_id, body)
    if mode == "ranking":
        base = db.get(CompletionRun, body.base_request_id) if body.base_request_id else None
        keys = ["editor_session_id", "input_seq", "local_version", "document_revision", "section_id", "cursor",
                "snapshot_id", "term_version", "prefix", "suffix"]
        if (not base or base.document_id != document_id or base.actor_id != user.id or base.mode != "candidates"
            or base.status != "ready" or any(base.context[k] != context[k] for k in keys)):
            fail(409, "候选词请求已失效，请重新查询")
        options = (base.result or {}).get("candidates", [])
    else:
        options = continuation_options(context, facts)
    registry.begin(db, user, document_id, mode, context)
    audit(db, user.id, "completion_request", "completion", context["request_id"], mode=mode,
          document_id=document_id, snapshot_id=context["snapshot_id"])
    # Function-scoped dependencies close before inference/streaming. No long-lived DB transaction.
    return context, options


def validated_result(mode, raw, options):
    if mode == "ranking":
        ids = raw.get("candidate_ids")
        allowed = {option["id"]: option for option in options}
        if not isinstance(ids, list) or any(not isinstance(i, str) or i not in allowed for i in ids) or len(set(ids)) != len(ids):
            raise ValueError("model returned unapproved candidates")
        ordered = [allowed[i] for i in ids] + [o for o in options if o["id"] not in ids]
        return {"candidates": ordered}
    if raw == {"text": "", "fact_ids": []}:
        return {"text": "", "fact_ids": [], "requires_review": True}
    for option in options:
        if raw.get("text") == option["text"] and raw.get("fact_ids") == option["fact_ids"]:
            return dict(option)
    raise ValueError("model continuation is not supported by the confirmed facts")


async def infer(request, context, options, mode):
    request_id = context["request_id"]
    fallback = {"candidates": options} if mode == "ranking" else {"text": "", "fact_ids": [], "requires_review": True}
    if not options:
        result = {**fallback, "status": "empty", "provider": text_provider().name}
        await asyncio.to_thread(registry.finish, request_id, "ready", result)
        return envelope(context, **result)
    config = get_settings()
    timeout = min(context["remaining_budget_ms"], config.completion_candidate_timeout_ms) / 1000 if mode == "ranking" else config.text_model_timeout_seconds
    deadline = time.monotonic() + timeout
    slot = None
    task = None
    provider = text_provider()
    status, answer = "unavailable", fallback
    try:
        slot = await asyncio.to_thread(registry.acquire_slot, request_id)
        if slot is None:
            status = "busy"
        else:
            task = asyncio.create_task(provider.generate(mode, context, options))
            while True:
                if time.monotonic() >= deadline:
                    status = "timeout"
                    break
                if not await asyncio.to_thread(registry.is_active, request_id):
                    status = "cancelled"
                    break
                if await request.is_disconnected():
                    status = "cancelled"
                    break
                done, _ = await asyncio.wait({task}, timeout=min(0.15, max(0, deadline - time.monotonic())))
                if done:
                    answer = validated_result(mode, task.result(), options)
                    status = "ready"
                    break
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        # Errors deliberately omit patient text, model response, endpoint keys and URLs.
        logging.getLogger(__name__).warning("Completion model output unavailable or rejected")
        status = "unavailable"
    except asyncio.CancelledError:
        status = "cancelled"
        raise
    finally:
        # Starlette cancels its streaming task group on disconnect. Shield the short
        # cleanup so an aborted tab cannot keep a shared inference slot occupied.
        with anyio.CancelScope(shield=True):
            if task:
                if not task.done():
                    task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            if slot is not None:
                await asyncio.to_thread(registry.release_slot, request_id, slot)
            if status == "cancelled":
                await asyncio.to_thread(registry.finish, request_id, "cancelled")
    if status == "cancelled":
        return envelope(context, **fallback, status=status, provider=provider.name)
    result = {**answer, "status": status, "provider": provider.name}
    accepted = await asyncio.to_thread(registry.finish, request_id, "ready", result)
    return envelope(context, **result) if accepted else envelope(context, **fallback, status="cancelled", provider=provider.name)


async def continuation_stream(request, context, options):
    def line(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n"
    yield line(envelope(context, event="status", status="generating"))
    task = asyncio.create_task(infer(request, context, options, "continuation"))
    try:
        while not task.done():
            done, _ = await asyncio.wait({task}, timeout=10)
            if not done:
                yield line(envelope(context, event="status", status="generating"))
        yield line({**task.result(), "event": "result"})
    finally:
        with anyio.CancelScope(shield=True):
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def cancel_session(db, user, document_id, body):
    require_document(db, user, document_id)
    registry.advance_session(db, document_id, user.id, body.editor_session_id, body.input_seq, body.local_version)
    return {"status": "cancelled"}


def require_run(db, user, document_id, request_id):
    require_document(db, user, document_id)
    run = db.get(CompletionRun, request_id)
    if not run or run.document_id != document_id or run.actor_id != user.id:
        fail(404, "补全请求不存在")
    return run


def cancel_run(db, user, document_id, request_id):
    run = require_run(db, user, document_id, request_id)
    db.execute(update(CompletionRun).where(CompletionRun.id == run.id, CompletionRun.status.in_(["running", "ready"]))
               .values(status="cancelled", finished_at=time.time()))
    return {"status": "cancelled"}


def feedback(db, user, document_id, request_id, body):
    run = require_run(db, user, document_id, request_id)
    if body.action == "accepted":
        if not registry.valid(db, run, allow_ready=True) or run.status != "ready":
            fail(409, "该补全已过期，不能接受")
        if run.mode == "continuation":
            if body.candidate_id or not (run.result or {}).get("text"):
                fail(422, "没有可接受的续写")
        elif body.candidate_id not in {c["id"] for c in (run.result or {}).get("candidates", [])}:
            fail(422, "候选词不在已审核结果中")
    if body.action in {"undone", "modified"} and not db.scalar(select(CompletionFeedback.id).where(
        CompletionFeedback.request_id == run.id, CompletionFeedback.action == "accepted",
        CompletionFeedback.candidate_id == body.candidate_id)):
        fail(409, "尚未接受此补全")
    inserted = insert_if_missing(db, CompletionFeedback, {"id": new_id(),
        "request_id": run.id, "action": body.action, "candidate_id": body.candidate_id},
        ["request_id", "action", "candidate_id"])
    if inserted.rowcount != 1:
        return {"ok": True}
    audit(db, user.id, "completion_feedback", "completion", run.id,
          feedback_action=body.action, candidate_id=body.candidate_id, document_id=document_id)
    return {"ok": True}

