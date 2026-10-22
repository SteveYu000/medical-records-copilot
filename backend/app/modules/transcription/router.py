# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import fail
from app.modules.audit.service import audit
from app.modules.identity.models import User
from app.modules.identity.service import current_user
from app.modules.recordings.service import require_recording
from app.modules.transcription.models import Transcript, TranscriptionJob
from app.modules.transcription.service import enqueue

router = APIRouter(tags=["transcription"])


@router.get("/recordings/{recording_id}/jobs")
def jobs(recording_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    require_recording(db, user, recording_id)
    return list(db.scalars(select(TranscriptionJob).where(TranscriptionJob.recording_id == recording_id)
                          .order_by(TranscriptionJob.generation.desc()).limit(100)))


@router.get("/recordings/{recording_id}/transcripts")
def transcripts(recording_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    require_recording(db, user, recording_id)
    audit(db, user.id, "transcript_read", "recording", recording_id)
    return list(db.scalars(select(Transcript).where(Transcript.recording_id == recording_id)
                          .order_by(Transcript.version.desc()).limit(100)))


@router.post("/recordings/{recording_id}/transcribe", status_code=202)
def retranscribe(recording_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    recording = require_recording(db, user, recording_id, write=True, lock=True)
    if recording.audio_state in {"purge_pending", "purged"}:
        fail(410, "音频已按保留策略清理，不能重新转写")
    if recording.upload_state != "complete":
        fail(409, "请先完成音频上传")
    job = enqueue(db, recording_id)
    audit(db, user.id, "transcription_submit", "job", job.id)
    return job
