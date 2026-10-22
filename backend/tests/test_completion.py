# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
import time
import uuid

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.modules.completion import local_index, registry, service
from app.modules.completion.models import CompletionFeedback, CompletionMemory, CompletionRun, InferenceSlot
from app.modules.text_model.adapters import UnavailableTextProvider


class FakeModel:
    """Protocol fixture only. Never used for efficiency/quality measurements."""
    name = "test-responses"
    delay = 0
    answer = None

    def __init__(self):
        self.calls = []

    async def generate(self, mode, context, sources):
        self.calls.append((mode, context, sources))
        await asyncio.sleep(self.delay)
        if isinstance(self.answer, Exception):
            raise self.answer
        if self.answer is not None:
            answer = dict(self.answer)
        elif mode == "candidates":
            return {"candidates": [{"text": "瞳孔", "replace_tail": "", "source_ids": []}]}
        else:
            answer = {"text": "意识清晰。", "source_ids": [sources[0]["id"]] if sources else []}
        if mode == "continuation":
            answer["source_ids"] = answer["source_ids"] or ([sources[0]["id"]] if sources else [])
            answer["evidence_quotes"] = [{"source_id": item["id"], "quote": item["text"][:500]}
                                         for item in sources if item["id"] in answer["source_ids"]]
        return answer


@pytest.fixture(autouse=True)
def model(monkeypatch):
    provider = FakeModel()
    monkeypatch.setattr(service, "text_provider", lambda: provider)
    return provider


def manual(client, encounter_id, statement="神志清楚", **extra):
    result = client.post(f"/api/encounters/{encounter_id}/facts", json={
        "statement": statement, "section": "objective", "concept": "意识状态", **extra})
    assert result.status_code == 201, result.text
    return result.json()


def workbench(client, with_fact=True):
    encounter_id = client.get("/api/encounters").json()["items"][0]["id"]
    fact, snapshot_id = None, None
    if with_fact:
        fact = manual(client, encounter_id)
        client.post(f"/api/facts/{fact['id']}/decision", json={"status": "confirmed"})
        response = client.post("/api/fact-snapshots", json={
            "encounter_id": encounter_id, "expected_version": 0, "fact_ids": [fact["id"]]})
        assert response.status_code == 201, response.text
        snapshot_id = response.json()["id"]
    response = client.post(f"/api/encounters/{encounter_id}/documents", json={
        "document_type": "rounds", "client_key": str(uuid.uuid4())})
    assert response.status_code == 201, response.text
    doc = response.json()
    body = {"request_id": str(uuid.uuid4()), "editor_session_id": str(uuid.uuid4()),
        "input_seq": 1, "local_version": 1, "document_revision": 0, "section_id": "objective",
        "prefix": "查体：", "suffix": "", "cursor": 4, "snapshot_id": snapshot_id}
    return encounter_id, doc, fact, body


def result_line(response):
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines() if line][-1]


def test_model_generates_novel_candidates_without_a_dictionary(client, model):
    _, doc, _, body = workbench(client, False)
    model.answer = {"candidates": [{"text": "布鲁津斯基征", "replace_tail": "布鲁", "source_ids": []}]}
    body.update(prefix="体温38.5℃，布鲁")
    root = f"/api/documents/{doc['id']}/completion"
    result = client.post(root + "/candidates", json=body)
    assert result.status_code == 200, result.text
    value = result.json()
    assert value["status"] == "ready" and value["provider"] == model.name
    candidate = value["candidates"][0]
    assert candidate["text"] == "布鲁津斯基征" and candidate["replace_chars"] == 2
    assert candidate["fact_ids"] == [] and candidate["requires_review"] is True
    assert "selected" not in value
    assert len(model.calls) == 1 and not model.calls[0][2]
    assert client.post(root + f"/{body['request_id']}/feedback",
                       json={"action": "accepted", "candidate_id": candidate["id"]}).status_code == 200
    assert client.post(root + f"/{body['request_id']}/feedback",
                       json={"action": "accepted", "candidate_id": str(uuid.uuid4())}).status_code == 422


