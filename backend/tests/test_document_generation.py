# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import json

import pytest
from sqlalchemy import func, select, update

from app.modules.clinical_facts import extraction
from app.modules.clinical_facts.models import ClinicalFact
from app.modules.documents.models import ClinicalDocument, DocumentGeneration
from app.modules.documents.service import plain_document
from app.modules.rounds.models import Round


def test_generation_normalizes_draft_and_persists_evidence_without_editing_input(client, environment, monkeypatch):
    from app.core.config import get_settings
    from app.modules.documents import normalization_evidence

    encounter, round_item, document = prepare(client, text="嗯，病人说，神智清楚，右上肢肌力3级啊。拟明日复查CT。")
    settings = get_settings()
    monkeypatch.setattr(settings, "text_model_provider", "http")
    monkeypatch.setattr(settings, "text_model_name", "fixture")
    references = [{"id": f"e{i}", "term": "神志清楚", "text": "规范术语为神志清楚。",
        "source": source, "title": source, "url": "", "reference": str(i)}
        for i, source in enumerate(["knowledge_base", "web_search"])]
    retrieved = []

    def retrieve(terms, excluded):
        retrieved.extend(terms)
        return references, []

    def model(system, user, schema, **kwargs):
        data = json.loads(user)
        if kwargs["name"] == "clinical_fact_extraction":
            return {"facts": [{"id": item["id"], **{key: extraction._classification(item["text"])[key]
                for key in extraction.FIELDS}} for item in data["clauses"]]}
        if kwargs["name"] == "document_wording_proposals":
            return {"edits": [{"unit_id": "0", "original": "神智清楚", "replacement": "神志清楚",
                "kind": "terminology", "reason": "术语同音误词"}]}
        return {"decisions": [{"id": "c0", "supported": True, "reason": "术语核对一致", "evidence": [
            {"evidence_id": item["id"], "quote": "规范术语为神志清楚。"} for item in references]}]}

    monkeypatch.setattr(normalization_evidence, "retrieve", retrieve)
    monkeypatch.setattr(extraction.text_ai, "structured", model)
    response = organize(client, document, round_item)
    assert response.status_code == 200, response.text
    doc = response.json()["document"]
    text = "".join(section["text"] for section in doc["sections"])
    assert "神志清楚，右上肢肌力3级。" in text and "神智" not in text and "嗯" not in text
    assert "拟明日复查CT。" in text
    assert retrieved == ["神志清楚"]
    report = doc["generation"]["normalization"]
    assert len(report["changes"]) == 1 and len(report["evidence"]) == 2
    assert client.get(f"/api/rounds/{round_item['id']}").json()["input_text"] == round_item["input_text"]
    facts = client.get(f"/api/encounters/{encounter['id']}/facts").json()["items"]
    assert any("神智清楚" in fact["statement"] for fact in facts) and all(fact["status"] == "pending" for fact in facts)
    assert client.get(f"/api/documents/{doc['id']}").json()["generation"]["normalization"] == report
    assert organize(client, document, round_item).json()["reused"]
    assert retrieved == ["神志清楚"]
    confirmed = client.post(f"/api/documents/{doc['id']}/confirm", json={"expected_revision": 1, "acknowledged": True})
    assert confirmed.status_code == 200 and "神志清楚" in confirmed.json()["text"]


def test_only_fillers_do_not_produce_empty_clinical_documents(client, environment):
    _, round_item, document = prepare(client, text="嗯。啊。")
    response = organize(client, document, round_item)
    assert response.status_code == 422
    with environment() as db:
        assert db.scalar(select(func.count()).select_from(ClinicalFact)) == 0


def prepare(client, *, key="generation", text="患者诉头痛1天。否认呕吐。右上肢肌力3级。考虑脑出血。拟明日复查头颅CT。", kind="rounds"):
    encounter = client.get("/api/encounters").json()["items"][0]
    round_item = client.post("/api/rounds", json={"encounter_id": encounter["id"], "client_key": key}).json()
    saved = client.put(f"/api/rounds/{round_item['id']}/input", json={"expected_revision": 0,
        "text": text, "occurred_at": "2026-10-20T20:30:00+08:00"})
    assert saved.status_code == 200, saved.text
    document = client.post(f"/api/encounters/{encounter['id']}/documents", json={
        "client_key": key, "document_type": kind, "round_id": round_item["id"]}).json()
    return encounter, saved.json(), document


