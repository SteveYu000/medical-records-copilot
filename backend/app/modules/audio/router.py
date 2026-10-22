# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from typing import Literal

from fastapi import APIRouter, Depends, Header, Path, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.core.db import get_db, session_factory
from app.core.errors import fail
from app.modules.audio.service import manifest, playback_path, put_chunk
from app.modules.audit.service import audit
from app.modules.identity.models import User
from app.modules.identity.service import current_user
from app.modules.recordings.service import require_recording

router = APIRouter(prefix="/recordings", tags=["audio"])


@router.put("/{recording_id}/chunks/{sequence}")
async def upload(request: Request, recording_id: str, sequence: int = Path(ge=0, le=9999),
                 x_content_sha256: str = Header(pattern="^[a-f0-9]{64}$")):
    # Read the bounded request before opening a DB transaction.
    body = bytearray()
    async for block in request.stream():
        body.extend(block)
        if len(body) > get_settings().max_chunk_bytes:
            fail(413, "音频块超过大小上限")

    def save():
        with session_factory().begin() as db:
            user = current_user(request, db)
            return put_chunk(db, user, recording_id, sequence, x_content_sha256, bytes(body))
    return await run_in_threadpool(save)


@router.get("/{recording_id}/manifest")
def receipt(recording_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    item = require_recording(db, user, recording_id)
    return manifest(db, item.id, item.expected_chunks)


@router.get("/{recording_id}/audio")
def playback(recording_id: str, container: Literal["ogg", "webm"] = "ogg",
             user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    item = require_recording(db, user, recording_id)
    if item.audio_state in {"purge_pending", "purged"}:
        fail(410, "音频已按保留策略清理")
    path = playback_path(db, recording_id, container)
    audit(db, user.id, "audio_playback", "recording", recording_id, container=container)
    return FileResponse(path, media_type=f"audio/{container}", headers={"Cache-Control": "private, no-store"})
