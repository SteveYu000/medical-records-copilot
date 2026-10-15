import asyncio
import json

import httpx
import pytest

from app.core.config import get_settings
from app.modules.text_model import adapters


def completed(text):
    return {"id": "resp_test", "object": "response", "status": "completed", "output": [
        {"type": "reasoning", "summary": []},
        {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}]}


def sse(event):
    return f"event: {event['type']}\r\ndata: {json.dumps(event, ensure_ascii=False)}\r\n\r\n"


class ChunkStream(httpx.AsyncByteStream):
    def __init__(self, value):
        self.value = value.encode("utf-8")
        self.closed = False

    async def __aiter__(self):
        # Split inside UTF-8 characters and across SSE frame delimiters.
        for index in range(0, len(self.value), 7):
            yield self.value[index:index + 7]

    async def aclose(self):
        self.closed = True


@pytest.fixture
def model_config(monkeypatch):
    monkeypatch.setenv("TEXT_MODEL_PROVIDER", "http")
    monkeypatch.setenv("TEXT_MODEL_PROTOCOL", "responses")
    monkeypatch.setenv("TEXT_MODEL_BASE_URL", "http://private-model.test/v1")
    monkeypatch.setenv("TEXT_MODEL_NAME", "test-chinese-model")
    monkeypatch.setenv("TEXT_MODEL_API_KEY", "test-key")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def install_transport(monkeypatch, handler):
    original = httpx.AsyncClient
    monkeypatch.setattr(adapters.httpx, "AsyncClient", lambda **kwargs: original(**kwargs, transport=httpx.MockTransport(handler)))


@pytest.mark.parametrize("streaming", [True, False])
def test_responses_wire_format_and_chinese_output(model_config, monkeypatch, streaming):
    answer = {"text": "右上肢肌力3级。", "fact_ids": ["fact"]}
    text = json.dumps(answer, ensure_ascii=False)
    output = completed(text)

    def handler(request):
        assert request.url.path == "/v1/responses"
        assert request.headers["authorization"] == "Bearer test-key"
        payload = json.loads(request.content)
        assert payload["model"] == "test-chinese-model" and payload["store"] is False
        assert payload["stream"] is True and "messages" not in payload
        assert payload["input"][0]["content"][0]["type"] == "input_text"
        assert payload["text"]["format"]["type"] == "json_schema" and payload["text"]["format"]["strict"] is True
        assert "max_output_tokens" in payload and "max_tokens" not in payload
        if not streaming:
            return httpx.Response(200, json=output)
        wire = sse({"type": "response.created", "response": {"status": "in_progress"}})
        wire += sse({"type": "response.output_text.delta", "delta": text[:9]})
        wire += sse({"type": "response.output_text.delta", "delta": text[9:]})
        wire += sse({"type": "response.completed", "response": output})
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=ChunkStream(wire))
    install_transport(monkeypatch, handler)
    assert asyncio.run(adapters.text_provider().generate("continuation", {
        "section_id": "objective", "prefix": "查体：", "suffix": ""}, [answer])) == answer


@pytest.mark.parametrize("ending", ["truncated", "response.failed", "response.incomplete", "response.refusal.delta", "error"])
def test_partial_or_failed_responses_are_never_displayed(model_config, monkeypatch, ending):
    text = '{"text":"神志清楚。","fact_ids":["fact"]}'
    wire = sse({"type": "response.output_text.delta", "delta": text})
    if ending != "truncated":
        wire += sse({"type": ending, "message": "failure"})
    install_transport(monkeypatch, lambda _: httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=ChunkStream(wire)))
    with pytest.raises(ValueError):
        asyncio.run(adapters.text_provider().generate("continuation", {
            "section_id": "objective", "prefix": "查体：", "suffix": ""}, []))


def test_chat_wire_format_for_deepseek(monkeypatch):
    monkeypatch.setenv("TEXT_MODEL_PROVIDER", "http")
    monkeypatch.setenv("TEXT_MODEL_PROTOCOL", "chat")
    monkeypatch.setenv("TEXT_MODEL_BASE_URL", "http://private-model.test/v1")
    monkeypatch.setenv("TEXT_MODEL_NAME", "deepseek-chat")
    monkeypatch.setenv("TEXT_MODEL_API_KEY", "test-key")
    get_settings.cache_clear()
    try:
        answer = {"text": "右上肢肌力3级。", "fact_ids": ["fact"]}

        def handler(request):
            assert request.url.path == "/v1/chat/completions"
            assert request.headers["authorization"] == "Bearer test-key"
            payload = json.loads(request.content)
            assert payload["model"] == "deepseek-chat" and payload["stream"] is False
            assert payload["response_format"] == {"type": "json_object"}
            assert payload["messages"][0]["role"] == "system" and payload["messages"][1]["role"] == "user"
            return httpx.Response(200, json={"choices": [
                {"index": 0, "message": {"role": "assistant", "content": json.dumps(answer, ensure_ascii=False)}}]})
        install_transport(monkeypatch, handler)
        assert asyncio.run(adapters.text_provider().generate("continuation", {
            "section_id": "objective", "prefix": "查体：", "suffix": ""}, [answer])) == answer
    finally:
        get_settings.cache_clear()


def test_cancel_closes_responses_connection(model_config, monkeypatch):
    async def scenario():
        started = asyncio.Event()

        class WaitingStream(httpx.AsyncByteStream):
            closed = False

            async def __aiter__(self):
                yield sse({"type": "response.created", "response": {"status": "in_progress"}}).encode()
                started.set()
                await asyncio.Event().wait()

            async def aclose(self):
                self.closed = True
        stream = WaitingStream()
        install_transport(monkeypatch, lambda _: httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=stream))
        task = asyncio.create_task(adapters.text_provider().generate("ranking", {
            "section_id": "objective", "prefix": "神", "suffix": ""}, [{"id": "term"}]))
        await asyncio.wait_for(started.wait(), 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert stream.closed
    asyncio.run(scenario())

