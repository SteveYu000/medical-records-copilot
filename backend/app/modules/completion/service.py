# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
import logging
import re
import time

import anyio
import httpx
from sqlalchemy import select, update

from app.core import db as db_core
from app.core.config import get_settings
from app.core.db import insert_if_missing, new_id
from app.core.errors import fail
from app.modules.audit.service import audit
from app.modules.completion import local_index, registry
from app.modules.completion.context import build_context
from app.modules.completion.models import CompletionFeedback, CompletionRun
from app.modules.documents.service import require_document
from app.modules.text_model.adapters import PROMPT_VERSION, text_provider, valid_quotes


def envelope(context, **payload):
    return {"request_id": context["request_id"], "editor_session_id": context["editor_session_id"],
        "input_seq": context["input_seq"], "local_version": context["local_version"],
        "document_revision": context["document_revision"], "section_id": context["section_id"],
        "cursor": context["cursor"], "snapshot_id": context["snapshot_id"],
        "prefix": context["prefix"], "suffix": context["suffix"],
        "prompt_version": context.get("prompt_version", PROMPT_VERSION),
        "model": context.get("model", ""), **payload}


def prepare_inference(db, user, document_id, body, mode):
    started = time.monotonic()
    context, evidence = build_context(db, user, document_id, body)
    context["_started_at"] = started
    context["actor_id"] = user.id
    context["prompt_version"] = PROMPT_VERSION
    context["model"] = get_settings().text_model_name
    registry.begin(db, user, document_id, mode, context)
    audit(db, user.id, "completion_request", "completion", context["request_id"], mode=mode,
          document_id=document_id, snapshot_id=context["snapshot_id"])
    # Function-scoped dependencies close before inference/streaming. No long-lived DB transaction.
    return context, evidence


def validated_result(mode, raw, evidence, context):
    """Validate edits/provenance, without enumerating possible medical expressions."""
    if not isinstance(raw, dict):
        raise ValueError("invalid completion object")
    sources = {item["id"]: item for item in evidence}
    number_pattern = r"(?<![0-9.])[-+]?\d+(?:\.\d+)?(?:%|％)?"
    known_numbers = set(re.findall(number_pattern, context["prefix"] + " " + context["suffix"] + " "
                                  + " ".join(item["text"] for item in evidence) + " "
                                  + " ".join(item["text"] for item in context.get("other_sections", []))))

    def checked(item, maximum):
        if not isinstance(item, dict) or set(item) != ({"text", "replace_tail", "source_ids"} if mode == "candidates" else {"text", "source_ids", "evidence_quotes"}):
            raise ValueError("invalid completion fields")
        text, ids = item["text"], item["source_ids"]
        if (not isinstance(text, str) or len(text) > maximum or "\n" in text or "\r" in text
            or any(ord(char) < 32 for char in text)):
            raise ValueError("invalid insertion text")
        if (not isinstance(ids, list) or len(ids) > 4 or any(not isinstance(i, str) or i not in sources for i in ids)
            or len(set(ids)) != len(ids)):
            raise ValueError("invalid source reference")
        return text, ids

    if mode == "candidates":
        items = raw.get("candidates")
        if set(raw) != {"candidates"} or not isinstance(items, list) or len(items) > 3:
            raise ValueError("invalid candidates")
        candidates, seen = [], set()
        for item in items:
            text, ids = checked(item, 64)
            tail = item["replace_tail"]
            if (not isinstance(tail, str) or len(tail) > 16 or not context["prefix"].endswith(tail)
                or re.search(r"[。！？；，：\n]", tail)):
                raise ValueError("replacement is outside the editable tail")
            if not text.strip() or text == tail or (tail, text) in seen:
                continue
            # Structural edit guards, not a medical word list. Never remove numeric input,
            # turn a candidate into another sentence, or silently discard the existing word.
            if re.search(r"[0-9]", tail) or re.search(r"[，。；！？：,;!?\n]", text):
                continue
            if set(re.findall(number_pattern, text)) - known_numbers:
                continue
            if tail and not text.startswith(tail) and (len(tail) < 2 or len(text) < len(tail)
                    or text[0] != tail[0] or sum(a != b for a, b in zip(tail, text, strict=False)) > 1):
                continue
            seen.add((tail, text))
            candidates.append({"id": new_id(), "text": text,
                "replace_chars": len(tail.encode("utf-16-le")) // 2,
                "replace_tail": tail, "fact_ids": [], "source_ids": ids,
                "requires_review": True})
        return {"candidates": candidates}
    if set(raw) != {"text", "source_ids", "evidence_quotes"}:
        raise ValueError("invalid continuation fields")
    text, ids = checked(raw, 120)
    quotes = raw["evidence_quotes"]
    if text and (not valid_quotes(quotes, {key: value["text"] for key, value in sources.items()})
                 or set(ids) != {item["source_id"] for item in quotes}):
        text, ids, quotes = "", [], []
    if set(re.findall(number_pattern, text)) - known_numbers or (len(context["prefix"]) >= 3 and text.startswith(context["prefix"])):
        text, ids = "", []
    if text and context["suffix"].startswith(text):
        text, ids = "", []  # A proposed insertion must not duplicate the right context.
    # Reference IDs denote model-provided context, not proof of clinical correctness.
    # No new fact records or confirmed claims are created by displaying/accepting text.
    return {"text": text, "fact_ids": [], "source_ids": ids if text else [],
            "evidence_quotes": quotes if text else [], "requires_review": True,
            "source_snapshot_id": context.get("evidence_snapshot_id")}


