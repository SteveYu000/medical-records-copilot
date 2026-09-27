from pathlib import Path
from typing import Protocol

import httpx
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from .config import Settings
from .schemas import ExtractionResult, GeneratedNote


class ProviderNotConfigured(RuntimeError):
    pass


class AsrProvider(Protocol):
    def transcribe(self, path: Path) -> tuple[str, dict]: ...


class ClinicalAiProvider(Protocol):
    model_id: str
    def extract(self, transcript: str) -> ExtractionResult: ...
    def generate(self, events: list[dict]) -> GeneratedNote: ...


class ApiAsrProvider:
    def __init__(self, settings: Settings):
        self.settings = settings

    def transcribe(self, path: Path) -> tuple[str, dict]:
        if not all((self.settings.ai_asr_url, self.settings.ai_asr_api_key, self.settings.ai_asr_model)):
            raise ProviderNotConfigured("语音识别 API 尚未配置")
        headers = {"Authorization": f"Bearer {self.settings.ai_asr_api_key}"}
        with path.open("rb") as audio, httpx.Client(timeout=120) as client:
            response = client.post(
                self.settings.ai_asr_url,
                headers=headers,
                data={"model": self.settings.ai_asr_model},
                files={"file": (path.name, audio, "application/octet-stream")},
            )
            response.raise_for_status()
            payload = response.json()
        text = payload.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("语音识别 API 未返回有效文本")
        return text.strip(), {"provider_request_id": response.headers.get("x-request-id")}


class ApiClinicalAiProvider:
    def __init__(self, settings: Settings):
        if not all((settings.ai_chat_api_key, settings.ai_chat_model)):
            raise ProviderNotConfigured("文本模型 API 尚未配置")
        kwargs = {
            "model": settings.ai_chat_model,
            "api_key": settings.ai_chat_api_key,
            "temperature": 0,
            "timeout": 90,
            "max_retries": 1,
        }
        if settings.ai_chat_base_url:
            kwargs["base_url"] = settings.ai_chat_base_url
        self.llm = ChatOpenAI(**kwargs)
        self.model_id = settings.ai_chat_model

    def extract(self, transcript: str) -> ExtractionResult:
        chain = self.llm.with_structured_output(ExtractionResult, method="json_schema")
        return chain.invoke([
            SystemMessage(content=(
                "从医生口述中抽取临床事件。仅抽取明确出现的患者事实或计划。"
                "source_quote 必须是输入中的连续原文。检查的 ordered 状态需要医嘱系统证据，"
                "所以仅凭口述最多标为 planned。不得补充未提及的事实。"
            )),
            HumanMessage(content=transcript),
        ])

    def generate(self, events: list[dict]) -> GeneratedNote:
        chain = self.llm.with_structured_output(GeneratedNote, method="json_schema")
        return chain.invoke([
            SystemMessage(content=(
                "根据已确认的临床事件写门诊病历草稿。每个句子至少引用一个输入事件 ID。"
                "只写有证据的事实，不推断阴性查体、诊断、检查结果或药物剂量。"
                "内容可能不完整，留给医生核对。"
            )),
            HumanMessage(content=str(events)),
        ])
