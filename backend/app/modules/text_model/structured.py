# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Shared structured text-model adapter for extraction and review.

支持两种协议（`TEXT_MODEL_PROTOCOL`）：
- `responses`：OpenAI Responses API（`POST <base>/responses`，json_schema 结构化输出）。
- `chat`：OpenAI Chat Completions 兼容（如 DeepSeek，`POST <base>/chat/completions` + json_object）。

- 未配置 HTTP 文本模型（`TEXT_MODEL_PROVIDER != http`）时抛 `AiUnavailable`，
  调用方据此走透明的规则化降级，保证无模型也能运行。
- 只做结构化 JSON 输出；出错一律抛异常由上层兜底，不写回任何患者文本。
"""

from __future__ import annotations

import json

import httpx

from app.core.config import get_settings
from app.modules.text_model.adapters import chat_response_text, response_text


class AiUnavailable(RuntimeError):
    pass


def available() -> bool:
    return get_settings().text_model_provider == "http"


def _read_stream(response) -> str:
    raw, frame, transport_total, completed = "", [], 0, None
    for line in response.iter_lines():
        transport_total += len(line.encode("utf-8"))
        # Reasoning events are not part of the structured output; cap them
        # separately so a long chain of thought does not masquerade as an
        # oversized JSON answer.
        if transport_total > 4 * 1024 * 1024:
            raise ValueError("model stream too large")
        if line.startswith("data:"):
            frame.append(line[5:].lstrip())
            continue
        if line or not frame:
            continue
        event = json.loads("\n".join(frame))
        frame = []
        if not isinstance(event, dict):
            raise ValueError("invalid model event")
        kind = event.get("type")
        if kind == "response.output_text.delta":
            if not isinstance(event.get("delta"), str):
                raise ValueError("invalid model text delta")
            raw += event["delta"]
            if len(raw.encode("utf-8")) > 131072:
                raise ValueError("model output too large")
        elif kind in {"response.failed", "response.incomplete", "error",
                      "response.refusal.delta", "response.refusal.done"}:
            raise ValueError("model stream failed or refused")
        elif kind == "response.completed":
            completed = response_text(event["response"])
            break
    if completed is None or (raw and raw != completed):
        raise ValueError("incomplete or inconsistent model stream")
    return completed


def _model_timeout(config, connect: float):
    seconds = config.text_model_timeout_seconds
    if not seconds or seconds <= 0:
        return None
    return httpx.Timeout(seconds, connect=connect)


def _responses_structured(config, system: str, text: str, schema: dict, name: str, headers: dict,
                          max_output_tokens: int = 8192) -> str:
    payload = {
        "model": config.text_model_name,
        "stream": True,
        "store": False,
        "max_output_tokens": max_output_tokens,
        "instructions": system,
        "input": [{"role": "user", "content": [{"type": "input_text", "text": text}]}],
        "text": {"format": {"type": "json_schema", "name": name, "strict": True, "schema": schema}},
    }
    with httpx.Client(timeout=_model_timeout(config, 3),
                      trust_env=config.text_model_trust_env) as client:
        with client.stream("POST", config.text_model_base_url.rstrip("/") + "/responses",
                           json=payload, headers=headers) as response:
            response.raise_for_status()
            if "text/event-stream" in response.headers.get("content-type", ""):
                return _read_stream(response)
            data = bytearray()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data) > 131072:
                    raise ValueError("model output too large")
            return response_text(json.loads(data))


def _chat_structured(config, system: str, text: str, schema: dict, headers: dict,
                     max_output_tokens: int = 8192) -> str:
    payload = {
        "model": config.text_model_name,
        "stream": False,
        "temperature": 0,
        "max_tokens": max_output_tokens,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system",
             "content": system + "\n必须只返回符合以下 JSON Schema 的 JSON：\n" + json.dumps(schema, ensure_ascii=False)},
            {"role": "user", "content": text},
        ],
    }
    with httpx.Client(timeout=_model_timeout(config, 5),
                      trust_env=config.text_model_trust_env) as client:
        response = client.post(config.text_model_base_url.rstrip("/") + "/chat/completions",
                               json=payload, headers=headers)
        response.raise_for_status()
        return chat_response_text(response.json())


def structured(system: str, user: str, schema: dict, *, name: str = "reasonableness",
               seed: int | None = None, max_output_tokens: int = 8192,
               timeout_seconds: float | None = None) -> dict:
    """调用文本模型并返回符合 `schema` 的 JSON 对象。"""
    if not available():
        raise AiUnavailable("未配置 HTTP 文本模型")
    config = get_settings()
    if timeout_seconds is not None:
        config = config.model_copy(update={"text_model_timeout_seconds": min(config.text_model_timeout_seconds, timeout_seconds)})
    text = user if seed is None else f"{user}\n\n[score_seed]={seed}"
    headers = {"Authorization": f"Bearer {config.text_model_api_key}"} if config.text_model_api_key else {}
    if config.text_model_protocol == "chat":
        answer = _chat_structured(config, system, text, schema, headers, max_output_tokens)
    else:
        answer = _responses_structured(config, system, text, schema, name, headers, max_output_tokens)
    result = json.loads(answer)
    if not isinstance(result, dict):
        raise ValueError("invalid model JSON")
    return result
