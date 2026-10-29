# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""影像多模态推理客户端。



与文本模型共用同一 OpenAI 兼容端点（`RADAR_BASE_URL`，缺省取 `TEXT_MODEL_BASE_URL`），

使用同一 API Key（`RADAR_API_KEY`，缺省取 `TEXT_MODEL_API_KEY`）；以 `chat/completions`

的视觉消息（image_url data URL）读取影像，返回结构化的「所见/印象」。



需把 `RADAR_MODEL_NAME` 指向**支持视觉**的模型，例如 qwen-vl-max、gpt-4o、glm-4v 等。

未配置端点时抛 `ImagingUnavailable`；输入/输出不合法时分别抛 `ImagingRejected` / `ImagingInvalid`。

"""



from __future__ import annotations



import asyncio

import base64

import json

import re

import time



import httpx



from app.core.config import get_settings

from app.modules.imaging.errors import ImagingInvalid, ImagingRejected, ImagingUnavailable

from app.modules.imaging.image import PreparedImage

from app.modules.text_model.adapters import chat_response_text



__all__ = ["ImagingInvalid", "ImagingRejected", "ImagingUnavailable", "analyze", "available",

           "configured", "model_name", "prompt_version"]



PROMPT_VERSION = "imaging-report-v2"

SYSTEM = """你是影像科医生，专长神经外科影像片子的解读。请阅读用户上传的医学影像，输出结构化的「影像所见」与「影像印象」。

只描述影像中可见内容，不臆断；不确定处写明不确定；图像质量不足或不是医学影像时如实说明。

不要给出最终诊断，不要编造未提供的病史、侧别、数值或检查项目。

