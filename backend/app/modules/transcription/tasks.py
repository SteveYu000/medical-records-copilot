# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import time

from celery import Celery
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.db import session_factory
from app.modules.transcription.models import TranscriptionJob
from app.modules.transcription.service import due_jobs

celery_app = Celery("medical_records", broker=get_settings().redis_url)
celery_app.conf.update(
    task_acks_late=True, task_reject_on_worker_lost=True, worker_prefetch_multiplier=1,
    task_ignore_result=True, task_default_queue="asr", broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": 7200},
    task_soft_time_limit=7000, task_time_limit=7100,
    beat_schedule={"recover-persisted-jobs": {"task": "dispatch_jobs", "schedule": 15.0,
                                            "options": {"queue": "control"}}},
)


@celery_app.task(name="transcribe_recording")
def transcribe_recording(job_id):
    from app.modules.transcription.worker import run_job
    return run_job(job_id)


@celery_app.task(name="dispatch_jobs", queue="control")
def dispatch_jobs():
    # The DB job is an outbox. A crash between commit and publish is recovered by the next scan.
    with session_factory().begin() as db:
        config = get_settings()
        recent_threshold = time.time() - config.task_redelivery_seconds
        recently_dispatched = db.scalar(select(func.count()).select_from(TranscriptionJob).where(
            TranscriptionJob.status == "queued", TranscriptionJob.dispatched_at >= recent_threshold,
        ))
        # Bound broker lookahead; long GPU queues live in PostgreSQL rather than duplicate broker messages.
        capacity = max(0, config.task_dispatch_limit - recently_dispatched)
        if capacity == 0:
            return 0
        ids = due_jobs(db, limit=1000)
        jobs = list(db.scalars(select(TranscriptionJob).where(
            TranscriptionJob.id.in_(ids), TranscriptionJob.dispatched_at < recent_threshold,
        ).order_by(TranscriptionJob.created_at).limit(capacity).with_for_update(skip_locked=True)))
        job_ids = [job.id for job in jobs]
        for job in jobs:
            job.dispatched_at = time.time()
    for job_id in job_ids:
        transcribe_recording.delay(job_id)
    return len(job_ids)