def test_free_continuation_and_references_save_without_becoming_facts(client, environment, model):
    encounter, doc, fact, body = workbench(client)
    root = f"/api/documents/{doc['id']}"
    value = result_line(client.post(root + "/completion/continuation", json=body))
    assert value["text"] == "意识清晰。"  # Rewording, not a verbatim fact template.
    assert value["source_ids"] == [fact["id"]] and value["fact_ids"] == []
    feedback = root + f"/completion/{body['request_id']}/feedback"
    for _ in range(2):
        assert client.post(feedback, json={"action": "accepted"}).status_code == 200
    sections = [{"id": s["id"], "editor_json": s["editor_json"], "bindings": []} for s in doc["sections"]]
    objective = next(s for s in sections if s["id"] == "objective")
    objective["editor_json"] = {"type": "doc", "content": [{"type": "paragraph", "content": [
        {"type": "text", "text": "查体：意识清晰。"}]}]}
    objective["bindings"] = [{"request_id": body["request_id"], "text": value["text"],
        "fact_ids": [], "source_ids": value["source_ids"]}]
    saved = client.put(root, json={"expected_revision": 0, "snapshot_id": body["snapshot_id"], "sections": sections})
    assert saved.status_code == 200, saved.text
    binding = next(s for s in saved.json()["sections"] if s["id"] == "objective")["bindings"][0]
    assert binding["requires_review"] is True and binding["text_present"] is True
    assert binding["source_ids"] == [fact["id"]]
    assert client.get(root + "/revisions/1").json()["sections"] == saved.json()["sections"]
    assert len(client.get(f"/api/encounters/{encounter}/facts").json()["items"]) == 1
    with environment() as db:
        assert len(list(db.scalars(select(CompletionFeedback).where(CompletionFeedback.action == "accepted")))) == 1
    assert client.put(root, json={"expected_revision": 0, "snapshot_id": body["snapshot_id"],
                                 "sections": sections}).status_code == 409
    assert client.post(feedback, json={"action": "undone"}).status_code == 200


def test_live_sections_and_right_context_are_used_without_leaking_saved_active_text(client, model):
    _, doc, _, body = workbench(client, False)
    body.update(prefix="患者未", suffix="，继续观察。",
                document_sections=[{"id": "subjective", "text": "医生尚未保存的新主诉"},
                                   {"id": "objective", "text": "不应该提供的未来答案"}])
    model.answer = {"text": "诉特殊不适", "source_ids": []}
    value = result_line(client.post(f"/api/documents/{doc['id']}/completion/continuation", json=body))
    assert value["text"] == "诉特殊不适"
    context = model.calls[-1][1]
    assert context["suffix"] == "，继续观察。"
    assert any(s["text"] == "医生尚未保存的新主诉" for s in context["other_sections"])
    assert all(s["id"] != "objective" for s in context["other_sections"])
    bad = {**body, "request_id": str(uuid.uuid4()), "document_sections": [{"id": "history", "text": "foreign"}]}
    assert client.post(f"/api/documents/{doc['id']}/completion/candidates", json=bad).status_code == 422


def test_current_evidence_can_update_without_rebinding_document_and_invalidates_old_results(client):
    encounter, doc, fact, body = workbench(client)
    root = f"/api/documents/{doc['id']}/completion"
    old = result_line(client.post(root + "/continuation", json=body))
    snapshot = client.post("/api/fact-snapshots", json={"encounter_id": encounter,
        "expected_version": 1, "fact_ids": []}).json()
    assert client.post(root + f"/{old['request_id']}/feedback", json={"action": "accepted"}).status_code == 409
    fresh = result_line(client.post(root + "/continuation", json={**body, "request_id": str(uuid.uuid4())}))
    assert fresh["status"] == "empty" and fresh["source_ids"] == []
    assert client.get(f"/api/documents/{doc['id']}").json()["snapshot_id"] == body["snapshot_id"]
    assert client.post(root + "/candidates", json={**body, "request_id": str(uuid.uuid4()),
                                                  "snapshot_id": snapshot["id"]}).status_code == 409


def test_disabled_or_failed_model_has_no_template_or_term_fallback(client, model, monkeypatch):
    _, doc, _, body = workbench(client)
    root = f"/api/documents/{doc['id']}/completion"
    monkeypatch.setattr(service, "text_provider", lambda: UnavailableTextProvider())
    for mode in ("candidates", "continuation"):
        response = client.post(root + "/" + mode, json={**body, "request_id": str(uuid.uuid4())})
        value = response.json() if mode == "candidates" else result_line(response)
        assert value["status"] == "unavailable"
        assert not value.get("candidates") and not value.get("text")