严格返回指定 JSON 结构。"""



REPORT_SCHEMA = {

    "type": "object",

    "properties": {

        "is_medical_image": {"type": "boolean"},

        "modality": {"type": "string", "enum": ["ct", "mri", "xray", "ultrasound", "other", "unknown"]},

        "body_part": {"type": "string"},

        "laterality": {"type": "string"},

        "findings": {"type": "array", "items": {"type": "string"}},

        "impression": {"type": "string"},

        "measurements": {"type": "array", "items": {"type": "object", "properties": {

            "name": {"type": "string"}, "value": {"type": "number"}, "unit": {"type": "string"}},

            "required": ["name", "value", "unit"], "additionalProperties": False}},

        "uncertainty": {"type": "array", "items": {"type": "string"}},

        "quality": {"type": "string", "enum": ["adequate", "limited", "poor", "unusable"]},

    },

    "required": ["is_medical_image", "modality", "body_part", "laterality", "findings",

                 "impression", "measurements", "uncertainty", "quality"],

    "additionalProperties": False,

}



_RETRY_STATUS = {429, 500, 502, 503, 504}

_SEMAPHORES: dict[int, asyncio.Semaphore] = {}





def _endpoint() -> str:

    settings = get_settings()

    return (settings.radar_base_url or settings.text_model_base_url).rstrip("/")





def model_name() -> str:

    settings = get_settings()

    return settings.radar_model_name or settings.text_model_name





def configured() -> bool:

    settings = get_settings()

    return bool(settings.radar_enabled and _endpoint() and model_name().strip())





def available() -> dict:

    """Non-secret capability flags for /api/config."""

    settings = get_settings()

    return {"available": configured(), "model": model_name() if configured() else "",

            "explicit_vision_model": bool(settings.radar_model_name.strip()),

            "output_format": settings.radar_output_format,

            "max_bytes": settings.radar_max_bytes,

            "max_dimension": settings.radar_max_image_dimension}





def prompt_version() -> str:

    return PROMPT_VERSION





def _api_key() -> str:

    settings = get_settings()

    return settings.radar_api_key or settings.text_model_api_key





def _semaphore() -> asyncio.Semaphore:

    loop = asyncio.get_running_loop()

    limit = max(1, get_settings().radar_max_concurrency)

    key = id(loop)

    current = _SEMAPHORES.get(key)

    if current is None:

        current = asyncio.Semaphore(limit)

        _SEMAPHORES[key] = current

    return current





def _prompt(kind: str, note: str) -> str:

    text = (f"检查类型：{kind or 'unknown'}。请阅读该影像并输出影像所见与影像印象。"

            "严格按 JSON Schema 输出，findings 逐条列出。")

    if note.strip():

        text += f"\n临床补充（仅作参考，不得据此编造影像表现）：\n{note.strip()}"

    return text





def _payload(kind: str, note: str, image: PreparedImage) -> dict:

    settings = get_settings()

    data_url = f"data:{image.mime};base64,{base64.b64encode(image.content).decode()}"

    payload = {

        "model": model_name(),

        "temperature": 0,

        "stream": False,

        "max_tokens": 1200,

        "messages": [

            {"role": "system", "content": SYSTEM + "\n本次 JSON Schema："

             + json.dumps(REPORT_SCHEMA, ensure_ascii=False, separators=(",", ":"))},

            {"role": "user", "content": [

                {"type": "text", "text": _prompt(kind, note)},

                {"type": "image_url", "image_url": {"url": data_url}},

            ]},

        ],

    }

    if settings.radar_output_format == "json_schema":

        payload["response_format"] = {"type": "json_schema", "json_schema": {

            "name": "imaging_report", "strict": True, "schema": REPORT_SCHEMA}}

    elif settings.radar_output_format == "json_object":

        payload["response_format"] = {"type": "json_object"}

    return payload





def _clean_text(value) -> str:

    return re.sub(r"\s+", " ", str(value or "")).strip()





def _clean_list(value) -> list[str]:

    if isinstance(value, str):

        value = re.split(r"[\n；;]+", value)

    if not isinstance(value, list):

        return []

    result = []

    for item in value[:40]:

        text = _clean_text(item)

        if text:

            result.append(text[:500])

    return result





def _heading_split(raw: str) -> tuple[str, str]:

    """Fallback for providers that ignore JSON mode."""

    text = raw.strip()

    impression_match = re.search(r"(?:影像印象|影像诊断|印象)\s*[:：]?", text)

    findings_match = re.search(r"(?:影像所见|影像表现|所见)\s*[:：]?", text)

    findings, impression = text, ""

    if findings_match:

        end = impression_match.start() if impression_match and impression_match.start() > findings_match.end() else len(text)

        findings = text[findings_match.end():end].strip(" ：:；;\n")

    if impression_match:

        impression = text[impression_match.end():].strip(" ：:；;\n")

    return findings, impression





def parse_report(raw: str) -> dict:

    """Parse JSON first; fall back to deterministic heading split; never invent content."""

    if not isinstance(raw, str) or not raw.strip():

        raise ImagingInvalid("影像模型未返回文字结论")

    text = raw.strip()

    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S | re.I)

    candidate = fenced.group(1).strip() if fenced else text

    start, end = candidate.find("{"), candidate.rfind("}")

    if start >= 0 and end > start:

        try:

            data = json.loads(candidate[start:end + 1])

        except ValueError:

            data = None

        if isinstance(data, dict):

            if data.get("is_medical_image") is False:

                raise ImagingRejected("该文件未被识别为医学影像，请确认后重新上传")

            findings = _clean_list(data.get("findings"))

            impression = _clean_text(data.get("impression"))[:2000]

            quality = _clean_text(data.get("quality")) or "limited"

            if not findings and not impression:

                raise ImagingInvalid("影像模型未返回有效所见或印象")

            uncertainty = _clean_list(data.get("uncertainty"))

            measurements = data.get("measurements")

            if not isinstance(measurements, list):

                measurements = []

            return {

                "findings": "\n".join(findings)[:8000],

                "impression": impression,

                "modality": _clean_text(data.get("modality"))[:32],

                "body_part": _clean_text(data.get("body_part"))[:64],

                "laterality": _clean_text(data.get("laterality"))[:32],

                "measurements": measurements[:20],

                "uncertainty": uncertainty,

                "quality": quality[:24],

                "degraded": quality in {"poor", "unusable"} or not (findings or impression),

            }

    findings, impression = _heading_split(text)

    findings, impression = findings[:8000], impression[:2000]

    if not findings and not impression:

        raise ImagingInvalid("影像模型未返回有效所见或印象")

    return {"findings": findings, "impression": impression, "modality": "",

            "body_part": "", "laterality": "", "measurements": [], "uncertainty": [],

            "quality": "limited", "degraded": False}





async def analyze(image: PreparedImage, kind: str = "ct", note: str = "") -> dict:

    settings = get_settings()

    if not configured():

        raise ImagingUnavailable("未配置影像模型端点（RADAR_BASE_URL / TEXT_MODEL_BASE_URL，或模型名为空）")

    payload = _payload(kind, note, image)

    headers = {"Authorization": f"Bearer {_api_key()}"} if _api_key() else {}

    timeout = httpx.Timeout(settings.radar_timeout_seconds, connect=5)

    started = time.monotonic()

    async with _semaphore():

        async with httpx.AsyncClient(timeout=timeout, trust_env=settings.radar_trust_env,

                                     limits=httpx.Limits(max_connections=settings.radar_max_concurrency * 2,

                                                         max_keepalive_connections=settings.radar_max_concurrency)) as http:

            for attempt in range(settings.radar_retry_attempts + 1):

                try:

                    response = await http.post(_endpoint() + "/chat/completions",

                                               json=payload, headers=headers)

                    response.raise_for_status()

                    break

                except httpx.HTTPStatusError as exc:

                    status = exc.response.status_code

                    body = exc.response.text[:300]

                    if status in _RETRY_STATUS and attempt < settings.radar_retry_attempts:

                        await asyncio.sleep(0.5 * (2 ** attempt))

                        continue

                    if status == 413:

                        raise ImagingRejected("影像文件超过模型服务限制，请降低分辨率后重试") from exc

                    if status in {400, 422}:

                        raise ImagingInvalid(f"影像模型拒绝了请求（{status}）：{body}") from exc

                    if status in {401, 403}:

                        raise ImagingUnavailable("影像模型鉴权失败，请检查 RADAR_API_KEY") from exc

                    if status == 429:

                        raise ImagingUnavailable("影像模型限流，请稍后重试") from exc

                    raise ImagingUnavailable(f"影像模型服务不可用（{status}）：{body}") from exc

                except httpx.TimeoutException as exc:

                    raise ImagingUnavailable("影像模型超时，请稍后重试或缩小影像") from exc

                except httpx.HTTPError as exc:

                    if attempt < settings.radar_retry_attempts:

                        await asyncio.sleep(0.5 * (2 ** attempt))

                        continue

                    raise ImagingUnavailable(f"影像模型服务不可用：{exc}") from exc



    latency_ms = int((time.monotonic() - started) * 1000)

    try:

        raw = chat_response_text(response.json())

        report = parse_report(raw)

    except ImagingInvalid:

        raise

    except ImagingRejected:

        raise

    except ValueError as exc:

        raise ImagingInvalid(f"影像模型返回内容无法解析：{exc}") from exc

    except Exception as exc:  # noqa: BLE001 - JSON decoder/provider shape

        raise ImagingInvalid(f"影像模型返回内容无法解析：{exc}") from exc

    request_id = (response.headers.get("x-request-id") or response.headers.get("request-id")

                  or (response.json().get("id") if isinstance(response.json(), dict) else "") or "")

    return {

        **report,

        "model": model_name(),

        "prompt_version": PROMPT_VERSION,

        "request_id": str(request_id)[:120],

        "latency_ms": latency_ms,

        "raw_output": raw[:20000],

    }

