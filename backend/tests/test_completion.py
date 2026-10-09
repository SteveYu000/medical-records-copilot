import asyncio
import json
import time
import uuid

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.modules.completion import registry, service
from app.modules.completion.models import CompletionFeedback, CompletionRun, InferenceSlot


def manual(client, encounter_id, statement="神志清楚", **extra):
    result = client.post(f"/api/encounters/{encounter_id}/facts", json={
        "statement": statement, "section": "objective", "concept": "意识状态", **extra})
    assert result.status_code == 201, result.text
    return result.json()


def workbench(client, with_fact=True):
    encounter_id = client.get("/api/encounters").json()["items"][0]["id"]
    snapshot_id = None
    fact = None
    if with_fact:
        fact = manual(client, encounter_id)
        assert client.post(f"/api/facts/{fact['id']}/decision", json={"status": "confirmed"}).status_code == 200
        published = client.post("/api/fact-snapshots", json={"encounter_id": encounter_id,
            "expected_version": 0, "fact_ids": [fact["id"]]})
        assert published.status_code == 201, published.text
        snapshot_id = published.json()["id"]
    result = client.post(f"/api/encounters/{encounter_id}/documents", json={
        "document_type": "rounds", "client_key": str(uuid.uuid4())})
    assert result.status_code == 201, result.text
    document = result.json()
    context = {"request_id": str(uuid.uuid4()), "editor_session_id": str(uuid.uuid4()), "input_seq": 1,
        "local_version": 1, "document_revision": 0, "section_id": "objective", "prefix": "查体：", "suffix": "",
        "cursor": 4, "snapshot_id": snapshot_id, "term_version": client.get("/api/terminology").json()["version"]}
    return encounter_id, document, fact, context


def result_line(response):
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines() if line][-1]


def test_fact_confirmation_snapshot_and_document_evidence(client, environment):
    encounter, doc, fact, context = workbench(client)
    root = f"/api/documents/{doc['id']}"
    result = result_line(client.post(root + "/completion/continuation", json=context))
    assert result["text"] == "神志清楚。"
    assert result["fact_ids"] == [fact["id"]]
    assert result["provider"] == "fact-template"
    feedback = root + f"/completion/{context['request_id']}/feedback"
    for _ in range(2):
        assert client.post(feedback, json={"action": "accepted"}).status_code == 200
    sections = [{"id": s["id"], "editor_json": s["editor_json"], "bindings": []} for s in doc["sections"]]
    objective = next(s for s in sections if s["id"] == "objective")
    objective["editor_json"] = {"type": "doc", "content": [{"type": "paragraph", "content": [
        {"type": "text", "text": "查体：神志清楚。"}]}]}
    objective["bindings"] = [{"request_id": context["request_id"], "text": result["text"], "fact_ids": result["fact_ids"]}]
    saved = client.put(root, json={"expected_revision": 0, "snapshot_id": context["snapshot_id"], "sections": sections})
    assert saved.status_code == 200, saved.text
    binding = next(s for s in saved.json()["sections"] if s["id"] == "objective")["bindings"][0]
    assert binding["requires_review"] is True and binding["text_present"] is True
    history = client.get(root + "/revisions/1")
    assert history.status_code == 200 and history.json()["sections"] == saved.json()["sections"]
    assert client.get(f"/api/fact-snapshots/{context['snapshot_id']}").json()["facts"][0]["id"] == fact["id"]
    # Another authorized writer must retain the original author's evidence bindings.
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "admin", "password": "demo-change-me"})
    coauthored = client.put(root, json={"expected_revision": 1, "snapshot_id": context["snapshot_id"], "sections": sections})
    assert coauthored.status_code == 200 and coauthored.json()["revision"] == 2
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "doctor", "password": "demo-change-me"})
    assert client.put(root, json={"expected_revision": 0, "snapshot_id": context["snapshot_id"], "sections": sections}).status_code == 409
    assert client.post(root + "/completion/candidates", json={**context, "request_id": str(uuid.uuid4())}).status_code == 409
    with environment() as db:
        assert len(list(db.scalars(select(CompletionFeedback).where(CompletionFeedback.action == "accepted")))) == 1
    assert client.post(feedback, json={"action": "undone"}).status_code == 200
    # A new snapshot is immutable; an old expected head cannot overwrite it.
    assert client.post("/api/fact-snapshots", json={"encounter_id": encounter,
        "expected_version": 0, "fact_ids": []}).status_code == 409


