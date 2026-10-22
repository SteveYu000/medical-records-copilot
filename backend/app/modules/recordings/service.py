# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import time

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import lock_row
from app.core.errors import fail
from app.modules.audit.service import audit
from app.modules.patients.service import require_encounter
from app.modules.recordings.models import Recording
from app.modules.rounds.service import require_round


def require_recording(db, user, recording_id, *, write=False, lock=False):
    item = lock_row(db, Recording, recording_id) if lock else db.get(Recording, recording_id)
    if item is None:
        fail(404, "录音不存在")
    require_encounter(db, user, item.encounter_id)
    if write and item.owner_id != user.id:
        fail(403, "只能上传或操作本人录音")
    return item


def expire_capture(item):
    now = time.time()
    config = get_settings()
    if item.capture_state == "recording" and (
        now - item.heartbeat_at > config.recording_lease_seconds
        or now - item.created_at > config.max_recording_seconds + 15
    ):
        item.capture_state, item.active_key = "interrupted", None


def create_recording(db, user, round_id, client_key):
    item_round = require_round(db, user, round_id, write=True, lock=True)
    previous = db.scalar(select(Recording).where(Recording.owner_id == user.id, Recording.client_key == client_key))
    if previous:
        if previous.round_id != round_id:
            fail(409, "幂等键已用于其他查房")
        return previous
    if item_round.status != "open":
        fail(409, "查房已完成")
    active = db.scalar(select(Recording).where(Recording.active_key == user.id).with_for_update())
    if active:
        expire_capture(active)
        if active.active_key:
            fail(409, "已有进行中的录音", recording_id=active.id)
        db.flush()
    recording = Recording(round_id=round_id, encounter_id=item_round.encounter_id,
                          owner_id=user.id, client_key=client_key, active_key=user.id)
    db.add(recording)
    db.flush()
    audit(db, user.id, "recording_start", "recording", recording.id)
    return recording


def stop_recording(db, user, recording_id, chunks, duration_ms):
    from app.modules.audio.service import manifest
    item = require_recording(db, user, recording_id, write=True, lock=True)
    if item.audio_state in {"purge_pending", "purged"}:
        fail(410, "音频已按保留策略清理")
    if item.capture_state == "aborted":
        fail(409, "录音已放弃")
    if item.expected_chunks is not None:
        if (item.expected_chunks, item.duration_ms) != (chunks, duration_ms):
            fail(409, "结束参数与已保存的录音清单不同")
        return item
    receipt = manifest(db, item.id)
    if receipt["received"] and max(receipt["received"]) >= chunks:
        fail(409, "上传块数超过结束清单")
    item.expected_chunks, item.duration_ms = chunks, duration_ms
    item.capture_state, item.active_key, item.stopped_at = "stopped", None, time.time()
    audit(db, user.id, "recording_stop", "recording", item.id, expected_chunks=chunks, duration_ms=duration_ms)
    return item


def round_has_unfinished_audio(db, round_id):
    return db.scalar(select(Recording.id).where(Recording.round_id == round_id,
        Recording.capture_state != "aborted", Recording.upload_state != "complete").limit(1)) is not None


def mark_audio(db, recording_id, state):
    item = db.get(Recording, recording_id)
    item.audio_state = state


def processing_manifest(db, recording_id):
    item = db.get(Recording, recording_id)
    if item is None or item.capture_state != "stopped" or item.upload_state != "complete":
        raise ValueError("录音尚未完整提交")
    return {"duration_ms": item.duration_ms, "expected_chunks": item.expected_chunks}


def expired_recordings(db, cutoff, limit):
    return list(db.scalars(select(Recording.id).where(
        Recording.created_at < cutoff, Recording.capture_state.in_(["stopped", "aborted", "interrupted"]),
        Recording.audio_state != "purged",
    ).order_by(Recording.created_at).limit(limit)))


def reserve_audio_purge(db, recording_id, cutoff):
    from app.modules.transcription.service import has_active_job
    item = lock_row(db, Recording, recording_id)
    if item is None or item.created_at >= cutoff or item.capture_state == "recording":
        return False
    if has_active_job(db, recording_id):
        return False
    item.audio_state = "purge_pending"
    return True


def seal_upload(db, user, recording_id):
    from app.modules.audio.service import manifest
    from app.modules.transcription.service import enqueue
    item = require_recording(db, user, recording_id, write=True, lock=True)
    if item.audio_state in {"purge_pending", "purged"}:
        fail(410, "音频已按保留策略清理")
    if item.capture_state != "stopped" or item.expected_chunks is None:
        fail(409, "请先停止采集并提交录音清单")
    receipt = manifest(db, item.id, item.expected_chunks)
    if receipt["missing"]:
        fail(409, "音频块尚未全部上传", missing=receipt["missing"])
    if item.upload_state != "complete":
        item.upload_state = "complete"
        enqueue(db, item.id)
        audit(db, user.id, "audio_commit", "recording", item.id, bytes=receipt["bytes"])
    return item