def test_candidate_deadline_returns_nothing_and_shared_slots_are_bounded(client, model):
    _, doc, _, body = workbench(client, False)
    model.delay = 2
    start = time.monotonic()
    value = client.post(f"/api/documents/{doc['id']}/completion/candidates",
                        json={**body, "remaining_budget_ms": 200}).json()
    assert time.monotonic() - start < 1
    assert value["status"] == "timeout" and value["candidates"] == []
    owners = [str(uuid.uuid4()) for _ in range(get_settings().text_model_max_concurrency)]
    slots = [registry.acquire_slot(owner) for owner in owners]
    assert all(slot is not None for slot in slots)
    try:
        assert registry.acquire_slot(str(uuid.uuid4())) is None
        value = client.post(f"/api/documents/{doc['id']}/completion/candidates",
                            json={**body, "request_id": str(uuid.uuid4())}).json()
        assert value["status"] == "busy" and value["candidates"] == []
    finally:
        for owner, slot in zip(owners, slots, strict=True):
            registry.release_slot(owner, slot)


def test_ghost_waits_beyond_three_seconds_and_new_input_cancels_model(client, environment, model):
    _, doc, _, body = workbench(client)
    model.delay = 3.3
    start = time.monotonic()
    value = result_line(client.post(f"/api/documents/{doc['id']}/completion/continuation", json=body))
    assert time.monotonic() - start >= 3.3 and value["status"] == "ready"
    model.delay = 5

    async def scenario():
        from app.main import app
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver",
                                     cookies=client.cookies) as connection:
            next_body = {**body, "request_id": str(uuid.uuid4()), "input_seq": 2}
            pending = asyncio.create_task(connection.post(
                f"/api/documents/{doc['id']}/completion/continuation", json=next_body))
            for _ in range(100):
                await asyncio.sleep(0.02)
                with environment() as db:
                    slot = db.scalar(select(InferenceSlot.id).where(InferenceSlot.owner_id == next_body["request_id"]))
                if slot is not None:
                    break
            else:
                pytest.fail("model was not started")
            start = time.monotonic()
            stopped = await connection.post(f"/api/documents/{doc['id']}/completion/cancel", json={
                "editor_session_id": body["editor_session_id"], "input_seq": 3, "local_version": 2})
            assert stopped.status_code == 200
            value = result_line(await asyncio.wait_for(pending, 2))
            assert value["status"] == "cancelled" and not value["text"] and time.monotonic() - start < 1
            with environment() as db:
                assert db.get(CompletionRun, next_body["request_id"]).status == "cancelled"
                assert db.scalar(select(InferenceSlot.id).where(InferenceSlot.owner_id == next_body["request_id"])) is None
            stale = await connection.post(f"/api/documents/{doc['id']}/completion/candidates",
                                           json={**next_body, "request_id": str(uuid.uuid4())})
            assert stale.status_code == 409
    asyncio.run(scenario())


def test_permissions_and_document_versions_are_checked(client):
    encounter, doc, _, body = workbench(client, False)
    root = f"/api/documents/{doc['id']}"
    assert client.post(root + "/completion/candidates", json={**body, "document_revision": 9}).status_code == 409
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "other", "password": "demo-change-me"})
    assert client.post(root + "/completion/candidates", json=body).status_code == 404
    assert client.get(f"/api/encounters/{encounter}/facts").status_code == 404


@pytest.mark.parametrize("bad", [
    {"candidates": [{"text": "改写整句", "replace_tail": "不存在", "source_ids": []}]},
    {"candidates": [{"text": "越权引用", "replace_tail": "", "source_ids": ["another-patient"]}]},
    {"candidates": [{"text": "跨行\n注入", "replace_tail": "", "source_ids": []}]},
    {"candidates": [{"text": "过多" * 40, "replace_tail": "", "source_ids": []}]},
    {"candidates": [{"text": "跨标点", "replace_tail": "，神智", "source_ids": []}]},
])
def test_model_cannot_forge_sources_or_replace_outside_the_word_tail(bad):
    with pytest.raises(ValueError):
        service.validated_result("candidates", bad, [], {"prefix": "体温38.5℃，神智", "suffix": ""})