def organize(client, document, round_item, key="organize"):
    return client.post(f"/api/documents/{document['id']}/organize", json={
        "expected_revision": document["revision"], "expected_input_revision": round_item["input_revision"],
        "request_key": key})


def test_organize_formats_dictation_and_records_changes_without_rewriting_facts(client, environment):
    text = "左上、左上呃呃，下下肢肌力均四加级。八月二日上午九点拟给药零点五克。"
    encounter, round_item, document = prepare(client, text=text)
    response = organize(client, document, round_item)
    assert response.status_code == 200, response.text
    doc = response.json()["document"]
    generated = "\n".join(section["text"] for section in doc["sections"])
    assert "左上、下肢肌力均4+级。" in generated
    assert "8月2日 9:00拟给药0.5g。" in generated
    assert doc["generation"]["normalization"]["changes"]
    assert client.get(f"/api/rounds/{round_item['id']}").json()["input_text"] == text
    facts = client.get(f"/api/encounters/{encounter['id']}/facts").json()["items"]
    for fact in facts:
        source = fact["source"]
        assert text[source["start"]:source["end"]] == fact["statement"]
    assert any("四加级" in fact["statement"] for fact in facts)
    assert client.get(f"/api/documents/{doc['id']}").json()["generation"]["normalization"] == doc["generation"]["normalization"]


@pytest.mark.parametrize("opening,closing", [('“', '”'), ('`', '`')])
def test_generation_does_not_split_quotes_or_keep_a_comma_after_the_colon(client, environment, opening, closing):
    text = f"入院情况（含查体）：，因{opening}左上肢麻木11天余。{closing}入院。"
    encounter, round_item, document = prepare(client, text=text, kind="admission")
    response = organize(client, document, round_item)
    assert response.status_code == 200, response.text
    generated = "\n".join(section["text"] for section in response.json()["document"]["sections"] if section["text"])
    assert generated == text.replace("：，", "：")
    assert "\n" + closing not in generated
    assert client.get(f"/api/rounds/{round_item['id']}").json()["input_text"] == text
    facts = client.get(f"/api/encounters/{encounter['id']}/facts").json()["items"]
    assert len(facts) == 1 and facts[0]["statement"] == text
    assert text[facts[0]["source"]["start"]:facts[0]["source"]["end"]] == text


def test_organize_extracts_pending_facts_and_generates_without_inventing_normal_results(client, environment):
    encounter, round_item, document = prepare(client)
    response = organize(client, document, round_item)
    assert response.status_code == 200, response.text
    result = response.json()
    doc = result["document"]
    assert doc["revision"] == 1 and doc["snapshot_id"] is None and doc["confirmation"] is None
    assert result["generation"]["fact_count"] == 5
    sections = {part["id"]: part["text"] for part in doc["sections"]}
    assert sections["objective"] == "右上肢肌力3级。"
    assert sections["assessment"] == "考虑脑出血。"
    assert sections["plan"] == "拟明日复查头颅CT。"
    assert "瞳孔" not in "".join(sections.values())
    facts = client.get(f"/api/encounters/{encounter['id']}/facts").json()
    assert facts["snapshot"] is None
    assert all(fact["status"] == "pending" for fact in facts["items"])
    for fact in facts["items"]:
        source = fact["source"]
        assert source["round_id"] == round_item["id"] and source["input_revision"] == 1
        assert round_item["input_text"][source["start"]:source["end"]] == fact["statement"]
    with environment() as db:
        assert db.scalar(select(func.count()).select_from(DocumentGeneration)) == 1
    reloaded = client.get(f"/api/documents/{doc['id']}").json()
    assert reloaded["generation"]["id"] == result["generation"]["id"]