def _local_candidates(context):
    if not context.get("actor_id") or not context.get("encounter_id"):
        return local_index.LocalResult([], False)
    with db_core.session_factory()() as db:
        return local_index.candidates(
            db, actor_id=context["actor_id"], department=context.get("department", ""),
            section=context["section_id"], encounter_id=context["encounter_id"],
            prefix=context["prefix"],
        )


def _streamed_candidates(request_id):
    with db_core.session_factory()() as db:
        run = db.get(CompletionRun, request_id)
        return list((run.result or {}).get("candidates", [])) if run else []


def _store_streamed_candidate(request_id, candidate):
    with db_core.session_factory().begin() as db:
        run = db.get(CompletionRun, request_id)
        if not run or run.status != "running":
            return False
        result = run.result or {}
        candidates = list(result.get("candidates", []))
        if any(item.get("id") == candidate.get("id") for item in candidates):
            return False
        candidates.append(candidate)
        run.result = {**result, "candidates": candidates, "status": "ready", "provider": "responses-model"}
        return True


async def _stream_candidate_task(provider, context, evidence, on_candidate):
    seen, items = set(), []
    async for raw in provider.stream_candidates(context, evidence):
        try:
            validated = validated_result("candidates", {"candidates": [raw]}, evidence, context)
        except ValueError:
            continue
        for candidate in validated.get("candidates", []):
            key = (candidate["replace_tail"], candidate["text"])
            if key in seen:
                continue
            seen.add(key)
            items.append(candidate)
            await on_candidate(candidate)
    return {"candidates": items}


async def infer(request, context, evidence, mode, on_candidate=None):
    request_id = context["request_id"]
    fallback = {"candidates": []} if mode == "candidates" else {"text": "", "fact_ids": [], "source_ids": [], "requires_review": True}
    config = get_settings()
    if mode == "candidates" and config.completion_local_enabled:
        local = await asyncio.to_thread(_local_candidates, context)
        if local.confident:
            try:
                local_answer = validated_result(mode, {"candidates": local.items}, evidence, context)
            except ValueError:
                local_answer = fallback
            if local_answer.get("candidates"):
                result = {**local_answer, "status": "ready", "provider": "local-trie",
                          "elapsed_ms": round((time.monotonic() - context["_started_at"]) * 1000)}
                accepted = await asyncio.to_thread(registry.finish, request_id, "ready", result)
                return (envelope(context, **result) if accepted
                        else envelope(context, **fallback, status="cancelled", provider="local-trie"))
    if not context["prefix"].strip():
        result = {**fallback, "status": "empty", "provider": text_provider().name}
        await asyncio.to_thread(registry.finish, request_id, "ready", result)
        return envelope(context, **result)
    timeout = min(context["remaining_budget_ms"], config.completion_candidate_timeout_ms) / 1000 if mode == "candidates" else config.text_model_timeout_seconds
    deadline = context.get("_started_at", time.monotonic()) + timeout
    slot = None
    task = None
    provider = text_provider()
    status, answer = "unavailable", fallback
    try:
        slot = await asyncio.to_thread(registry.acquire_slot, request_id)
        if slot is None:
            status = "busy"
        else:
            if mode == "candidates" and on_candidate and hasattr(provider, "stream_candidates"):
                task = asyncio.create_task(_stream_candidate_task(provider, context, evidence, on_candidate))
            else:
                task = asyncio.create_task(provider.generate(mode, context, evidence))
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
                    if time.monotonic() >= deadline:
                        status = "timeout"
                        break
                    answer = validated_result(mode, task.result(), evidence, context)
                    status = "ready" if answer.get("candidates") or answer.get("text") else "empty"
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
    if mode == "candidates" and status in {"ready", "empty"} and time.monotonic() >= deadline:
        status = "timeout"
    if mode == "candidates" and on_candidate and status in {"timeout", "unavailable"}:
        partial = await asyncio.to_thread(_streamed_candidates, request_id)
        if partial:
            answer, status = {"candidates": partial}, "ready"
    if status not in {"ready", "empty"}:
        answer = fallback
    result = {**answer, "status": status, "provider": provider.name,
              "elapsed_ms": round((time.monotonic() - context.get("_started_at", deadline - timeout)) * 1000)}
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


