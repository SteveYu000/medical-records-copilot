# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import hashlib
import os
import subprocess

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core import db as db_module
from app.core.config import get_settings
from app.core.db import Base, all_models, make_engine
from app.modules.transcription.adapters import asr_provider


@pytest.fixture
def environment(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path / "audio"))
    monkeypatch.setenv("ASR_PROVIDER", "demo")
    monkeypatch.setenv("TASK_MODE", "local")
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    monkeypatch.setenv("TEXT_MODEL_PROVIDER", "disabled")
    # Keep tests independent from a developer's local RAG service; individual
    # tests that need retrieval monkeypatch knowledge.search/search_many.
    monkeypatch.setenv("PDF_RETRIEVAL_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("COMPLETION_CORPUS_ENABLED", "false")
    monkeypatch.setenv("DOCUMENT_NORMALIZATION_ENABLED", "true")
    monkeypatch.setenv("DOCUMENT_NORMALIZATION_WEB_ENABLED", "false")
    get_settings.cache_clear()
    asr_provider.cache_clear()
    all_models()
    engine = make_engine(get_settings().database_url)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(db_module, "session_factory", lambda: factory)
    # Modules import the function object; their cached factory must use the same isolated URL.
    from app.modules.audio import router as audio_router
    from app.modules.transcription import worker
    monkeypatch.setattr(audio_router, "session_factory", lambda: factory)
    monkeypatch.setattr(worker, "session_factory", lambda: factory)
    import app.cli
    from app.cli import seed_demo
    monkeypatch.setattr(app.cli, "session_factory", lambda: factory)
    seed_demo()
    yield factory
    engine.dispose()
    get_settings.cache_clear()
    asr_provider.cache_clear()


@pytest.fixture
def client(environment):
    from app.main import app
    with TestClient(app) as connection:
        result = connection.post("/api/auth/login", json={"username": "doctor", "password": "demo-change-me"})
        assert result.status_code == 200, result.text
        yield connection


@pytest.fixture(scope="session")
def opus_audio(tmp_path_factory):
    folder = tmp_path_factory.mktemp("opus")
    path = folder / "sample.ogg"
    try:
        subprocess.run([os.environ.get("FFMPEG_BIN", "ffmpeg"), "-nostdin", "-v", "error",
                        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1",
                        "-ac", "1", "-c:a", "libopus", "-b:a", "64k", "-vbr", "off",
                        "-application", "voip", "-y", str(path)], check=True, capture_output=True)
    except FileNotFoundError:
        pytest.skip("ffmpeg unavailable")
    return path.read_bytes()


def start_segment(client):
    encounter = client.get("/api/encounters").json()["items"][0]
    round_result = client.post("/api/rounds", json={"encounter_id": encounter["id"], "client_key": "test-round"})
    assert round_result.status_code == 201, round_result.text
    recording_result = client.post("/api/recordings", json={"round_id": round_result.json()["id"], "client_key": "test-rec"})
    assert recording_result.status_code == 201, recording_result.text
    return recording_result.json()


def put(client, recording_id, sequence, data):
    return client.put(f"/api/recordings/{recording_id}/chunks/{sequence}", content=data,
                      headers={"X-Content-SHA256": hashlib.sha256(data).hexdigest()})


def commit(client, recording_id, data):
    assert put(client, recording_id, 0, data).status_code == 200
    stopped = client.post(f"/api/recordings/{recording_id}/stop", json={"expected_chunks": 1, "duration_ms": 1000})
    assert stopped.status_code == 200, stopped.text
    completed = client.post(f"/api/recordings/{recording_id}/complete")
    assert completed.status_code == 200, completed.text
    return client.get(f"/api/recordings/{recording_id}/jobs").json()[0]
