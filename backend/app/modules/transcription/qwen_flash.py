# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Qwen3-ASR-Flash over the documented DashScope OpenAI-compatible audio API."""

import base64
import io
import json
import wave
from pathlib import Path

import httpx

from app.core.config import get_settings
from app.modules.transcription.adapters import ASRResult, ASRServiceError

MAX_RESPONSE_BYTES = 1024 * 1024
LANGUAGES = {
    "zh", "yue", "en", "ja", "de", "ko", "ru", "fr", "pt", "ar", "it", "es", "hi", "id",
    "th", "tr", "uk", "vi", "cs", "da", "fil", "fi", "is", "ms", "no", "pl", "sv",
}
LANGUAGE_ALIASES = {"chinese": "zh", "中文": "zh", "english": "en", "cantonese": "yue", "粤语": "yue"}


class QwenFlashASR:
    def __init__(self):
        self.config = get_settings()
        self.key = self.config.asr_api_key.strip() or self.config.dashscope_api_key.strip()
        if not self.key:
            raise ASRServiceError("尚未配置语音识别 API Key：请在 backend/.env 设置 ASR_API_KEY 或 DASHSCOPE_API_KEY，并重启 Worker", retryable=False)
        language = self.config.asr_language.strip().lower()
        self.language = LANGUAGE_ALIASES.get(language, language)
        if self.language in {"", "auto"}:
            self.language = ""
        elif self.language not in LANGUAGES:
            raise ASRServiceError("ASR_LANGUAGE 无效：自动识别用 auto，中文用 zh，粤语用 yue", retryable=False)

    def transcribe(self, audio: Path) -> ASRResult:
        config = self.config
        texts, segments, slices, models = [], [], [], set()
        timeout = httpx.Timeout(config.asr_api_timeout_seconds, connect=min(10, config.asr_api_timeout_seconds))
        try:
            with wave.open(str(audio), "rb") as source, httpx.Client(timeout=timeout, follow_redirects=False) as client:
                if source.getnchannels() != 1 or source.getsampwidth() != 2 or source.getcomptype() != "NONE":
                    raise ASRServiceError("语音 API 输入必须为单声道 16 bit PCM WAV", retryable=False)
                rate, total_frames = source.getframerate(), source.getnframes()
                if rate != 16000 or not total_frames:
                    raise ASRServiceError("语音 API 输入必须为非空的 16 kHz WAV", retryable=False)
                offset_frames = 0
                while frames := source.readframes(rate * config.asr_api_slice_seconds):
                    if len(frames) % 2:
                        raise ASRServiceError("音频数据不完整，请重新提交录音", retryable=False)
                    buffer = io.BytesIO()
                    with wave.open(buffer, "wb") as chunk:
                        chunk.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                        chunk.writeframes(frames)
                    data_url = "data:audio/wav;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
                    options = {"enable_itn": config.asr_api_enable_itn}
                    if self.language:
                        options["language"] = self.language
                    payload = {
                        "model": config.asr_model,
                        "messages": [{"role": "user", "content": [{"type": "input_audio", "input_audio": {"data": data_url}}]}],
                        "stream": False,
                        "asr_options": options,
                    }
                    result = self._request(client, payload)
                    text = self._text(result)
                    start, end = offset_frames / rate, (offset_frames + len(frames) // 2) / rate
                    if text:
                        texts.append(text)
                        segments.append({"start": start, "end": end, "text": text, "alignment": "slice_only"})
                    # Only responses are retained; no API keys, input audio or data URLs are persisted.
                    slices.append({"start": start, "end": end, "response": result})
                    returned_model = result.get("model")
                    if isinstance(returned_model, str) and returned_model:
                        models.add(returned_model)
                    offset_frames += len(frames) // 2
                if offset_frames != total_frames:
                    raise ASRServiceError("音频数据不完整，请重新提交录音", retryable=False)
        except (wave.Error, EOFError) as error:
            raise ASRServiceError("音频 WAV 格式无效，请检查录音文件", retryable=False) from error
        model = ",".join(sorted(models)) or config.asr_model
        return ASRResult("\n".join(texts), segments,
                         {"provider": "qwen_flash", "protocol": "chat.completions", "alignment": "slice_only", "slices": slices},
                         config.asr_model, "api:" + model)

    def _request(self, client: httpx.Client, payload: dict) -> dict:
        try:
            with client.stream("POST", self.config.asr_api_base_url.rstrip("/") + "/chat/completions",
                               headers={"Authorization": "Bearer " + self.key}, json=payload) as response:
                status = response.status_code
                if status != 200:
                    messages = {
                        401: "语音 API 鉴权失败，请检查 ASR_API_KEY 是否有效且属于北京地域（或所配置的服务地域）",
                        403: "语音 API 无调用权限，请检查模型开通、额度与 API Key 权限",
                        404: "语音 API 地址或模型不存在，请检查 ASR_API_BASE_URL 与 ASR_MODEL",
                        413: "语音 API 输入过大，请减小 ASR_API_SLICE_SECONDS",
                        429: "语音 API 请求限流或额度不足，任务将按重试策略处理",
                    }
                    raise ASRServiceError(messages.get(status, f"语音 API 请求失败（HTTP {status}），请检查服务与模型配置"),
                                          retryable=status in {408, 425, 429} or status >= 500)
                chunks, size = [], 0
                for block in response.iter_bytes():
                    size += len(block)
                    if size > MAX_RESPONSE_BYTES:
                        raise ASRServiceError("语音 API 返回结果过大，请检查服务配置")
                    chunks.append(block)
            result = json.loads(b"".join(chunks))
            if not isinstance(result, dict):
                raise ASRServiceError("语音 API 返回格式无效，请检查接口兼容性")
            return result
        except httpx.TimeoutException as error:
            raise ASRServiceError("语音 API 请求超时，任务将自动重试；请检查网络或 ASR_API_TIMEOUT_SECONDS") from error
        except httpx.RequestError as error:
            raise ASRServiceError("无法连接语音 API，任务将自动重试；请检查网络与 ASR_API_BASE_URL") from error
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise ASRServiceError("语音 API 未返回有效 JSON，请检查接口兼容性") from error

    @staticmethod
    def _text(result: dict) -> str:
        choices = result.get("choices")
        if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
            raise ASRServiceError("语音 API 未返回唯一识别结果，请检查接口兼容性")
        choice = choices[0]
        if choice.get("finish_reason") != "stop":
            raise ASRServiceError("语音 API 识别未完整结束，未保存截断文本；请重试或减小 ASR_API_SLICE_SECONDS")
        message = choice.get("message")
        if not isinstance(message, dict) or message.get("refusal"):
            raise ASRServiceError("语音 API 未返回可用的识别内容", retryable=False)
        content = message.get("content")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list) and all(isinstance(part, dict) and isinstance(part.get("text"), str) for part in content):
            return "".join(part["text"] for part in content).strip()
        raise ASRServiceError("语音 API 识别文本格式无效，请检查接口兼容性")
