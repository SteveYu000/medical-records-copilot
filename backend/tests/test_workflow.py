# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import hashlib
import time

from sqlalchemy import select

from app.modules.identity.models import LoginSession
from app.modules.recordings.models import Recording
from app.modules.transcription.models import Transcript, TranscriptionJob
from app.modules.transcription.service import claim
from app.modules.transcription.worker import run_job
from tests.conftest import commit, put, start_segment


def test_scope_and_audio_permissions(client, opus_audio):
    assert client.get("/api/encounters").json()["total"] == 3
    recording = start_segment(client)
    commit(client, recording["id"], opus_audio)
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get(f"/api/recordings/{recording['id']}/audio").status_code == 401
    assert client.get(f"/api/recordings/{recording['id']}/audio?container=webm").status_code == 401
    assert client.post("/api/auth/login", json={"username": "other", "password": "demo-change-me"}).status_code == 200
    assert client.get("/api/encounters").json()["total"] == 2
    assert client.get(f"/api/recordings/{recording['id']}/audio").status_code == 404
    assert client.get(f"/api/recordings/{recording['id']}/audio?container=webm").status_code == 404
    assert put(client, recording["id"], 0, opus_audio).status_code == 404


def test_duplicate_chunk_missing_chunk_and_idempotent_stop(client):
    recording = start_segment(client)
    prefix = f"/api/recordings/{recording['id']}"
    assert put(client, recording["id"], 1, b"second").status_code == 200
    assert put(client, recording["id"], 1, b"second").json()["duplicate"]
    assert put(client, recording["id"], 1, b"different").status_code == 409
    result = client.put(prefix + "/chunks/0", content=b"first", headers={"X-Content-SHA256": "0" * 64})
    assert result.status_code == 422
    stop_body = {"expected_chunks": 2, "duration_ms": 1000}
    assert client.post(prefix + "/stop", json=stop_body).status_code == 200
    assert client.post(prefix + "/stop", json=stop_body).status_code == 200
    assert client.post(prefix + "/stop", json={**stop_body, "expected_chunks": 3}).status_code == 409
    missing = client.post(prefix + "/complete")
    assert missing.status_code == 409 and missing.json()["detail"]["missing"] == [0]
    assert put(client, recording["id"], 0, b"first").status_code == 200
    assert client.post(prefix + "/complete").status_code == 200
    assert client.post(prefix + "/complete").status_code == 200
    assert len(client.get(prefix + "/jobs").json()) == 1
    assert put(client, recording["id"], 0, b"first").status_code == 200
    assert put(client, recording["id"], 2, b"extra").status_code == 409


def test_capture_conflict_binding_duration_and_round_completion(client, environment):
    recording = start_segment(client)
    body = {"round_id": recording["round_id"], "client_key": "test-rec"}
    assert client.post("/api/recordings", json=body).json()["id"] == recording["id"]
    body["client_key"] = "other-rec"
    assert client.post("/api/recordings", json=body).status_code == 409
    assert client.post(f"/api/rounds/{recording['round_id']}/complete").status_code == 409
    assert client.post(f"/api/recordings/{recording['id']}/stop", json={"expected_chunks": 1, "duration_ms": 3600001}).status_code == 422
    assert client.post("/api/recordings", json={**body, "bitrate": 32000}).status_code == 422
    with environment.begin() as db:
        db.get(Recording, recording["id"]).heartbeat_at = time.time() - 150
    assert client.post(f"/api/recordings/{recording['id']}/heartbeat").status_code == 409
    assert client.get(f"/api/recordings/{recording['id']}").json()["capture_state"] == "interrupted"
    assert client.post(f"/api/recordings/{recording['id']}/abort").status_code == 200
    assert client.post(f"/api/rounds/{recording['round_id']}/complete").status_code == 200
    assert client.post("/api/recordings", json=body).status_code == 409


