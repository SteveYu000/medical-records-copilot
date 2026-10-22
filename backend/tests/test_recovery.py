# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import time
from dataclasses import replace

import pytest
from sqlalchemy import select

from app.modules.hospital_integration.adapters import DemoHospitalAdapter
from app.modules.hospital_integration.service import sync_encounters
from app.modules.identity.models import User
from app.modules.recordings.models import Recording
from app.modules.transcription.models import TranscriptionJob
from app.modules.transcription.service import claim, enqueue
from app.modules.transcription.worker import run_job
from tests.conftest import commit, start_segment


def test_outbox_recovers_after_publish_failure(client, environment, opus_audio, monkeypatch):
    from app.modules.transcription import tasks
    monkeypatch.setattr(tasks, "session_factory", lambda: environment)
    recording = start_segment(client)
    job = commit(client, recording["id"], opus_audio)

    def offline(*arguments):
        raise ConnectionError("broker unavailable")

    monkeypatch.setattr(tasks.transcribe_recording, "delay", offline)
    with pytest.raises(ConnectionError):
        tasks.dispatch_jobs.run()
    with environment() as db:
        stored = db.get(TranscriptionJob, job["id"])
        assert stored.status == "queued" and stored.dispatched_at > 0
    assert tasks.dispatch_jobs.run() == 0
    with environment.begin() as db:
        db.get(TranscriptionJob, job["id"]).dispatched_at = 0
    published = []
    monkeypatch.setattr(tasks.transcribe_recording, "delay", published.append)
    assert tasks.dispatch_jobs.run() == 1 and published == [job["id"]]
    assert run_job(job["id"])


def test_broker_lookahead_is_bounded(client, environment, monkeypatch):
    from app.modules.transcription import tasks
    monkeypatch.setattr(tasks, "session_factory", lambda: environment)
    recording = start_segment(client)
    with environment.begin() as db:
        owner = db.scalar(select(User).where(User.username == "doctor"))
        for index in range(20):
            item = Recording(round_id=recording["round_id"], encounter_id=recording["encounter_id"],
                             owner_id=owner.id, client_key=f"queued-{index}", active_key=None,
                             capture_state="stopped", upload_state="complete", expected_chunks=1, duration_ms=1000)
            db.add(item)
            db.flush()
            enqueue(db, item.id)
    published = []
    monkeypatch.setattr(tasks.transcribe_recording, "delay", published.append)
    assert tasks.dispatch_jobs.run() == 8
    assert tasks.dispatch_jobs.run() == 0
    with environment.begin() as db:
        assert claim(db, published[0])
    assert tasks.dispatch_jobs.run() == 1
    assert len(published) == 9


def test_retention_report_preserves_audio_and_apply_blocks_retranscription(client, environment, opus_audio, monkeypatch):
    import app.modules.audio.retention as retention
    from app.modules.audio.models import AudioAsset
    from app.modules.audio.storage import storage
    monkeypatch.setattr(retention, "session_factory", lambda: environment)
    recording = start_segment(client)
    job = commit(client, recording["id"], opus_audio)
    with environment.begin() as db:
        db.get(Recording, recording["id"]).created_at = time.time() - 20 * 86400
    assert retention.purge_expired_audio(10) == []  # An active ASR job must keep its input.
    assert run_job(job["id"])
    with environment() as db:
        asset = db.scalar(select(AudioAsset))
        path = storage().path(asset.storage_key)
        compatibility = path.with_suffix(".webm")
        assert compatibility.exists()
    assert len(retention.purge_expired_audio(10)) == 1 and path.exists()
    assert len(retention.purge_expired_audio(10, apply=True)) == 1 and not path.exists()
    assert not compatibility.exists()
    assert retention.purge_expired_audio(10, apply=True) == []
    assert client.get(f"/api/recordings/{recording['id']}/audio").status_code == 410
    assert client.get(f"/api/recordings/{recording['id']}/audio?container=webm").status_code == 410
    assert client.post(f"/api/recordings/{recording['id']}/transcribe").status_code == 410
    assert client.get(f"/api/recordings/{recording['id']}/transcripts").json()[0]["text"]


def test_hospital_sync_refuses_to_rebind_an_existing_encounter(environment):
    records, _ = DemoHospitalAdapter().fetch_encounters()

    class ReusedEncounterAdapter:
        def fetch_encounters(self, cursor):
            return [replace(records[1], encounter_external_id=records[0].encounter_external_id)], "bad"

    with pytest.raises(ValueError, match="拒绝自动重绑定"), environment.begin() as db:
        sync_encounters(db, ReusedEncounterAdapter())
