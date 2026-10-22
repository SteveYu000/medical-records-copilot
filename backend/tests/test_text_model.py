# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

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
    answer = {"text": "右上肢肌力3级。", "source_ids": ["fact"]}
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
        assert payload["reasoning"] == {"effort": "none"}
        model_input = json.loads(payload["input"][0]["content"][0]["text"])
        assert "allowed" not in model_input and "sources" in model_input
        if model_input["mode"] == "verify":
            assert model_input["proposed_text"] == answer["text"]
            return httpx.Response(200, json=completed(json.dumps({"supported": True, "evidence": [
                {"source_id": "fact", "quote": answer["text"]}]}, ensure_ascii=False)))
        if not streaming:
            return httpx.Response(200, json=output)
        wire = sse({"type": "response.created", "response": {"status": "in_progress"}})
        wire += sse({"type": "response.output_text.delta", "delta": text[:9]})
        wire += sse({"type": "response.output_text.delta", "delta": text[9:]})
        wire += sse({"type": "response.completed", "response": output})
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=ChunkStream(wire))
    install_transport(monkeypatch, handler)
    assert asyncio.run(adapters.text_provider().generate("continuation", {
        "section_id": "objective", "prefix": "查体：", "suffix": ""},
        [{"id": "fact", "text": answer["text"]}])) == {**answer, "evidence_quotes": [
            {"source_id": "fact", "quote": answer["text"]}]}


@pytest.mark.parametrize("ending", ["truncated", "response.failed", "response.incomplete", "response.refusal.delta", "error"])
def test_partial_or_failed_responses_are_never_displayed(model_config, monkeypatch, ending):
    text = '{"text":"神志清楚。","fact_ids":["fact"]}'
    wire = sse({"type": "response.output_text.delta", "delta": text})
    if ending != "truncated":
        wire += sse({"type": ending, "message": "failure"})
    install_transport(monkeypatch, lambda _: httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=ChunkStream(wire)))
    with pytest.raises(ValueError):
        asyncio.run(adapters.text_provider().generate("continuation", {
            "section_id": "objective", "prefix": "查体：", "suffix": ""}, [{"id": "f", "text": "神志清楚"}]))


def test_legacy_chat_configuration_never_falls_back_from_responses(monkeypatch):
    monkeypatch.setenv("TEXT_MODEL_PROVIDER", "http")
    monkeypatch.setenv("TEXT_MODEL_PROTOCOL", "chat")
    monkeypatch.setenv("TEXT_MODEL_BASE_URL", "http://private-model.test/v1")
    monkeypatch.setenv("TEXT_MODEL_NAME", "deepseek-chat")
    monkeypatch.setenv("TEXT_MODEL_API_KEY", "test-key")
    get_settings.cache_clear()
    try:
        def handler(request):
            pytest.fail("Completion must not use Chat Completions")
        install_transport(monkeypatch, handler)
        with pytest.raises(ValueError):
            asyncio.run(adapters.text_provider().generate("continuation", {
                "section_id": "objective", "prefix": "查体：", "suffix": ""}, []))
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
        task = asyncio.create_task(adapters.text_provider().generate("candidates", {
            "section_id": "objective", "prefix": "神", "suffix": ""}, [{"id": "term"}]))
        await asyncio.wait_for(started.wait(), 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert stream.closed
    asyncio.run(scenario())


@pytest.mark.parametrize("verification", [
    {"supported": False, "evidence": []}, {"supported": 1, "evidence": []},
    {"supported": True, "evidence": [{"source_id": "unrelated", "quote": "双侧瞳孔等大等圆"}]},
    {"supported": True, "evidence": [{"source_id": "foreign", "quote": "右上肢肌力3级"}]},
])
def test_ungrounded_ghost_is_not_displayed_even_with_a_source_id(model_config, monkeypatch, verification):
    modes = []

    def handler(request):
        data = json.loads(json.loads(request.content)["input"][0]["content"][0]["text"])
        modes.append(data["mode"])
        answer = ({"text": "双侧瞳孔等大等圆。", "source_ids": ["unrelated"]}
                  if data["mode"] == "continuation" else verification)
        return httpx.Response(200, json=completed(json.dumps(answer, ensure_ascii=False)))

    install_transport(monkeypatch, handler)
    answer = asyncio.run(adapters.text_provider().generate("continuation", {
        "section_id": "objective", "prefix": "查体：", "suffix": ""},
        [{"id": "unrelated", "text": "右上肢肌力3级"}]))
    assert modes == ["continuation", "verify"]
    assert answer == {"text": "", "source_ids": [], "evidence_quotes": []}


def test_cancel_during_ghost_verification_closes_connection(model_config, monkeypatch):
    async def scenario():
        started = asyncio.Event()

        class VerificationStream(httpx.AsyncByteStream):
            closed = False

            async def __aiter__(self):
                started.set()
                await asyncio.Event().wait()
                yield b""

            async def aclose(self):
                self.closed = True

        stream = VerificationStream()

        def handler(request):
            data = json.loads(json.loads(request.content)["input"][0]["content"][0]["text"])
            if data["mode"] == "continuation":
                return httpx.Response(200, json=completed('{"text":"孔","source_ids":[]}'))
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=stream)

        install_transport(monkeypatch, handler)
        task = asyncio.create_task(adapters.text_provider().generate("continuation", {
            "section_id": "objective", "prefix": "瞳", "suffix": ""}, [{"id": "f", "text": "瞳孔不等大"}]))
        await asyncio.wait_for(started.wait(), 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert stream.closed

    asyncio.run(scenario())


def test_ghost_without_any_sources_is_empty_and_never_guesses_normal_findings(model_config, monkeypatch):
    def forbidden(request):
        pytest.fail("Source-free ghost generation must be skipped")
    install_transport(monkeypatch, forbidden)
    assert asyncio.run(adapters.text_provider().generate("continuation", {
        "section_id": "objective", "prefix": "右额颞顶部术区", "suffix": ""}, [])) == {
        "text": "", "source_ids": [], "evidence_quotes": []}



def test_candidate_parser_yields_only_complete_objects():
    text = json.dumps({"candidates": [
        {"text": "肌力", "replace_tail": "肌", "source_ids": []},
        {"text": "肌张力", "replace_tail": "肌", "source_ids": []},
    ]}, ensure_ascii=False)
    parser = adapters.CandidateParser()
    got = []
    for index in range(0, len(text), 5):
        got.extend(parser.feed(text[index:index + 5]))
    assert got == [
        {"text": "肌力", "replace_tail": "肌", "source_ids": []},
        {"text": "肌张力", "replace_tail": "肌", "source_ids": []},
    ]
    assert parser.count == 2


def test_candidate_parser_handles_escaped_strings_and_nested_braces():
    text = '{"candidates":[{"text":"a\\"}b{","replace_tail":"","source_ids":[]}]}'
    parser = adapters.CandidateParser()
    got = []
    for char in text:
        got.extend(parser.feed(char))
    assert got == [{"text": 'a"}b{', "replace_tail": "", "source_ids": []}]