@pytest.mark.parametrize("kind", ["admission", "transfer", "discharge"])
def test_organize_respects_selected_template_without_dropping_history(client, kind):
    _, round_item, document = prepare(client, text="既往高血压。头痛1天。意识清楚。拟复查CT。", kind=kind)
    response = organize(client, document, round_item)
    assert response.status_code == 200, response.text
    doc = response.json()["document"]
    assert doc["document_type"] == kind
    text = "".join(part["text"] for part in doc["sections"])
    assert "既往高血压。" in text and "意识清楚。" in text and "拟复查CT。" in text


def test_retry_is_idempotent_and_cannot_replace_later_manual_edits(client, environment):
    _, round_item, document = prepare(client)
    first = organize(client, document, round_item).json()
    again = organize(client, document, round_item)
    assert again.status_code == 200 and again.json()["reused"]
    assert again.json()["document"]["revision"] == 1
    with environment() as db:
        assert db.scalar(select(func.count()).select_from(ClinicalFact)) == 5
    doc = first["document"]
    parts = [{"id": part["id"], "editor_json": part["editor_json"], "bindings": []} for part in doc["sections"]]
    parts[0]["editor_json"] = plain_document("医生后续手工修改。")
    assert client.put(f"/api/documents/{doc['id']}", json={"expected_revision": 1, "snapshot_id": None,
        "sections": parts}).status_code == 200
    assert organize(client, document, round_item).status_code == 409
    assert client.get(f"/api/documents/{doc['id']}").json()["sections"][0]["text"] == "医生后续手工修改。"


@pytest.mark.parametrize("change", ["input", "document"])
def test_changes_during_inference_do_not_overwrite_or_leave_partial_facts(client, environment, monkeypatch, change):
    _, round_item, document = prepare(client)
    original = extraction.extract

    def concurrent_change(sources):
        result = original(sources)
        with environment.begin() as db:
            if change == "input":
                db.execute(update(Round).where(Round.id == round_item["id"])
                           .values(input_revision=2, input_text="并发保存的新输入。"))
            else:
                db.execute(update(ClinicalDocument).where(ClinicalDocument.id == document["id"]).values(revision=1))
        return result

    monkeypatch.setattr(extraction, "extract", concurrent_change)
    response = organize(client, document, round_item)
    assert response.status_code == 409, response.text
    with environment() as db:
        assert db.scalar(select(func.count()).select_from(ClinicalFact)) == 0
        assert db.scalar(select(func.count()).select_from(DocumentGeneration)) == 0


def test_model_only_classifies_server_bound_original_clauses(client, monkeypatch):
    _, round_item, document = prepare(client)
    monkeypatch.setattr(extraction.text_ai, "available", lambda: True)

    def model(system, user, schema, **kwargs):
        clauses = json.loads(user)["clauses"]
        assert len(clauses) == 5 and kwargs["name"] == "clinical_fact_extraction"
        return {"facts": [{"id": clause["id"], "section": "objective", "subject": "patient",
            "temporal": "current", "polarity": "unknown", "certainty": "certain", "event_state": "result"}
            for clause in clauses]}

    monkeypatch.setattr(extraction.text_ai, "structured", model)
    result = organize(client, document, round_item).json()
    assert result["generation"]["extractor"] == "source-bound-model-v1"
    sections = {section["id"]: section["text"] for section in result["document"]["sections"]}
    assert sections["plan"] == "拟明日复查头颅CT。"
    assert "瞳孔" not in "".join(sections.values())


def test_invalid_model_output_falls_back_transparently(client, monkeypatch):
    _, round_item, document = prepare(client)
    monkeypatch.setattr(extraction.text_ai, "available", lambda: True)
    monkeypatch.setattr(extraction.text_ai, "structured", lambda *args, **kwargs: {
        "facts": [{"id": "0", "statement": "瞳孔等大等圆，肌力5级。"}]})
    response = organize(client, document, round_item)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["generation"]["extractor"] == "verbatim-rules-v2" and result["generation"]["warnings"]
    assert "瞳孔" not in "".join(section["text"] for section in result["document"]["sections"])