def test_pending_and_foreign_facts_cannot_enter_snapshot(client):
    encounter, doc, _, context = workbench(client, False)
    pending = manual(client, encounter)
    assert client.post("/api/fact-snapshots", json={"encounter_id": encounter,
        "expected_version": 0, "fact_ids": [pending["id"]]}).status_code == 422
    other = next(e for e in client.get("/api/encounters").json()["items"] if e["id"] != encounter)
    foreign = manual(client, other["id"])
    client.post(f"/api/facts/{foreign['id']}/decision", json={"status": "confirmed"})
    assert client.post("/api/fact-snapshots", json={"encounter_id": encounter,
        "expected_version": 0, "fact_ids": [foreign["id"]]}).status_code == 422
    assert client.post(f"/api/encounters/{encounter}/facts", json={"statement": "拟复查", "section": "plan",
        "concept": "复查", "event_state": "ordered"}).status_code == 422
    response = result_line(client.post(f"/api/documents/{doc['id']}/completion/continuation", json=context))
    assert response["text"] == "" and response["status"] == "empty"


def test_candidates_have_no_default_choice_and_require_admin_review(client):
    _, doc, _, context = workbench(client, False)
    root = f"/api/documents/{doc['id']}/completion"
    response = client.post(root + "/candidates", json={**context, "prefix": "神"}).json()
    assert {c["text"] for c in response["candidates"]} == {"神志清楚", "神志不清"}
    assert all(c["replace_chars"] == 1 and c["fact_ids"] == [] for c in response["candidates"])
    assert "selected" not in response
    assert client.post("/api/admin/terms", json={"text": "test"}).status_code == 403
    assert client.post(root + "/candidates", json={**context, "request_id": str(uuid.uuid4()),
        "prefix": "暂未检查神志"}).json()["candidates"] == []
    assert client.post(root + "/candidates", json={**context, "request_id": str(uuid.uuid4()),
        "prefix": "无神"}).json()["candidates"] == []


def test_access_revocation_versions_and_editor_structure(client):
    encounter, doc, fact, context = workbench(client)
    root = f"/api/documents/{doc['id']}"
    sections = [{"id": s["id"], "editor_json": s["editor_json"]} for s in doc["sections"]]
    assert client.put(root, json={"expected_revision": 0, "snapshot_id": context["snapshot_id"],
        "sections": sections[:-1]}).status_code == 422
    sections[0]["editor_json"] = {"type": "doc", "content": [{"type": "html", "text": "<script>"}]}
    assert client.put(root, json={"expected_revision": 0, "sections": sections}).status_code == 422
    client.post("/api/fact-snapshots", json={"encounter_id": encounter, "expected_version": 1, "fact_ids": []})
    assert client.post(root + "/completion/continuation", json=context).status_code == 409
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "other", "password": "demo-change-me"})
    assert client.get(root).status_code == 404
    assert client.get(f"/api/encounters/{encounter}/facts").status_code == 404
    assert client.post(root + "/completion/cancel", json={"editor_session_id": context["editor_session_id"],
        "input_seq": 2, "local_version": 1}).status_code == 404


def test_ghost_waits_over_three_seconds_but_cancellation_stops_provider(client, environment, monkeypatch):
    _, doc, _, context = workbench(client)
    monkeypatch.setenv("TEXT_MODEL_TEMPLATE_DELAY_MS", "3300")
    get_settings.cache_clear()
    start = time.monotonic()
    answer = result_line(client.post(f"/api/documents/{doc['id']}/completion/continuation", json=context))
    assert time.monotonic() - start >= 3.3 and answer["text"] == "神志清楚。"
    monkeypatch.setenv("TEXT_MODEL_TEMPLATE_DELAY_MS", "5000")
    get_settings.cache_clear()

    async def scenario():
        from app.main import app
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver", cookies=client.cookies) as connection:
            body = {**context, "request_id": str(uuid.uuid4()), "input_seq": 2}
            pending = asyncio.create_task(connection.post(f"/api/documents/{doc['id']}/completion/continuation", json=body))
            for _ in range(100):
                await asyncio.sleep(0.02)
                with environment() as db:
                    claimed = db.scalar(select(InferenceSlot.id).where(InferenceSlot.owner_id == body["request_id"]))
                if claimed is not None:
                    break
            else:
                pytest.fail("provider was not started")
            cancelled_at = time.monotonic()
            stopped = await connection.post(f"/api/documents/{doc['id']}/completion/cancel", json={
                "editor_session_id": context["editor_session_id"], "input_seq": 3, "local_version": 2})
            assert stopped.status_code == 200, stopped.text
            answer = result_line(await asyncio.wait_for(pending, 2))
            assert answer["status"] == "cancelled" and answer["text"] == ""
            assert time.monotonic() - cancelled_at < 1
            with environment() as db:
                assert db.get(CompletionRun, body["request_id"]).status == "cancelled"
                assert db.scalar(select(InferenceSlot.id).where(InferenceSlot.owner_id == body["request_id"])) is None
            old = await connection.post(f"/api/documents/{doc['id']}/completion/candidates", json={**body, "request_id": str(uuid.uuid4())})
            assert old.status_code == 409
    asyncio.run(scenario())


