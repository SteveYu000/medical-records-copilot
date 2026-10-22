# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""影像多模态推理客户端。

与文本模型共用同一 OpenAI 兼容端点（`RADAR_BASE_URL`，缺省取 `TEXT_MODEL_BASE_URL`），
使用同一 API Key（`RADAR_API_KEY`，缺省取 `TEXT_MODEL_API_KEY`）；以 `chat/completions`
的视觉消息（image_url data URL）读取影像，返回「所见/印象」文本。

需把 `RADAR_MODEL_NAME` 指向**支持视觉**的模型，例如 qwen-vl-max、gpt-4o、glm-4v 等；
未配置端点时抛 `ImagingUnavailable`，由上层返回 503 / 降级提示。
"""

from __future__ import annotations

import base64
import mimetypes

import httpx

from app.core.config import get_settings
from app.modules.text_model.adapters import chat_response_text

SYSTEM = ("你是影像科医生，专长神经外科影像片子的解读。请阅读用户上传的医学影像，输出结构化的「影像所见」与「影像印象」。"
          "只描述影像中可见内容，不臆断；不确定处写明不确定。")

MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
        ".bmp": "image/bmp", ".gif": "image/gif"}


class ImagingUnavailable(RuntimeError):
    pass


def _endpoint() -> str:
    settings = get_settings()
    return (settings.radar_base_url or settings.text_model_base_url).rstrip("/")


def configured() -> bool:
    return bool(_endpoint())


def _api_key() -> str:
    settings = get_settings()
    return settings.radar_api_key or settings.text_model_api_key


def analyze(filename: str, content: bytes, kind: str = "ct", note: str = "") -> dict:
    settings = get_settings()
    base = _endpoint()
    if not base:
        raise ImagingUnavailable("未配置影像模型端点（RADAR_BASE_URL / TEXT_MODEL_BASE_URL）")
    model = settings.radar_model_name or settings.text_model_name
    mime = MIME.get("." + (filename.rsplit(".", 1)[-1].lower() if "." in filename else "")) \
        or mimetypes.guess_type(filename)[0] or "image/png"
    data_url = f"data:{mime};base64,{base64.b64encode(content).decode()}"
    prompt = f"检查类型：{kind}。请阅读该影像并输出「影像所见」与「影像印象」。" + (f"\n补充：{note}" if note else "")
    payload = {"model": model, "temperature": 0, "stream": False,
               "messages": [
                   {"role": "system", "content": SYSTEM},
                   {"role": "user", "content": [{"type": "text", "text": prompt},
                                                {"type": "image_url", "image_url": {"url": data_url}}]}]}
    headers = {"Authorization": f"Bearer {_api_key()}"} if _api_key() else {}
    try:
        with httpx.Client(timeout=httpx.Timeout(settings.radar_timeout_seconds, connect=5), trust_env=False) as client:
            response = client.post(base + "/chat/completions", json=payload, headers=headers)
            response.raise_for_status()
            text = chat_response_text(response.json())
    except httpx.HTTPError as exc:
        raise ImagingUnavailable(f"影像模型服务不可用：{exc}") from exc
    return {"findings": text.strip(), "impression": "", "model": model}