def test_unicode_replacement_offsets_are_utf16_and_repeated_suffix_abstains():
    value = service.validated_result("candidates", {"candidates": [
        {"text": "🩺检查", "replace_tail": "🩺", "source_ids": []}]}, [], {"prefix": "🩺", "suffix": ""})
    assert value["candidates"][0]["replace_chars"] == 2
    value = service.validated_result("continuation", {"text": "继续观察", "source_ids": [], "evidence_quotes": []}, [],
                                     {"prefix": "拟", "suffix": "继续观察。"})
    assert value["text"] == ""


@pytest.mark.parametrize("prefix,tail,text", [
    ("左眼", "左眼", "视力"),
    ("GCS评分6", "6", "15分"),
    ("右上肢肌", "肌", "肌力5级"),
    ("头颅CT", "", "，未见明显异常"),
])
def test_structurally_destructive_or_invented_numeric_candidates_are_dropped(prefix, tail, text):
    result = service.validated_result("candidates", {"candidates": [
        {"text": text, "replace_tail": tail, "source_ids": []}]}, [], {"prefix": prefix, "suffix": ""})
    assert result["candidates"] == []


def test_existing_live_values_are_available_but_unknown_values_are_rejected():
    context = {"prefix": "右上肢肌力", "suffix": "", "other_sections": [{"text": "右上肢肌力3级"}]}
    source = {"id": "section:subjective", "text": "右上肢肌力3级"}
    raw = {"text": "3级", "source_ids": [source["id"]],
           "evidence_quotes": [{"source_id": source["id"], "quote": source["text"]}]}
    assert service.validated_result("continuation", raw, [source], context)["text"] == "3级"
    assert service.validated_result("continuation", {**raw, "text": "5级"}, [source], context)["text"] == ""


def test_old_prompt_result_cannot_be_accepted_after_a_model_policy_change(client, environment):
    _, doc, _, body = workbench(client, False)
    root = f"/api/documents/{doc['id']}/completion"
    result = client.post(root + "/candidates", json=body).json()
    with environment.begin() as db:
        run = db.get(CompletionRun, body["request_id"])
        run.context = {**run.context, "prompt_version": "retired-prompt"}
    assert client.post(root + f"/{body['request_id']}/feedback", json={
        "action": "accepted", "candidate_id": result["candidates"][0]["id"]}).status_code == 409


def test_only_current_round_confirmed_transcript_heads_are_sources(client, environment):
    from types import SimpleNamespace

    from app.modules.completion.context import evidence_context
    from app.modules.identity.models import User
    from app.modules.recordings.models import Recording
    from app.modules.review.models import Confirmation, ReviewHead, Revision
    from app.modules.rounds.models import Round
    from app.modules.transcription.models import Transcript, TranscriptionJob

    encounter = client.get("/api/encounters").json()["items"][0]["id"]
    with environment.begin() as db:
        user = db.scalar(select(User).where(User.username == "doctor"))
        rounds = [Round(encounter_id=encounter, owner_id=user.id, client_key=f"round-{i}") for i in range(2)]
        db.add_all(rounds)
        db.flush()
        for index, confirmed in enumerate((True, False, True)):
            recording = Recording(round_id=rounds[0 if index < 2 else 1].id, encounter_id=encounter,
                                  owner_id=user.id, client_key=f"recording-{index}", capture_state="stopped")
            db.add(recording)
            db.flush()
            job = TranscriptionJob(recording_id=recording.id, generation=1)
            db.add(job)
            db.flush()
            transcript = Transcript(job_id=job.id, recording_id=recording.id, version=1, text="原始转写",
                                    segments=[], raw_output={}, model="fixture", model_version="1")
            db.add(transcript)
            db.flush()
            revisions = [Revision(transcript_id=transcript.id, number=i + 1,
                                  text=f"recording-{index}-revision-{i}", changes=[], author_id=user.id)
                         for i in range(2)]
            db.add_all(revisions)
            db.flush()
            db.add(ReviewHead(transcript_id=transcript.id, revision=2, current_revision_id=revisions[1].id))
            for revision in revisions[:2 if confirmed else 1]:
                db.add(Confirmation(revision_id=revision.id, actor_id=user.id, acknowledged_change_ids=[]))
        db.flush()
        evidence, _, _ = evidence_context(db, SimpleNamespace(round_id=rounds[0].id, encounter_id=encounter), None)
        assert [item["text"] for item in evidence] == ["recording-0-revision-1"]


