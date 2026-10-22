# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import hashlib

from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import fail
from app.modules.audio.models import AudioAsset, AudioChunk
from app.modules.audio.storage import sha256_file, storage
from app.modules.recordings.service import require_recording


def manifest(db, recording_id, expected=None):
    chunks = list(db.scalars(select(AudioChunk).where(AudioChunk.recording_id == recording_id)
                            .order_by(AudioChunk.sequence)))
    received = {c.sequence for c in chunks}
    return {"received": sorted(received), "missing": sorted(set(range(expected or 0)) - received),
            "bytes": sum(c.size for c in chunks),
            "chunks": [{"sequence": c.sequence, "sha256": c.sha256, "bytes": c.size} for c in chunks]}


def put_chunk(db, user, recording_id, sequence, checksum, data):
    item = require_recording(db, user, recording_id, write=True, lock=True)
    if item.audio_state in {"purge_pending", "purged"}:
        fail(410, "音频已按保留策略清理")
    if not data or len(data) > get_settings().max_chunk_bytes:
        fail(413, "音频块为空或超过大小上限")
    if hashlib.sha256(data).hexdigest() != checksum:
        fail(422, "音频块校验失败")
    previous = db.scalar(select(AudioChunk).where(
        AudioChunk.recording_id == item.id, AudioChunk.sequence == sequence))
    if previous:
        if previous.sha256 != checksum or previous.size != len(data):
            fail(409, "同序号音频块内容不同")
        return {"sequence": sequence, "bytes": previous.size, "duplicate": True}
    if item.capture_state == "aborted" or item.upload_state == "complete":
        fail(409, "录音已关闭，不能新增音频块")
    if item.expected_chunks is not None and sequence >= item.expected_chunks:
        fail(409, "音频块超出结束清单")
    from sqlalchemy import func
    size = db.scalar(select(func.coalesce(func.sum(AudioChunk.size), 0)).where(AudioChunk.recording_id == item.id))
    if size + len(data) > get_settings().max_audio_bytes:
        fail(413, "录音超过容量上限，请停止录音")
    key = f"recordings/{item.id}/chunks/{sequence:06d}-{checksum}.bin"
    storage().write(key, data)
    db.add(AudioChunk(recording_id=item.id, sequence=sequence, sha256=checksum,
                      size=len(data), storage_key=key))
    db.flush()
    return {"sequence": sequence, "bytes": len(data), "duplicate": False}


def assemble(db, recording_id, destination):
    chunks = list(db.scalars(select(AudioChunk).where(AudioChunk.recording_id == recording_id)
                            .order_by(AudioChunk.sequence)))
    with destination.open("wb") as output:
        for sequence, chunk in enumerate(chunks):
            path = storage().path(chunk.storage_key)
            if chunk.sequence != sequence or path.stat().st_size != chunk.size or sha256_file(path) != chunk.sha256:
                raise ValueError("音频块缺失或校验失败")
            with path.open("rb") as handle:
                for block in iter(lambda: handle.read(1024 * 1024), b""):
                    output.write(block)


def save_asset(db, recording_id, source, duration_ms, compatibility=None):
    checksum = sha256_file(source)
    key = f"recordings/{recording_id}/audio-{checksum}.ogg"
    asset = db.scalar(select(AudioAsset).where(AudioAsset.recording_id == recording_id))
    if asset is not None and asset.sha256 != checksum:
        raise ValueError("已保存音频不能被覆盖")
    # The full recording is bounded to 40 MiB by the upload service.
    storage().write(key, source.read_bytes())
    if compatibility is not None:
        storage().write(key.removesuffix(".ogg") + ".webm", compatibility.read_bytes())
    if asset is None:
        db.add(AudioAsset(recording_id=recording_id, storage_key=key, sha256=checksum,
                          size=source.stat().st_size, duration_ms=duration_ms))


def playback_path(db, recording_id, container="ogg"):
    asset = db.scalar(select(AudioAsset).where(AudioAsset.recording_id == recording_id))
    if asset is None:
        fail(409, "音频正在校验或尚未完成上传")
    key = asset.storage_key if container == "ogg" else asset.storage_key.removesuffix(".ogg") + ".webm"
    path = storage().path(key)
    if not path.exists():
        if container == "webm" and storage().path(asset.storage_key).exists():
            fail(409, "该录音尚无兼容回放文件，请点击“重新转写”生成")
        fail(410, "音频已清理或暂不可用")
    return path
