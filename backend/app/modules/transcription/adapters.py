# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import importlib.metadata
import wave
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings


@dataclass
class ASRResult:
    text: str
    segments: list[dict]
    raw: dict
    model: str
    model_version: str
    is_demo: bool = False


class ASRProvider(Protocol):
    def transcribe(self, audio: Path) -> ASRResult: ...


class ASRServiceError(ValueError):
    """A safe, user-facing provider error without credentials or response bodies."""

    def __init__(self, message: str, *, retryable: bool = True):
        super().__init__(message)
        self.retryable = retryable


class DemoASR:
    def transcribe(self, audio):
        with wave.open(str(audio), "rb") as wav:
            duration = wav.getnframes() / wav.getframerate()
        text = "【演示输出，非实际语音识别】测试患者主诉已记录，请核对真实录音。"
        return ASRResult(text, [{"start": 0.0, "end": duration, "text": text}],
                         {"provider": "demo", "notice": "Synthetic text for integration tests only"},
                         "demo", "1", True)


class QwenASR:
    def __init__(self):
        import torch
        from qwen_asr import Qwen3ASRModel
        config = get_settings()
        dtype = torch.float32 if config.asr_device == "cpu" else torch.bfloat16
        self.model = Qwen3ASRModel.from_pretrained(
            config.asr_model, dtype=dtype, device_map=config.asr_device,
            max_inference_batch_size=1, max_new_tokens=4096,
            forced_aligner=config.asr_aligner,
            forced_aligner_kwargs={"dtype": dtype, "device_map": config.asr_device},
        )

    def transcribe(self, audio):
        config = get_settings()
        slices = []
        segments = []
        texts = []
        # <=240 s per call keeps alignment within the model's 5 minute limit.
        with wave.open(str(audio), "rb") as source:
            rate = source.getframerate()
            slice_frames = rate * config.asr_slice_seconds
            offset = 0
            index = 0
            while frames := source.readframes(slice_frames):
                temporary = audio.parent / f"slice-{index:03d}.wav"
                with wave.open(str(temporary), "wb") as output:
                    output.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                    output.writeframes(frames)
                try:
                    result = self.model.transcribe(audio=str(temporary), language=config.asr_language,
                                                   return_time_stamps=True)[0]
                    timestamps = [{"text": word.text, "start": float(word.start_time),
                                   "end": float(word.end_time)} for word in (result.time_stamps or [])]
                    slices.append({"offset": offset, "language": result.language,
                                   "text": result.text, "time_stamps": timestamps})
                    texts.append(result.text)
                    if timestamps:
                        group = None
                        for word in timestamps:
                            if group is None:
                                group = {"start": offset + word["start"], "end": offset + word["end"], "text": ""}
                            group["text"] += word["text"]
                            group["end"] = offset + word["end"]
                            if group["end"] - group["start"] >= 12 or word["text"].endswith(("。", "！", "？", ".", "!", "?")):
                                segments.append(group)
                                group = None
                        if group:
                            segments.append(group)
                    else:
                        segments.append({"start": offset, "end": offset + len(frames) / (2 * rate),
                                         "text": result.text, "alignment": "slice_only"})
                finally:
                    temporary.unlink(missing_ok=True)
                offset += len(frames) / (2 * rate)
                index += 1
        model_config = getattr(getattr(self.model, "model", None), "config", None)
        revision = getattr(model_config, "_commit_hash", None) or "local/unpinned"
        return ASRResult("".join(texts), segments, {"slices": slices, "aligner": config.asr_aligner},
                         config.asr_model, f"qwen-asr={importlib.metadata.version('qwen-asr')}; checkpoint={revision}")


@lru_cache
def asr_provider() -> ASRProvider:
    provider = get_settings().asr_provider
    if provider == "demo":
        return DemoASR()
    if provider == "qwen_flash":
        from app.modules.transcription.qwen_flash import QwenFlashASR

        return QwenFlashASR()
    return QwenASR()