async def candidate_stream(request, context, options):
    def line(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n"
    request_id = context["request_id"]
    queue: asyncio.Queue = asyncio.Queue()
    visible: list[dict] = []

    async def on_candidate(candidate):
        if await asyncio.to_thread(_store_streamed_candidate, request_id, candidate):
            queue.put_nowait(candidate)

    yield line(envelope(context, event="status", status="generating"))
    task = asyncio.create_task(infer(request, context, options, "candidates", on_candidate=on_candidate))
    last_status = time.monotonic()
    try:
        while True:
            if task.done() and queue.empty():
                break
            try:
                candidate = await asyncio.wait_for(queue.get(), timeout=0.25)
            except TimeoutError:
                if await request.is_disconnected():
                    return
                if await asyncio.to_thread(registry.accepted, request_id):
                    yield line(envelope(context, status="accepted", provider="responses-model", event="result"))
                    return
                if not task.done() and time.monotonic() - last_status >= 5:
                    last_status = time.monotonic()
                    yield line(envelope(context, event="status", status="generating"))
                continue
            if await request.is_disconnected():
                return
            if await asyncio.to_thread(registry.accepted, request_id):
                yield line(envelope(context, status="accepted", provider="responses-model", event="result"))
                return
            visible.append(candidate)
            yield line({**envelope(context, event="candidate"), "candidate": candidate})
        try:
            result = task.result()
        except (asyncio.CancelledError, Exception):
            if await asyncio.to_thread(registry.accepted, request_id):
                yield line(envelope(context, status="accepted", provider="responses-model", event="result"))
                return
            raise
        if visible:
            result = {**result, "candidates": visible}
        else:
            for candidate in result.get("candidates") or []:
                visible.append(candidate)
                yield line({**envelope(context, event="candidate"), "candidate": candidate})
        if await asyncio.to_thread(registry.accepted, request_id):
            yield line(envelope(context, status="accepted", provider="responses-model", event="result"))
            return
        yield line({**result, "event": "result"})
    finally:
        with anyio.CancelScope(shield=True):
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def _run_candidate(run, candidate_id):
    return next((candidate for candidate in (run.result or {}).get("candidates", [])
                 if candidate.get("id") == candidate_id), None)


def _remember_candidate(db, run, candidate, action):
    context = run.context or {}
    if run.mode != "candidates" or not candidate or not context.get("actor_id") or not context.get("encounter_id"):
        return
    local_index.remember(
        db, actor_id=context["actor_id"], department=context.get("department", ""),
        section=context.get("section_id", ""), encounter_id=context["encounter_id"],
        prefix=context.get("prefix", ""), candidate=candidate, action=action,
    )


def accept_candidate(db, user, document_id, request_id, candidate_id):
    run = require_run(db, user, document_id, request_id)
    if run.mode != "candidates":
        fail(422, "该请求不是候选词")
    if run.status not in {"running", "ready"} or not registry.valid(db, run, allow_ready=True):
        fail(409, "该补全已过期，不能接受")
    candidate = _run_candidate(run, candidate_id)
    if candidate is None:
        fail(422, "候选词不在本次返回结果中")
    run.status = "ready"
    run.result = {**(run.result or {}), "accepted_candidate_id": candidate_id}
    inserted = insert_if_missing(db, CompletionFeedback, {"id": new_id(),
        "request_id": run.id, "action": "accepted", "candidate_id": candidate_id},
        ["request_id", "action", "candidate_id"])
    if inserted.rowcount == 1:
        _remember_candidate(db, run, candidate, "accepted")
        audit(db, user.id, "completion_feedback", "completion", run.id,
              feedback_action="accepted", candidate_id=candidate_id, document_id=document_id)
    return {"request_id": run.id, "candidate": candidate}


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
            fail(422, "候选词不在本次模型返回结果中")
    if body.action in {"undone", "modified"} and not db.scalar(select(CompletionFeedback.id).where(
        CompletionFeedback.request_id == run.id, CompletionFeedback.action == "accepted",
        CompletionFeedback.candidate_id == body.candidate_id)):
        fail(409, "尚未接受此补全")
    candidate = _run_candidate(run, body.candidate_id) if run.mode == "candidates" else None
    inserted = insert_if_missing(db, CompletionFeedback, {"id": new_id(),
        "request_id": run.id, "action": body.action, "candidate_id": body.candidate_id},
        ["request_id", "action", "candidate_id"])
    if inserted.rowcount != 1:
        return {"ok": True}
    if body.action == "accepted" and candidate:
        run.result = {**(run.result or {}), "accepted_candidate_id": candidate["id"]}
    if body.action in {"undone", "modified"} and (run.result or {}).get("accepted_candidate_id") == body.candidate_id:
        run.result = {key: value for key, value in (run.result or {}).items() if key != "accepted_candidate_id"}
    _remember_candidate(db, run, candidate, body.action)
    audit(db, user.id, "completion_feedback", "completion", run.id,
          feedback_action=body.action, candidate_id=body.candidate_id, document_id=document_id)
    return {"ok": True}

