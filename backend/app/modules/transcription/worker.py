# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import logging
import tempfile
import threading
import time
from pathlib import Path

from app.core.config import get_settings
from app.core.db import lock_row, session_factory
from app.modules.audio.processing import decode_and_validate, remux_for_playback
from app.modules.audio.service import assemble, save_asset
from app.modules.audit.service import audit
from app.modules.recordings.service import mark_audio, processing_manifest
from app.modules.transcription.adapters import ASRServiceError, asr_provider
from app.modules.transcription.models import TranscriptionJob
from app.modules.transcription.service import claim, persist_transcript, renew_lease

logger = logging.getLogger(__name__)


def run_job(job_id: str):
    factory = session_factory()
    with factory.begin() as db:
        token = claim(db, job_id)
        if token is None:
            return False
        job = db.get(TranscriptionJob, job_id)
        recording_id = job.recording_id
        mark_audio(db, recording_id, "processing")

    stop_heartbeat = threading.Event()

    def heartbeat():
        while not stop_heartbeat.wait(max(1, get_settings().job_lease_seconds // 3)):
            try:
                with factory.begin() as db:
                    if not renew_lease(db, job_id, token):
                        return
            except Exception:
                logger.warning("Could not renew task lease for %s", job_id)

    keeper = threading.Thread(target=heartbeat, daemon=True)
    keeper.start()
    try:
        temporary_root = get_settings().storage_root / "work"
        temporary_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=f"{job_id}-", dir=temporary_root) as temporary:
            folder = Path(temporary)
            source, decoded = folder / "source.ogg", folder / "decoded.wav"
            with factory() as db:
                recording = processing_manifest(db, recording_id)
                declared_ms = recording["duration_ms"]
                assemble(db, recording_id, source)
            duration_ms = decode_and_validate(source, decoded, declared_ms)
            compatibility = folder / "playback.webm"
            remux_for_playback(source, compatibility)
            # Persist verified audio before ASR; failed model calls must not prevent playback.
            with factory.begin() as db:
                job = lock_row(db, TranscriptionJob, job_id)
                if job.lease_token != token or job.status != "processing" or job.lease_until <= time.time():
                    return False
                save_asset(db, recording_id, source, duration_ms, compatibility)
                mark_audio(db, recording_id, "ready")
            result = asr_provider().transcribe(decoded)
            with factory.begin() as db:
                job = lock_row(db, TranscriptionJob, job_id)
                if job.lease_token != token or job.status != "processing" or job.lease_until <= time.time():
                    return False
                transcript = persist_transcript(db, job, result)
                from app.modules.review.service import initialize_review
                initialize_review(db, transcript)
                job.status, job.active_key, job.finished_at = "completed", None, time.time()
                audit(db, None, "transcription_complete", "transcript", transcript.id, model=result.model)
        return True
    except Exception as error:
        # Expected media errors are safe to show; internal exceptions retain a generic message.
        message = str(error)[:180] if isinstance(error, ValueError) else "转写处理失败，请检查 Worker 日志与模型配置"
        logger.error("Transcription job %s failed (%s)", job_id, type(error).__name__)
        with factory.begin() as db:
            job = lock_row(db, TranscriptionJob, job_id)
            if job.lease_token == token and job.status == "processing":
                job.error = message
                retryable = not isinstance(error, ASRServiceError) or error.retryable
                if retryable and job.attempts < get_settings().job_max_attempts:
                    job.status = "queued"
                    job.next_attempt_at = time.time() + min(300, 10 * 2 ** job.attempts)
                    job.dispatched_at = 0
                else:
                    job.status, job.active_key, job.finished_at = "failed", None, time.time()
                from sqlalchemy import select

                from app.modules.audio.models import AudioAsset
                if db.scalar(select(AudioAsset.id).where(AudioAsset.recording_id == recording_id)) is None:
                    mark_audio(db, recording_id, "failed")
                audit(db, None, "transcription_failure", "job", job.id, attempts=job.attempts)
        return False
    finally:
        stop_heartbeat.set()
        keeper.join(timeout=5)
