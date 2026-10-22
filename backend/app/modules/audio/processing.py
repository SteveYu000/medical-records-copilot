# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import struct
import subprocess
import wave

from app.core.config import get_settings


def _crc_table():
    table = []
    for index in range(256):
        crc = index << 24
        for _ in range(8):
            crc = ((crc << 1) ^ (0x04C11DB7 if crc & 0x80000000 else 0)) & 0xFFFFFFFF
        table.append(crc)
    return table


CRC_TABLE = _crc_table()


def ogg_crc(data: bytes):
    crc = 0
    for value in data:
        crc = ((crc << 8) & 0xFFFFFFFF) ^ CRC_TABLE[((crc >> 24) ^ value) & 255]
    return crc


def validate_ogg(path):
    """Reject truncated streams, missing pages, multiple tracks, and missing EOS.

    Returns the Opus channel count so callers do not need ffprobe just to
    validate a mono recording.
    """
    serial = None
    count = 0
    ended = False
    channels = None
    with path.open("rb") as handle:
        while header := handle.read(27):
            if ended or len(header) != 27 or header[:5] != b"OggS\x00":
                raise ValueError("Ogg 音频头损坏或包含多个流")
            flags = header[5]
            page_serial, sequence, checksum = struct.unpack_from("<III", header, 14)
            lacing = handle.read(header[26])
            payload = handle.read(sum(lacing))
            page = bytearray(header + lacing + payload)
            page[22:26] = b"\x00" * 4
            if len(lacing) != header[26] or len(payload) != sum(lacing) or ogg_crc(page) != checksum:
                raise ValueError("Ogg 音频页校验失败")
            if sequence != count or (serial is not None and serial != page_serial):
                raise ValueError("Ogg 音频页缺失或顺序错误")
            if count == 0 and (not flags & 2 or not payload.startswith(b"OpusHead")):
                raise ValueError("只接受完整的 Ogg/Opus 音频")
            if count == 0:
                channels = payload[9] if len(payload) >= 10 else None
            serial, ended = page_serial, bool(flags & 4)
            count += 1
    if count < 3 or not ended:
        raise ValueError("音频缺少结束页，请恢复上传或重新录音")
    return channels


def run_media(arguments, timeout=300):
    result = subprocess.run(arguments, capture_output=True, timeout=timeout, check=False)
    if result.returncode:
        # Do not expose local paths or media contents through error responses.
        raise ValueError("音频解码失败")
    return result


def remux_for_playback(source, destination):
    """Keep the verified Opus packets; only change their playback container."""
    config = get_settings()
    run_media([config.ffmpeg_bin, "-nostdin", "-v", "error", "-xerror", "-i", str(source),
               "-map", "0:a:0", "-map_metadata", "-1", "-c:a", "copy", "-f", "webm", "-y", str(destination)])


def decode_and_validate(source, destination, declared_ms):
    config = get_settings()
    channels = validate_ogg(source)
    if channels != 1:
        raise ValueError("音频必须是单声道 Opus")
    run_media([config.ffmpeg_bin, "-nostdin", "-v", "error", "-xerror", "-i", str(source),
               "-map", "0:a:0", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", "-y", str(destination)])
    with wave.open(str(destination), "rb") as decoded:
        duration_ms = round(decoded.getnframes() * 1000 / decoded.getframerate())
    if duration_ms <= 0 or duration_ms > config.max_recording_seconds * 1000 + 40:
        raise ValueError("音频时长无效或超过 60 分钟")
    if abs(duration_ms - declared_ms) > 2000:
        raise ValueError("音频时长与采集清单不一致")
    return duration_ms
