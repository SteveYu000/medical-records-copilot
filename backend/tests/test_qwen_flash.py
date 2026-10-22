# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import base64
import io
import json
import wave

import httpx
import pytest

from app.core.config import Settings, get_settings
from app.modules.transcription import qwen_flash
from app.modules.transcription.adapters import ASRServiceError, asr_provider
from app.modules.transcription.worker import run_job
from tests.conftest import commit, start_segment


def enable_flash(monkeypatch):
    for key, value in {
        "ASR_PROVIDER": "qwen_flash", "ASR_MODEL": "qwen3-asr-flash",
        "ASR_API_BASE_URL": "https://asr.test/compatible-mode/v1", "ASR_API_KEY": "test-asr-secret",
        "DASHSCOPE_API_KEY": "", "ASR_LANGUAGE": "auto", "ASR_API_SLICE_SECONDS": "1",
        "ASR_API_TIMEOUT_SECONDS": "5", "ASR_API_ENABLE_ITN": "false",
    }.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    asr_provider.cache_clear()


@pytest.fixture
def flash_config(monkeypatch):
    enable_flash(monkeypatch)
    yield
    get_settings.cache_clear()
    asr_provider.cache_clear()


def completion(text="患者诉头痛较前减轻。", **changes):
    return {"id": "chatcmpl_test", "model": "qwen3-asr-flash-2026-02-10", "object": "chat.completion",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text,
            "annotations": [{"type": "audio_info", "language": "zh"}]}}], "usage": {"seconds": 1}, **changes}


def install_transport(monkeypatch, handler):
    original = httpx.Client
    monkeypatch.setattr(qwen_flash.httpx, "Client", lambda **kwargs: original(**kwargs, transport=httpx.MockTransport(handler)))


def wav_file(tmp_path, seconds=2.5):
    path = tmp_path / "查房录音 with spaces.wav"
    with wave.open(str(path), "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(b"\0\0" * round(16000 * seconds))
    return path


def test_chunked_api_contract_and_absolute_playback_offsets(flash_config, monkeypatch, tmp_path):
    calls = []

    def handler(request):
        assert request.url == "https://asr.test/compatible-mode/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer test-asr-secret"
        payload = json.loads(request.content)
        assert payload["model"] == "qwen3-asr-flash" and payload["stream"] is False
        assert payload["asr_options"] == {"enable_itn": False}
        assert len(payload["messages"]) == 1 and payload["messages"][0]["role"] == "user"
        content = payload["messages"][0]["content"][0]
        assert content["type"] == "input_audio"
        prefix, data = content["input_audio"]["data"].split(",", 1)
        assert prefix == "data:audio/wav;base64"
        with wave.open(io.BytesIO(base64.b64decode(data)), "rb") as chunk:
            assert (chunk.getnchannels(), chunk.getsampwidth(), chunk.getframerate()) == (1, 2, 16000)
            calls.append(chunk.getnframes() / 16000)
        return httpx.Response(200, json=completion(["第一段。", "第二段。", ""][len(calls) - 1]))

    install_transport(monkeypatch, handler)
    provider = asr_provider()
    assert isinstance(provider, qwen_flash.QwenFlashASR) and provider is asr_provider()
    result = provider.transcribe(wav_file(tmp_path))
    assert calls == [1, 1, .5]
    assert result.text == "第一段。\n第二段。" and result.is_demo is False
    assert result.segments == [{"start": 0., "end": 1., "text": "第一段。", "alignment": "slice_only"},
                               {"start": 1., "end": 2., "text": "第二段。", "alignment": "slice_only"}]
    assert result.model == "qwen3-asr-flash" and "2026-02-10" in result.model_version
    raw = json.dumps(result.raw)
    assert "test-asr-secret" not in raw and "base64" not in raw
    assert len(result.raw["slices"]) == 3 and result.raw["slices"][-1]["end"] == 2.5


def test_maximum_chunk_stays_below_api_encoded_size_limit(flash_config, monkeypatch, tmp_path):
    monkeypatch.setenv("ASR_API_SLICE_SECONDS", "180")
    get_settings.cache_clear()
    sizes = []

    def handler(request):
        data = json.loads(request.content)["messages"][0]["content"][0]["input_audio"]["data"]
        sizes.append(len(data))
        return httpx.Response(200, json=completion())

    install_transport(monkeypatch, handler)
    result = asr_provider().transcribe(wav_file(tmp_path, 180.25))
    assert len(sizes) == 2 and max(sizes) < 10_000_000
    assert result.segments[-1]["start"] == 180 and result.segments[-1]["end"] == 180.25


@pytest.mark.parametrize("language,expected", [("auto", None), ("Chinese", "zh"), ("zh", "zh"), ("粤语", "yue")])
def test_language_and_dashscope_key_fallback(flash_config, monkeypatch, tmp_path, language, expected):
    monkeypatch.setenv("ASR_API_KEY", "   ")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "fallback-secret")
    monkeypatch.setenv("ASR_LANGUAGE", language)
    get_settings.cache_clear()

    def handler(request):
        assert request.headers["authorization"] == "Bearer fallback-secret"
        assert json.loads(request.content)["asr_options"].get("language") == expected
        return httpx.Response(200, json=completion())

    install_transport(monkeypatch, handler)
    assert asr_provider().transcribe(wav_file(tmp_path, .25)).text
    assert "fallback-secret" not in repr(get_settings())


