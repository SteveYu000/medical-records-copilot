# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Deterministic image validation and preprocessing.

Medical images are re-encoded before they leave the hospital boundary:
EXIF (including patient metadata) is dropped, oversized images are downscaled,
and unsupported containers are rejected instead of being sent as opaque data URLs.
"""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass

from PIL import Image, ImageOps

from app.modules.imaging.errors import ImagingRejected

# Keep a bound on decompression bombs while allowing high-resolution scans.
Image.MAX_IMAGE_PIXELS = 64_000_000
_ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "BMP", "GIF"}
_DICOM_SUFFIXES = (".dcm", ".dicom", ".nii", ".nii.gz")


@dataclass(frozen=True)
class PreparedImage:
    content: bytes
    sha256: str
    mime: str
    format: str
    original_width: int
    original_height: int
    width: int
    height: int
    original_bytes: int


def _looks_like_dicom(content: bytes, filename: str) -> bool:
    lower = (filename or "").lower()
    if lower.endswith(_DICOM_SUFFIXES):
        return True
    return len(content) > 132 and content[128:132] == b"DICM"


def _flatten_alpha(image: Image.Image) -> Image.Image:
    if image.mode in {"RGBA", "LA"} or "transparency" in image.info:
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return image.convert("RGB")


def prepare(content: bytes, filename: str, *, max_bytes: int, max_dimension: int,
            jpeg_quality: int) -> PreparedImage:
    if not content:
        raise ImagingRejected("影像文件为空")
    if len(content) > max_bytes:
        raise ImagingRejected("影像文件过大")
    if _looks_like_dicom(content, filename):
        raise ImagingRejected("暂不支持 DICOM/NIfTI，请先转换为 CT/MRI 截图（PNG/JPEG）后上传")

    source = None
    try:
        source = Image.open(io.BytesIO(content))
        source.load()
        original_format = source.format or ""
        original_width, original_height = source.size
    except Exception as exc:  # noqa: BLE001 - Pillow exposes many decoder errors
        if source is not None:
            source.close()
        raise ImagingRejected("无法识别为图片，请上传 PNG/JPEG/WebP/BMP 影像") from exc

    if original_format.upper() not in _ALLOWED_FORMATS:
        source.close()
        raise ImagingRejected(f"不支持的影像格式：{original_format or '未知'}")
    if original_width <= 0 or original_height <= 0 or original_width * original_height > 64_000_000:
        source.close()
        raise ImagingRejected("影像尺寸无效或分辨率过高，请压缩后重试")

    try:
        with source:
            source.seek(0)
            image = ImageOps.exif_transpose(source)
            image = _flatten_alpha(image)
            width, height = image.size
            if max(width, height) > max_dimension:
                image.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)
            width, height = image.size

            quality = max(60, min(95, jpeg_quality))
            encoded = b""
            for attempt in range(6):
                buffer = io.BytesIO()
                image.save(buffer, format="JPEG", quality=quality, optimize=True, progressive=True)
                encoded = buffer.getvalue()
                if len(encoded) <= max_bytes:
                    break
                if quality > 55:
                    quality = max(55, quality - 10)
                else:
                    image.thumbnail((max(256, width * 3 // 4), max(256, height * 3 // 4)),
                                    Image.Resampling.LANCZOS)
                    width, height = image.size
            if not encoded or len(encoded) > max_bytes:
                raise ImagingRejected("影像压缩后仍超过大小限制，请降低分辨率后重试")
    except ImagingRejected:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ImagingRejected("影像预处理失败，请更换文件后重试") from exc

    return PreparedImage(
        content=encoded,
        sha256=hashlib.sha256(content).hexdigest(),
        mime="image/jpeg",
        format="JPEG",
        original_width=original_width,
        original_height=original_height,
        width=width,
        height=height,
        original_bytes=len(content),
    )

