# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import time

from sqlalchemy import func, or_, select, update

from app.core.config import get_settings
from app.core.db import new_id
from app.modules.transcription.models import Transcript, TranscriptionJob


def enqueue(db, recording_id):
    active = db.scalar(select(TranscriptionJob).where(TranscriptionJob.active_key == recording_id))
    if active:
        return active
    generation = 1 + (db.scalar(select(func.max(TranscriptionJob.generation)).where(
        TranscriptionJob.recording_id == recording_id)) or 0)
    job = TranscriptionJob(recording_id=recording_id, generation=generation, active_key=recording_id)
    db.add(job)
    db.flush()
    return job


def has_active_job(db, recording_id):
    return db.scalar(select(TranscriptionJob.id).where(TranscriptionJob.active_key == recording_id)) is not None


def due_jobs(db, limit=100):
    now = time.time()
    return list(db.scalars(select(TranscriptionJob.id).where(
        or_(TranscriptionJob.status == "queued",
            (TranscriptionJob.status == "processing") & (TranscriptionJob.lease_until < now)),
        TranscriptionJob.next_attempt_at <= now
    ).order_by(TranscriptionJob.created_at).limit(limit)))


def claim(db, job_id):
    now = time.time()
    config = get_settings()
    token = new_id()
    eligible = or_(TranscriptionJob.status == "queued",
                   (TranscriptionJob.status == "processing") & (TranscriptionJob.lease_until < now))
    result = db.execute(update(TranscriptionJob).where(
        TranscriptionJob.id == job_id, eligible, TranscriptionJob.next_attempt_at <= now,
        TranscriptionJob.attempts < config.job_max_attempts,
    ).values(status="processing", lease_token=token, lease_until=now + config.job_lease_seconds,
             attempts=TranscriptionJob.attempts + 1, error=None))
    if result.rowcount != 1:
        db.execute(update(TranscriptionJob).where(
            TranscriptionJob.id == job_id, eligible,
            TranscriptionJob.attempts >= config.job_max_attempts,
        ).values(status="failed", active_key=None, error="处理重试次数已达上限"))
        return None
    return token


def renew_lease(db, job_id, token):
    result = db.execute(update(TranscriptionJob).where(
        TranscriptionJob.id == job_id, TranscriptionJob.status == "processing",
        TranscriptionJob.lease_token == token,
    ).values(lease_until=time.time() + get_settings().job_lease_seconds))
    return result.rowcount == 1


def persist_transcript(db, job, result):
    transcript = Transcript(job_id=job.id, recording_id=job.recording_id, version=job.generation,
                            text=result.text, segments=result.segments, raw_output=result.raw,
                            model=result.model, model_version=result.model_version, is_demo=result.is_demo)
    db.add(transcript)
    db.flush()
    return transcript


def require_transcript(db, user, transcript_id):
    from app.core.errors import fail
    from app.modules.recordings.service import require_recording
    transcript = db.get(Transcript, transcript_id)
    if transcript is None:
        fail(404, "转写版本不存在")
    require_recording(db, user, transcript.recording_id)
    return transcript