@pytest.mark.parametrize("status,retryable", [(400, False), (401, False), (403, False), (404, False),
                                              (413, False), (429, True), (503, True), (302, False)])
def test_api_errors_do_not_leak_keys_or_server_bodies(flash_config, monkeypatch, tmp_path, status, retryable):
    install_transport(monkeypatch, lambda request: httpx.Response(status, json={"error": "test-asr-secret private audio"}))
    with pytest.raises(ASRServiceError) as caught:
        asr_provider().transcribe(wav_file(tmp_path, .25))
    assert caught.value.retryable is retryable
    assert "test-asr-secret" not in str(caught.value) and "private audio" not in str(caught.value)


@pytest.mark.parametrize("answer", [completion(choices=[]), completion(choices=[{"finish_reason": "length"}]),
                                   completion(choices=[{"finish_reason": "stop", "message": {"content": None}}]),
                                   {"error": "private audio"}])
def test_invalid_or_partial_output_is_not_accepted(flash_config, monkeypatch, tmp_path, answer):
    install_transport(monkeypatch, lambda request: httpx.Response(200, json=answer))
    with pytest.raises(ASRServiceError):
        asr_provider().transcribe(wav_file(tmp_path, .25))


def test_timeout_is_a_safe_retryable_failure(flash_config, monkeypatch, tmp_path):
    def timeout(request):
        raise httpx.ReadTimeout("private test-asr-secret", request=request)

    install_transport(monkeypatch, timeout)
    with pytest.raises(ASRServiceError, match="超时") as caught:
        asr_provider().transcribe(wav_file(tmp_path, .25))
    assert caught.value.retryable and "secret" not in str(caught.value)


def test_invalid_json_is_a_safe_retryable_failure(flash_config, monkeypatch, tmp_path):
    install_transport(monkeypatch, lambda request: httpx.Response(200, text="not json"))
    with pytest.raises(ASRServiceError, match="JSON"):
        asr_provider().transcribe(wav_file(tmp_path, .25))


@pytest.mark.parametrize("name,value", [("asr_api_slice_seconds", 0), ("asr_api_slice_seconds", 181),
                                      ("asr_api_timeout_seconds", 4), ("asr_api_timeout_seconds", 601),
                                      ("asr_api_base_url", "file:///tmp/audio"),
                                      ("asr_api_base_url", "https://key:secret@asr.test/v1")])
def test_api_configuration_bounds(name, value):
    with pytest.raises(ValueError):
        Settings(_env_file=None, asr_provider="qwen_flash", asr_model="qwen3-asr-flash", **{name: value})


def test_real_opus_upload_api_transcription_playback_and_immutable_versions(client, environment, opus_audio, monkeypatch):
    recording = start_segment(client)
    job = commit(client, recording["id"], opus_audio)
    enable_flash(monkeypatch)
    responses = iter([completion("患者诉头痛较前减轻。"), completion("第二次识别结果。")])
    install_transport(monkeypatch, lambda request: httpx.Response(200, json=next(responses)))
    assert run_job(job["id"])
    prefix = f"/api/recordings/{recording['id']}"
    original = client.get(prefix + "/transcripts").json()[0]
    assert original["text"] == "患者诉头痛较前减轻。" and original["is_demo"] is False
    assert original["model"] == "qwen3-asr-flash" and original["segments"][0]["alignment"] == "slice_only"
    assert client.get(f"/api/transcripts/{original['id']}/review").json()["text"] == original["text"]
    assert client.get(prefix).json()["audio_state"] == "ready"
    playback = client.get(prefix + "/audio", headers={"Range": "bytes=0-99"})
    assert playback.status_code == 206 and playback.content == opus_audio[:100]
    assert client.get(prefix + "/audio?container=webm").status_code == 200
    second = client.post(prefix + "/transcribe").json()
    assert second["generation"] == 2 and run_job(second["id"])
    versions = client.get(prefix + "/transcripts").json()
    assert len(versions) == 2 and versions[0]["text"] == "第二次识别结果。" and versions[1]["text"] == original["text"]
    public = client.get("/api/config").json()
    assert public["asr_model"] == "qwen3-asr-flash" and public["asr_api_configured"] is True
    assert "test-asr-secret" not in json.dumps(public)


@pytest.mark.parametrize("failure,expected", [("key", "failed"), (401, "failed"), (503, "queued")])
def test_failed_api_keeps_playback_without_demo_fallback(client, environment, opus_audio, monkeypatch, failure, expected):
    recording = start_segment(client)
    job = commit(client, recording["id"], opus_audio)
    enable_flash(monkeypatch)
    if failure == "key":
        monkeypatch.setenv("ASR_API_KEY", "")
        get_settings.cache_clear()
    else:
        install_transport(monkeypatch, lambda request: httpx.Response(failure, json={"error": "test-asr-secret"}))
    assert not run_job(job["id"])
    prefix = f"/api/recordings/{recording['id']}"
    failed = client.get(prefix + "/jobs").json()[0]
    assert failed["status"] == expected and failed["attempts"] == 1
    assert "test-asr-secret" not in failed["error"]
    assert client.get(prefix + "/transcripts").json() == []
    assert client.get(prefix).json()["audio_state"] == "ready"
    assert client.get(prefix + "/audio").status_code == 200
