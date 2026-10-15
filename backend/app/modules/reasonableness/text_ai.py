"""结构化文本模型调用（OpenAI Responses 兼容），供 S1/S2/S4/S5 使用。

- 未配置 HTTP 文本模型（`TEXT_MODEL_PROVIDER != http`）时抛 `AiUnavailable`，
  调用方据此走透明的规则化降级，保证无模型也能运行。
- 只做 JSON Schema 结构化输出；出错一律抛异常由上层兜底，不写回任何患者文本。
"""

from __future__ import annotations

import json

import httpx

from app.core.config import get_settings
from app.modules.text_model.adapters import response_text


class AiUnavailable(RuntimeError):
    pass


def available() -> bool:
    return get_settings().text_model_provider == "http"


def _endpoint() -> str:
    return get_settings().text_model_base_url.rstrip("/") + "/responses"


def _read_stream(response) -> str:
    raw, frame, total, completed = "", [], 0, None
    for line in response.iter_lines():
        total += len(line.encode("utf-8"))
        if total > 131072:
            raise ValueError("model output too large")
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
        elif kind in {"response.failed", "response.incomplete", "error",
                      "response.refusal.delta", "response.refusal.done"}:
            raise ValueError("model stream failed or refused")
        elif kind == "response.completed":
            completed = response_text(event["response"])
            break
    if completed is None or (raw and raw != completed):
        raise ValueError("incomplete or inconsistent model stream")
    return completed


def structured(system: str, user: str, schema: dict, *, name: str = "reasonableness", seed: int | None = None) -> dict:
    """调用文本模型并返回符合 `schema` 的 JSON 对象。"""
    if not available():
        raise AiUnavailable("未配置 HTTP 文本模型")
    config = get_settings()
    text = user if seed is None else f"{user}\n\n[score_seed]={seed}"
    payload = {
        "model": config.text_model_name,
        "stream": True,
        "store": False,
        "max_output_tokens": 2048,
        "instructions": system,
        "input": [{"role": "user", "content": [{"type": "input_text", "text": text}]}],
        "text": {"format": {"type": "json_schema", "name": name, "strict": True, "schema": schema}},
    }
    headers = {"Authorization": f"Bearer {config.text_model_api_key}"} if config.text_model_api_key else {}
    with httpx.Client(timeout=httpx.Timeout(config.text_model_timeout_seconds, connect=3), trust_env=False) as client:
        with client.stream("POST", _endpoint(), json=payload, headers=headers) as response:
            response.raise_for_status()
            if "text/event-stream" in response.headers.get("content-type", ""):
                answer = _read_stream(response)
            else:
                data = bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > 131072:
                        raise ValueError("model output too large")
                answer = response_text(json.loads(data))
    result = json.loads(answer)
    if not isinstance(result, dict):
        raise ValueError("invalid model JSON")
    return result
