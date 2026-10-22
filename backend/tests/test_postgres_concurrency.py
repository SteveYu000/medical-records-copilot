# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

from app.core.config import get_settings
from app.core.db import Base, all_models, make_engine
from app.modules.audio.service import put_chunk
from app.modules.identity.models import User
from app.modules.patients.models import Encounter
from app.modules.recordings.service import create_recording, seal_upload, stop_recording
from app.modules.review.service import save_review
from app.modules.rounds.service import create_round
from app.modules.transcription.models import Transcript, TranscriptionJob
from app.modules.transcription.service import claim
from app.modules.transcription.worker import run_job

pytestmark = pytest.mark.postgres


@pytest.fixture
def postgres(tmp_path, monkeypatch):
    connection_url = os.environ.get("TEST_POSTGRES_URL")
    if not connection_url:
        pytest.skip("Set TEST_POSTGRES_URL to run PostgreSQL concurrency checks")
    schema = "test_" + uuid.uuid4().hex
    root = create_engine(connection_url, connect_args={"connect_timeout": 5})
    with root.begin() as connection:
        connection.execute(CreateSchema(schema))
    scoped_url = make_url(connection_url).update_query_dict({"options": f"-csearch_path={schema}"})
    monkeypatch.setenv("DATABASE_URL", scoped_url.render_as_string(hide_password=False))
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path / "audio"))
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("ASR_PROVIDER", "demo")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    get_settings.cache_clear()
    all_models()
    engine = make_engine(get_settings().database_url)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    import app.cli
    import app.modules.transcription.worker
    monkeypatch.setattr(app.cli, "session_factory", lambda: factory)
    monkeypatch.setattr(app.modules.transcription.worker, "session_factory", lambda: factory)
    app.cli.seed_demo()
    with factory() as db:
        user = db.scalar(select(User).where(User.username == "doctor"))
        encounter = db.scalar(select(Encounter).where(Encounter.department == "神经外科"))
    with factory.begin() as db:
        item_round = create_round(db, user, encounter.id, "pg-round")
        round_id = item_round.id
    try:
        yield factory, user, round_id
    finally:
        engine.dispose()
        with root.begin() as connection:
            # Only the random schema created by this fixture is removed.
            connection.execute(DropSchema(schema, cascade=True))
        root.dispose()
        get_settings.cache_clear()


def concurrent(count, action):
    barrier = threading.Barrier(count)

    def run(index):
        barrier.wait(timeout=10)
        return action(index)

    with ThreadPoolExecutor(max_workers=count) as pool:
        return list(pool.map(run, range(count)))


def segment(postgres):
    factory, user, round_id = postgres
    with factory.begin() as db:
        recording = create_recording(db, user, round_id, "pg-recording")
    return recording.id


def committed_job(postgres, recording_id, audio):
    import hashlib
    factory, user, _ = postgres
    with factory.begin() as db:
        put_chunk(db, user, recording_id, 0, hashlib.sha256(audio).hexdigest(), audio)
        stop_recording(db, user, recording_id, 1, 1000)
        seal_upload(db, user, recording_id)
    with factory() as db:
        return db.scalar(select(TranscriptionJob.id))


def test_only_one_capture_survives_concurrent_start(postgres):
    factory, user, round_id = postgres

    def create(index):
        try:
            with factory.begin() as db:
                return create_recording(db, user, round_id, f"pg-{index}").id
        except HTTPException as error:
            assert error.status_code == 409
            return None

    results = concurrent(8, create)
    assert len([result for result in results if result]) == 1


def test_duplicate_parallel_upload_is_stored_once(postgres):
    import hashlib

    from app.modules.audio.models import AudioChunk
    factory, user, _ = postgres
    recording_id = segment(postgres)
    data = b"same audio block"

    def upload(index):
        with factory.begin() as db:
            return put_chunk(db, user, recording_id, 0, hashlib.sha256(data).hexdigest(), data)["duplicate"]

    results = concurrent(8, upload)
    assert results.count(False) == 1
    with factory() as db:
        assert len(list(db.scalars(select(AudioChunk)))) == 1


def test_parallel_end_upload_enqueues_once(postgres, opus_audio):
    factory, user, _ = postgres
    recording_id = segment(postgres)
    committed_job(postgres, recording_id, opus_audio)

    def complete(index):
        with factory.begin() as db:
            stop_recording(db, user, recording_id, 1, 1000)
            return seal_upload(db, user, recording_id).id

    assert concurrent(8, complete) == [recording_id] * 8
    with factory() as db:
        assert len(list(db.scalars(select(TranscriptionJob)))) == 1


def test_only_one_worker_claims_a_job(postgres, opus_audio):
    factory, _, _ = postgres
    job_id = committed_job(postgres, segment(postgres), opus_audio)

    def take(index):
        with factory.begin() as db:
            return claim(db, job_id)

    assert len([result for result in concurrent(8, take) if result]) == 1


def test_concurrent_review_never_loses_the_winning_revision(postgres, opus_audio):
    factory, user, _ = postgres
    job_id = committed_job(postgres, segment(postgres), opus_audio)
    assert run_job(job_id)
    with factory() as db:
        transcript_id = db.scalar(select(Transcript.id))

    def save(index):
        try:
            with factory.begin() as db:
                return save_review(db, user, transcript_id, 0, f"医生修订 {index}", [])["text"]
        except HTTPException as error:
            assert error.status_code == 409
            return None

    results = concurrent(8, save)
    assert len([result for result in results if result]) == 1


def test_expired_worker_cannot_overwrite_new_worker_result(postgres, opus_audio, monkeypatch):
    import app.modules.transcription.worker as worker
    from app.modules.transcription.adapters import DemoASR
    factory, _, _ = postgres
    job_id = committed_job(postgres, segment(postgres), opus_audio)
    first_started = threading.Event()
    release_first = threading.Event()
    counter_lock = threading.Lock()
    calls = 0

    class SlowFirstASR(DemoASR):
        def transcribe(self, audio):
            nonlocal calls
            with counter_lock:
                calls += 1
                first = calls == 1
            if first:
                first_started.set()
                assert release_first.wait(timeout=20)
            return super().transcribe(audio)

    provider = SlowFirstASR()
    monkeypatch.setattr(worker, "asr_provider", lambda: provider)
    with ThreadPoolExecutor(max_workers=2) as pool:
        stale = pool.submit(run_job, job_id)
        try:
            assert first_started.wait(timeout=10)
            with factory.begin() as db:
                db.get(TranscriptionJob, job_id).lease_until = 0
            winner = pool.submit(run_job, job_id)
            assert winner.result(timeout=10)
        finally:
            release_first.set()
        assert stale.result(timeout=10) is False
    with factory() as db:
        assert len(list(db.scalars(select(Transcript)))) == 1
