"""影像多模态推理客户端（DAMO RADAR 等）。

约定推理服务契约（由部署方实现，见 README/Dockerfile 说明）：
    POST <RADAR_BASE_URL>/analyze   multipart: file=<影像>, kind=<ct|mri|xray>, note=<可选>
    -> 200 {"findings": "...", "impression": "...", "model": "..."}

未配置服务时抛 `ImagingUnavailable`，由上层返回 503 / 降级提示。
"""

from __future__ import annotations

import httpx

from app.core.config import get_settings


class ImagingUnavailable(RuntimeError):
    pass


def configured() -> bool:
    return bool(get_settings().radar_base_url)


def analyze(filename: str, content: bytes, kind: str = "ct", note: str = "") -> dict:
    settings = get_settings()
    if not settings.radar_base_url:
        raise ImagingUnavailable("未配置影像模型服务（RADAR_BASE_URL）")
    url = settings.radar_base_url.rstrip("/") + "/analyze"
    files = {"file": (filename, content, "application/octet-stream")}
    data = {"kind": kind, "note": note, "model": settings.radar_model_name}
    try:
        with httpx.Client(timeout=httpx.Timeout(settings.radar_timeout_seconds, connect=3), trust_env=False) as client:
            response = client.post(url, files=files, data=data)
            response.raise_for_status()
            payload = response.json()
    except httpx.HTTPError as exc:
        raise ImagingUnavailable(f"影像模型服务不可用：{exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError("影像模型返回格式无效")
    return {"findings": str(payload.get("findings", "")).strip(),
            "impression": str(payload.get("impression", "")).strip(),
            "model": str(payload.get("model") or settings.radar_model_name)}