def test_candidate_rank_deadline_falls_back_and_shared_admission_is_bounded(client, monkeypatch):
    _, doc, _, context = workbench(client, False)
    root = f"/api/documents/{doc['id']}/completion"
    body = {**context, "prefix": "神"}
    base = client.post(root + "/candidates", json=body).json()
    monkeypatch.setenv("TEXT_MODEL_TEMPLATE_DELAY_MS", "5000")
    get_settings.cache_clear()
    start = time.monotonic()
    ranked = client.post(root + "/rank", json={**body, "request_id": str(uuid.uuid4()),
        "base_request_id": body["request_id"], "remaining_budget_ms": 200}).json()
    assert time.monotonic() - start < 1
    assert ranked["status"] == "timeout" and ranked["candidates"] == base["candidates"]
    owners = [str(uuid.uuid4()) for _ in range(get_settings().text_model_max_concurrency)]
    slots = [registry.acquire_slot(owner) for owner in owners]
    assert all(s is not None for s in slots)
    assert registry.acquire_slot(str(uuid.uuid4())) is None
    for owner, slot in zip(owners, slots, strict=True):
        registry.release_slot(owner, slot)


def test_term_review_scope_alias_and_version_invalidation(client):
    _, doc, _, context = workbench(client, False)
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"username": "admin", "password": "demo-change-me"}).status_code == 200
    term = client.post("/api/admin/terms", json={"department": "内科", "document_types": ["rounds"],
        "sections": ["objective"], "concept": "血压", "trigger": "BP", "text": "血压", "source": "测试词表审核"})
    assert term.status_code == 201, term.text
    assert term.json()["status"] == "pending"
    assert client.post(f"/api/admin/terms/{term.json()['id']}/decision", json={"status": "approved"}).status_code == 200
    version = client.get("/api/terminology").json()["version"]
    assert version > context["term_version"]
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "doctor", "password": "demo-change-me"})
    root = f"/api/documents/{doc['id']}/completion"
    assert client.post(root + "/candidates", json=context).status_code == 409
    result = client.post(root + "/candidates", json={**context, "request_id": str(uuid.uuid4()),
        "prefix": "bp", "term_version": version}).json()
    assert result["candidates"][0]["text"] == "血压" and result["candidates"][0]["replace_chars"] == 2


def test_ghost_abstains_for_family_uncertain_past_and_wrong_section(client):
    encounter, doc, _, context = workbench(client, False)
    ids = []
    for statement, tags in [
        ("家属神志清楚", {"subject": "family"}), ("神志疑似不清", {"certainty": "suspected"}),
        ("昨日神志清楚", {"temporal": "history"}), ("拟复查血压", {"temporal": "future", "event_state": "planned"}),
    ]:
        fact = manual(client, encounter, statement, **tags)
        client.post(f"/api/facts/{fact['id']}/decision", json={"status": "confirmed"})
        ids.append(fact["id"])
    snapshot = client.post("/api/fact-snapshots", json={"encounter_id": encounter, "expected_version": 0, "fact_ids": ids}).json()
    updated = client.put(f"/api/documents/{doc['id']}", json={"expected_revision": 0, "snapshot_id": snapshot["id"],
        "sections": [{"id": s["id"], "editor_json": s["editor_json"]} for s in doc["sections"]]})
    assert updated.status_code == 200
    result = result_line(client.post(f"/api/documents/{doc['id']}/completion/continuation", json={
        **context, "snapshot_id": snapshot["id"], "document_revision": 1}))
    assert not result["text"] and result["status"] == "empty"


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
    extraction = f"/api/rounds/{recording['round_id']}/fact-extractions"
    body = {"revision_id": review["revision_id"]}
    assert client.post(extraction, json=body).status_code == 409
    confirmed = client.post(f"/api/transcripts/{transcript['id']}/confirm", json={"revision_id": review["revision_id"],
        "acknowledged_change_ids": [change["id"] for change in review["changes"]]})
    assert confirmed.status_code == 200, confirmed.text
    first = client.post(extraction, json=body)
    assert first.status_code == 200, first.text
    facts = first.json()["items"]
    assert [fact["statement"] for fact in facts] == ["神志清楚。", "右上肢肌力3级。"]
    assert all(fact["status"] == "pending" and fact["source"]["recording_id"] == recording["id"] for fact in facts)
    assert {f["id"] for f in client.post(extraction, json=body).json()["items"]} == {f["id"] for f in facts}


@pytest.mark.parametrize("bad", [
    {"text": "左上肢肌力5级。", "fact_ids": ["fact"]},
    {"text": "右上肢肌力3级。", "fact_ids": ["other-patient"]},
    {"text": "右上肢肌力3级，已给予药物。", "fact_ids": ["fact"]},
    {"text": "右上肢肌力3级。", "fact_ids": []},
])
def test_model_cannot_change_findings_or_fake_evidence(bad):
    with pytest.raises(ValueError):
        service.validated_result("continuation", bad, [{"text": "右上肢肌力3级。", "fact_ids": ["fact"]}])
    with pytest.raises(ValueError):
        service.validated_result("ranking", {"candidate_ids": ["unreviewed"]}, [{"id": "allowed"}])