def test_pending_foreign_and_ordered_manual_facts_are_rejected(client):
    encounter, _, _, _ = workbench(client, False)
    pending = manual(client, encounter)
    assert client.post("/api/fact-snapshots", json={"encounter_id": encounter,
        "expected_version": 0, "fact_ids": [pending["id"]]}).status_code == 422
    other = next(e for e in client.get("/api/encounters").json()["items"] if e["id"] != encounter)
    foreign = manual(client, other["id"])
    client.post(f"/api/facts/{foreign['id']}/decision", json={"status": "confirmed"})
    assert client.post("/api/fact-snapshots", json={"encounter_id": encounter,
        "expected_version": 0, "fact_ids": [foreign["id"]]}).status_code == 422
    assert client.post(f"/api/encounters/{encounter}/facts", json={
        "statement": "拟复查", "section": "plan", "concept": "复查", "event_state": "ordered"}).status_code == 422


def test_transcript_confirmation_only_creates_pending_facts_with_evidence(client, environment, opus_audio):
    from app.modules.transcription.worker import run_job

    from .conftest import commit, start_segment
    recording = start_segment(client)
    job = commit(client, recording["id"], opus_audio)
    run_job(job["id"])
    transcript = client.get(f"/api/recordings/{recording['id']}/transcripts").json()[0]
    root = f"/api/transcripts/{transcript['id']}/review"
    saved = client.put(root, json={"expected_revision": 0, "text": "神志清楚。右上肢肌力3级。", "decisions": []})
    assert saved.status_code == 200, saved.text
    review = saved.json()
    doc = client.post(f"/api/encounters/{recording['encounter_id']}/documents", json={
        "client_key": "transcript-facts", "round_id": recording["round_id"]}).json()
    extraction = f"/api/documents/{doc['id']}/organize"
    body = {"expected_revision": 0, "expected_input_revision": 0, "request_key": "transcript-facts"}
    assert client.post(extraction, json=body).status_code == 422
    confirmed = client.post(f"/api/transcripts/{transcript['id']}/confirm", json={"revision_id": review["revision_id"],
        "acknowledged_change_ids": [change["id"] for change in review["changes"]]})
    assert confirmed.status_code == 200, confirmed.text
    first = client.post(extraction, json=body)
    assert first.status_code == 200, first.text
    ids = first.json()["generation"]["fact_ids"]
    found = client.get(f"/api/encounters/{recording['encounter_id']}/facts").json()["items"]
    by_id = {fact["id"]: fact for fact in found}
    facts = [by_id[key] for key in ids]
    assert [fact["statement"] for fact in facts] == ["神志清楚。", "右上肢肌力3级。"]
    assert all(fact["status"] == "pending" and fact["source"]["recording_id"] == recording["id"] for fact in facts)
    assert client.post(extraction, json=body).json()["generation"]["fact_ids"] == ids



def test_candidate_stream_emits_each_candidate_and_accept_is_atomic(client, model):
    _, doc, _, body = workbench(client, False)
    root = f"/api/documents/{doc['id']}/completion"
    model.answer = {"candidates": [
        {"text": "肌力", "replace_tail": "肌", "source_ids": []},
        {"text": "肌张力", "replace_tail": "肌", "source_ids": []},
    ]}
    body["prefix"] = "右上肢肌"
    response = client.post(root + "/candidates/stream", json=body)
    assert response.status_code == 200, response.text
    events = [json.loads(line) for line in response.text.splitlines() if line]
    candidates = [event["candidate"] for event in events if event.get("event") == "candidate"]
    assert [candidate["text"] for candidate in candidates] == ["肌力", "肌张力"]
    assert events[-1]["event"] == "result" and events[-1]["status"] == "ready"

    accepted = client.post(root + f"/{body['request_id']}/accept",
                           json={"candidate_id": candidates[0]["id"]})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["candidate"]["text"] == "肌力"
    assert client.post(root + f"/{body['request_id']}/accept",
                       json={"candidate_id": candidates[0]["id"]}).status_code == 200
    assert client.post(root + f"/{body['request_id']}/accept",
                       json={"candidate_id": str(uuid.uuid4())}).status_code == 422


