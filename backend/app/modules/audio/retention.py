# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import time
from datetime import timedelta

from sqlalchemy import select

from app.core.db import session_factory
from app.modules.audio.models import AudioAsset, AudioChunk
from app.modules.audio.storage import storage
from app.modules.audit.service import audit
from app.modules.recordings.service import expired_recordings, mark_audio, reserve_audio_purge
from app.modules.transcription.service import has_active_job


def purge_expired_audio(days: int, apply: bool = False, limit: int = 100):
    """Explicit operator action; defaults to a report, with no automated retention policy."""
    cutoff = time.time() - timedelta(days=days).total_seconds()
    report = []
    with session_factory()() as db:
        candidates = expired_recordings(db, cutoff, limit)
    for recording_id in candidates:
        with session_factory().begin() as db:
            if apply and not reserve_audio_purge(db, recording_id, cutoff):
                continue
            if has_active_job(db, recording_id):
                continue
            chunks = list(db.scalars(select(AudioChunk).where(AudioChunk.recording_id == recording_id)))
            asset = db.scalar(select(AudioAsset).where(AudioAsset.recording_id == recording_id))
            keys = [chunk.storage_key for chunk in chunks]
            if asset:
                keys.extend([asset.storage_key, asset.storage_key.removesuffix(".ogg") + ".webm"])
            paths = [storage().path(key) for key in keys]
            report.append({"recording_id": recording_id, "files": len(paths),
                           "bytes": sum(path.stat().st_size for path in paths if path.exists())})
            if apply:
                # Commit the tombstone first. New ASR submissions/playback must stop before files are removed.
                audit(db, None, "audio_retention_mark", "recording", recording_id, days=days)
        if apply:
            for path in paths:
                path.unlink(missing_ok=True)
            with session_factory().begin() as db:
                mark_audio(db, recording_id, "purged")
                audit(db, None, "audio_retention_complete", "recording", recording_id, files=len(paths))
    return report
