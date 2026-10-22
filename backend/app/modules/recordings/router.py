# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import time
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import fail
from app.modules.audit.service import audit
from app.modules.identity.models import User
from app.modules.identity.service import current_user
from app.modules.recordings.models import Recording
from app.modules.recordings.service import (
    create_recording,
    expire_capture,
    require_recording,
    seal_upload,
    stop_recording,
)
from app.modules.rounds.service import require_round

router = APIRouter(tags=["recordings"])


class RecordingInput(BaseModel):
    round_id: str
    client_key: str = Field(min_length=1, max_length=80)
    codec: Literal["opus"] = "opus"
    bitrate: Literal[64000] = 64000
    application: Literal["voip"] = "voip"
    channels: Literal[1] = 1
    format: Literal["ogg"] = "ogg"


class StopInput(BaseModel):
    expected_chunks: int = Field(ge=1, le=10000)
    duration_ms: int = Field(ge=1, le=3600000)


@router.post("/recordings", status_code=201)
def start(body: RecordingInput, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    return create_recording(db, user, body.round_id, body.client_key)


@router.get("/rounds/{round_id}/recordings")
def list_recordings(round_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    require_round(db, user, round_id)
    return list(db.scalars(select(Recording).where(Recording.round_id == round_id).order_by(Recording.created_at)))


@router.get("/recordings/{recording_id}")
def detail(recording_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    item = require_recording(db, user, recording_id)
    expire_capture(item)
    return item


@router.post("/recordings/{recording_id}/heartbeat")
def heartbeat(recording_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    item = require_recording(db, user, recording_id, write=True, lock=True)
    expire_capture(item)
    if item.capture_state != "recording":
        db.commit()
        fail(409, "采集会话已中断，请结束当前段并手动开启下一段")
    remaining = get_settings().max_recording_seconds - (time.time() - item.created_at)
    item.heartbeat_at = time.time()
    return {"ok": True, "remaining_seconds": max(0, int(remaining))}


@router.post("/recordings/{recording_id}/stop")
def stop(recording_id: str, body: StopInput, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    return stop_recording(db, user, recording_id, body.expected_chunks, body.duration_ms)


@router.post("/recordings/{recording_id}/complete")
def complete(recording_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    return seal_upload(db, user, recording_id)


@router.post("/recordings/{recording_id}/abort")
def abort(recording_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    item = require_recording(db, user, recording_id, write=True, lock=True)
    if item.upload_state == "complete":
        fail(409, "已提交的录音不能放弃")
    item.capture_state, item.active_key = "aborted", None
    audit(db, user.id, "recording_abort", "recording", item.id)
    return item