def test_repeated_accept_is_recalled_locally_before_the_model(client, environment, model, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "completion_memory_min_accepts", 1)
    monkeypatch.setattr(settings, "completion_memory_confidence", 0.0)
    _, doc, _, body = workbench(client, False)
    root = f"/api/documents/{doc['id']}/completion"
    model.answer = {"candidates": [{"text": "肌力", "replace_tail": "肌", "source_ids": []}]}
    body["prefix"] = "右上肢肌"
    first = client.post(root + "/candidates", json=body).json()
    assert first["provider"] == model.name
    candidate = first["candidates"][0]
    assert client.post(root + f"/{body['request_id']}/accept",
                       json={"candidate_id": candidate["id"]}).status_code == 200

    model.calls.clear()
    second = {**body, "request_id": str(uuid.uuid4()), "input_seq": 2, "local_version": 2}
    value = client.post(root + "/candidates", json=second).json()
    assert value["provider"] == "local-trie", value
    assert [item["text"] for item in value["candidates"]] == ["肌力"]
    assert not model.calls
    with environment() as db:
        memory = db.scalar(select(CompletionMemory))
        assert memory is not None and memory.accept_count == 1


def test_local_memory_is_scoped_to_one_encounter(environment):
    from app.modules.identity.models import User

    with environment.begin() as db:
        user = db.scalar(select(User).where(User.username == "doctor"))
        db.add(CompletionMemory(actor_id=user.id, department="神经外科", section="objective",
                                patient_scope="encounter-a", context_key="右上肢", text="肌力",
                                replace_tail="肌", accept_count=20, reject_count=0))
        db.flush()
    with environment() as db:
        same = local_index.candidates(db, actor_id=user.id, department="神经外科",
                                      section="objective", encounter_id="encounter-a", prefix="右上肢肌")
        other = local_index.candidates(db, actor_id=user.id, department="神经外科",
                                       section="objective", encounter_id="encounter-b", prefix="右上肢肌")
    assert [item["text"] for item in same.items] == ["肌力"]
    assert other.items == []


def test_guideline_corpus_feeds_the_local_trie(environment, monkeypatch, tmp_path):
    settings = get_settings()
    monkeypatch.setattr(settings, "completion_corpus_enabled", True)
    corpus = tmp_path / "guideline-phrases.json"
    corpus.write_text(json.dumps({"vocab": [{"text": "肌"}],
                                  "phrases": [{"tokens": ["肌", "力"], "count": 40}]}), encoding="utf-8")
    monkeypatch.setattr(settings, "completion_corpus_path", str(corpus))
    monkeypatch.setattr(local_index, "_global", local_index._GlobalIndex())
    with environment() as db:
        value = local_index.candidates(db, actor_id="corpus-test", department="神经外科",
                                       section="objective", encounter_id="corpus-encounter",
                                       prefix="右上肢肌", limit=3)
    assert value.confident
    assert any(item["text"].startswith("肌") and item["replace_tail"] == "肌" for item in value.items)


def test_provider_stream_candidates_are_forwarded_incrementally(client, model, monkeypatch):
    class StreamingModel:
        name = "test-stream"
        async def stream_candidates(self, context, sources):
            yield {"text": "肌力", "replace_tail": "肌", "source_ids": []}
            yield {"text": "肌张力", "replace_tail": "肌", "source_ids": []}
        async def generate(self, mode, context, sources):
            raise AssertionError("streaming path should be used")
    monkeypatch.setattr(service, "text_provider", lambda: StreamingModel())
    _, doc, _, body = workbench(client, False)
    body["prefix"] = "右上肢肌"
    response = client.post(f"/api/documents/{doc['id']}/completion/candidates/stream", json=body)
    assert response.status_code == 200, response.text
    events = [json.loads(line) for line in response.text.splitlines() if line]
    candidates = [event["candidate"] for event in events if event.get("event") == "candidate"]
    assert [candidate["text"] for candidate in candidates] == ["肌力", "肌张力"]
    assert events[-1]["event"] == "result" and events[-1]["status"] == "ready"
    assert client.post(f"/api/documents/{doc['id']}/completion/{body['request_id']}/accept",
                       json={"candidate_id": candidates[0]["id"]}).status_code == 200