def test_real_opus_pipeline_retry_and_versioned_review(client, environment, opus_audio):
    recording = start_segment(client)
    job = commit(client, recording["id"], opus_audio)
    assert run_job(job["id"])
    assert not run_job(job["id"])
    assert client.get(f"/api/recordings/{recording['id']}/jobs").json()[0]["status"] == "completed"
    playback = client.get(f"/api/recordings/{recording['id']}/audio", headers={"Range": "bytes=0-99"})
    assert playback.status_code == 206 and playback.content == opus_audio[:100]
    prefix = f"/api/recordings/{recording['id']}/audio"
    compatibility = client.get(prefix + "?container=webm")
    assert compatibility.status_code == 200 and compatibility.headers["content-type"] == "audio/webm"
    assert compatibility.content.startswith(b"\x1a\x45\xdf\xa3")
    partial = client.get(prefix + "?container=webm", headers={"Range": "bytes=10-99"})
    assert partial.status_code == 206 and partial.content == compatibility.content[10:100]
    assert client.get(prefix + "?container=../../private").status_code == 422
    original = client.get(f"/api/recordings/{recording['id']}/transcripts").json()[0]
    assert original["is_demo"]
    path = f"/api/transcripts/{original['id']}"
    saved = client.put(path + "/review", json={"expected_revision": 0, "text": "左侧疼痛，剂量 5mg，阴性。"})
    assert saved.status_code == 200, saved.text
    revision = saved.json()
    assert revision["changes"]
    assert client.put(path + "/review", json={"expected_revision": 0, "text": "stale"}).status_code == 409
    confirmation = {"revision_id": revision["revision_id"], "acknowledged_change_ids": []}
    assert client.post(path + "/confirm", json=confirmation).status_code == 422
    confirmation["acknowledged_change_ids"] = [change["id"] for change in revision["changes"]]
    assert client.post(path + "/confirm", json=confirmation).status_code == 200
    assert client.post(path + "/confirm", json=confirmation).status_code == 200
    revised = client.put(path + "/review", json={"expected_revision": 1, "text": "右侧疼痛，剂量 10mg，阳性。"})
    assert revised.status_code == 200 and revised.json()["confirmation"] is None
    assert client.post(path + "/confirm", json=confirmation).status_code == 409
    with environment() as db:
        assert db.get(Transcript, original["id"]).text == original["text"]
    second_job = client.post(f"/api/recordings/{recording['id']}/transcribe").json()
    assert second_job["generation"] == 2 and run_job(second_job["id"])
    assert len(client.get(f"/api/recordings/{recording['id']}/transcripts").json()) == 2


def test_truncated_audio_never_produces_transcript(client, environment, opus_audio):
    recording = start_segment(client)
    job = commit(client, recording["id"], opus_audio[:-10])
    for _ in range(3):
        with environment.begin() as db:
            db.get(TranscriptionJob, job["id"]).next_attempt_at = 0
        assert not run_job(job["id"])
    jobs = client.get(f"/api/recordings/{recording['id']}/jobs").json()
    assert jobs[0]["status"] == "failed" and jobs[0]["attempts"] == 3
    assert client.get(f"/api/recordings/{recording['id']}/transcripts").json() == []


def test_worker_lease_prevents_duplicates_and_recovers_after_restart(client, environment, opus_audio):
    recording = start_segment(client)
    job = commit(client, recording["id"], opus_audio)
    with environment.begin() as db:
        old_token = claim(db, job["id"])
        assert old_token
    assert not run_job(job["id"])
    with environment.begin() as db:
        db.get(TranscriptionJob, job["id"]).lease_until = time.time() - 1
    assert run_job(job["id"])
    with environment() as db:
        assert len(list(db.scalars(select(Transcript)))) == 1
        assert db.get(TranscriptionJob, job["id"]).lease_token != old_token


def test_csrf_login_rate_limit_and_session_expiry(client, environment):
    assert client.post("/api/rounds", headers={"Origin": "https://untrusted.example"}, json={}).status_code == 403
    for _ in range(10):
        assert client.post("/api/auth/login", json={"username": "missing", "password": "wrong"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "missing", "password": "wrong"}).status_code == 429
    with environment.begin() as db:
        for session in db.scalars(select(LoginSession)):
            session.idle_until = 0
    assert client.get("/api/auth/me").status_code == 401


def test_chunk_size_and_audio_hash_integrity(client, environment, opus_audio):
    recording = start_segment(client)
    data = b"x" * (2 * 1024 * 1024 + 1)
    result = client.put(f"/api/recordings/{recording['id']}/chunks/0", content=data,
                        headers={"X-Content-SHA256": hashlib.sha256(data).hexdigest()})
    assert result.status_code == 413
    job = commit(client, recording["id"], opus_audio)
    from app.modules.audio.models import AudioChunk
    from app.modules.audio.storage import storage
    with environment() as db:
        chunk = db.scalar(select(AudioChunk))
        storage().path(chunk.storage_key).write_bytes(b"corrupted")
    assert not run_job(job["id"])
    assert client.get(f"/api/recordings/{recording['id']}/transcripts").json() == []