def test_confirmed_generation_is_immutable_and_changed_sources_require_regeneration(client):
    _, round_item, document = prepare(client)
    doc = organize(client, document, round_item).json()["document"]
    confirmed = client.post(f"/api/documents/{doc['id']}/confirm", json={"expected_revision": 1, "acknowledged": True})
    assert confirmed.status_code == 200, confirmed.text
    changed = client.put(f"/api/rounds/{round_item['id']}/input", json={"expected_revision": 1,
        "text": "患者头痛明显减轻。", "occurred_at": "2026-10-20T20:35:00+08:00"}).json()
    new_doc = organize(client, doc, changed, key="second-generation").json()["document"]
    assert new_doc["revision"] == 2 and new_doc["confirmation"] is None
    export = client.get(f"/api/documents/{doc['id']}/confirmations/{confirmed.json()['id']}/export")
    assert export.text == confirmed.json()["text"] and "头痛明显减轻" not in export.text
    client.put(f"/api/rounds/{round_item['id']}/input", json={"expected_revision": 2,
        "text": "再次修改原文。", "occurred_at": "2026-10-20T20:36:00+08:00"})
    assert client.post(f"/api/documents/{doc['id']}/confirm", json={"expected_revision": 2, "acknowledged": True}).status_code == 409


def test_generation_checks_permissions_and_rejects_empty_input(client):
    _, round_item, document = prepare(client, text="")
    assert organize(client, document, round_item).status_code == 422
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "other", "password": "demo-change-me"})
    assert organize(client, document, round_item).status_code == 404


def test_generation_uses_only_latest_confirmed_recording_revision(client, environment):
    from app.modules.recordings.models import Recording
    from app.modules.review.models import Confirmation, ReviewHead, Revision
    from app.modules.transcription.models import Transcript, TranscriptionJob

    encounter, round_item, document = prepare(client, text="")
    with environment.begin() as db:
        recording = Recording(round_id=round_item["id"], encounter_id=encounter["id"],
            owner_id=document["owner_id"], client_key="audio-source", capture_state="stopped", upload_state="complete")
        db.add(recording)
        db.flush()
        job = TranscriptionJob(recording_id=recording.id, generation=1, status="completed")
        db.add(job)
        db.flush()
        transcript = Transcript(job_id=job.id, recording_id=recording.id, version=1,
            text="原始识别文字。", segments=[], raw_output={}, model="test", model_version="test")
        db.add(transcript)
        db.flush()
        revision_text = "左上、左上呃呃，下下肢肌力均四加级。八月二日上午九点予药五毫克。"
        revision = Revision(transcript_id=transcript.id, number=1, text=revision_text, changes=[], author_id=document["owner_id"])
        db.add(revision)
        db.flush()
        db.add(ReviewHead(transcript_id=transcript.id, revision=1, current_revision_id=revision.id))
        revision_id, recording_id = revision.id, recording.id
    assert organize(client, document, round_item).status_code == 422
    with environment.begin() as db:
        db.add(Confirmation(revision_id=revision_id, actor_id=document["owner_id"], acknowledged_change_ids=[]))
    response = organize(client, document, round_item)
    assert response.status_code == 200, response.text
    doc = response.json()["document"]
    generated = "".join(section["text"] for section in doc["sections"])
    assert "左上、下肢肌力均4+级。" in generated
    assert "8月2日 9:00予药5mg。" in generated
    assert all(change["source"]["kind"] == "transcript_revision" for change in doc["generation"]["normalization"]["changes"])
    with environment() as db:
        assert db.get(Revision, revision_id).text == revision_text
    with environment.begin() as db:
        job = TranscriptionJob(recording_id=recording_id, generation=2, status="completed")
        db.add(job)
        db.flush()
        db.add(Transcript(job_id=job.id, recording_id=recording_id, version=2,
            text="尚未确认的新识别。", segments=[], raw_output={}, model="test", model_version="test"))
    assert organize(client, doc, round_item, key="new-audio").status_code == 422
    assert client.post(f"/api/documents/{doc['id']}/confirm", json={"expected_revision": 1, "acknowledged": True}).status_code == 409
