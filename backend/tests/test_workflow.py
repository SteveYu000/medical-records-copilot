from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.main import create_app
from app.schemas import ExtractedEvent, ExtractionResult, GeneratedNote, NoteSection, NoteSentence


def build_client(tmp_path, **settings_overrides):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    settings = Settings(app_demo_auth=True, app_database_url=f"sqlite:///{tmp_path / 'test.db'}",
                        app_task_mode="inline", **settings_overrides)
    app = create_app(settings=settings, session_factory=factory, database_engine=engine)
    return TestClient(app)


def create_visit_with_transcript(client):
    encounter = client.post("/api/encounters", json={"patient_ref": "TEST-001", "department": "全科"}).json()
    transcript = client.post(
        f"/api/encounters/{encounter['id']}/transcripts",
        json={"text": "患者胸痛三天，神志清楚，计划查心电图。"},
    ).json()
    return encounter["id"], transcript["id"]


def test_confirmed_events_only_reach_draft_and_state_version_is_checked(tmp_path):
    with build_client(tmp_path) as client:
        encounter_id, transcript_id = create_visit_with_transcript(client)
        event_url = f"/api/encounters/{encounter_id}/events/manual"
        accepted = client.post(event_url, json={
            "transcript_id": transcript_id, "type": "chief_complaint", "text": "胸痛三天",
            "source_quote": "胸痛三天", "polarity": "positive", "certainty": "confirmed",
        })
        assert accepted.status_code == 200
        accepted_id = accepted.json()["id"]
        rejected = client.post(event_url, json={
            "transcript_id": transcript_id, "type": "physical_exam", "text": "神志清楚",
            "source_quote": "神志清楚", "polarity": "positive", "certainty": "confirmed",
        })
        assert rejected.status_code == 200
        client.patch(f"/api/encounters/{encounter_id}/events/{accepted_id}", json={"review_status": "confirmed"})
        client.patch(f"/api/encounters/{encounter_id}/events/{rejected.json()['id']}", json={"review_status": "rejected"})

        task = client.post(f"/api/encounters/{encounter_id}/drafts").json()
        assert task["status"] == "completed", task["error"]
        draft = client.get(f"/api/encounters/{encounter_id}/drafts").json()[0]
        assert "胸痛三天" in draft["content"]
        assert "神志清楚" not in draft["content"]
        assert draft["evidence_map"][0]["event_ids"] == [accepted_id]

        client.post(f"/api/encounters/{encounter_id}/transcripts", json={"text": "患者状态改变。"})
        confirmation = client.post(
            f"/api/encounters/{encounter_id}/drafts/{draft['id']}/confirm",
            json={"expected_version": draft["version"]},
        )
        assert confirmation.status_code == 409


def test_manual_event_cannot_claim_ordered_without_order_system(tmp_path):
    with build_client(tmp_path) as client:
        encounter_id, transcript_id = create_visit_with_transcript(client)
        response = client.post(f"/api/encounters/{encounter_id}/events/manual", json={
            "transcript_id": transcript_id, "type": "test", "text": "心电图",
            "source_quote": "心电图", "status": "ordered",
        })
        assert response.status_code == 400
        assert "医嘱系统" in response.json()["detail"]


def test_event_requires_exact_transcript_evidence(tmp_path):
    with build_client(tmp_path) as client:
        encounter_id, transcript_id = create_visit_with_transcript(client)
        response = client.post(f"/api/encounters/{encounter_id}/events/manual", json={
            "transcript_id": transcript_id, "type": "allergy", "text": "青霉素过敏",
            "source_quote": "青霉素过敏",
        })
        assert response.status_code == 400
        assert client.get(f"/api/encounters/{encounter_id}/events").json() == []


def test_model_pipeline_requires_review_and_links_note_to_event(tmp_path, monkeypatch):
    class FakeAi:
        model_id = "test-model"

        def extract(self, transcript):
            assert "胸痛三天" in transcript
            return ExtractionResult(events=[ExtractedEvent(
                type="chief_complaint", text="胸痛三天", source_quote="胸痛三天",
                polarity="positive", certainty="confirmed",
            )])

        def generate(self, events):
            return GeneratedNote(sections=[NoteSection(title="主诉", sentences=[NoteSentence(
                text="胸痛三天", evidence_event_ids=[events[0]["id"]],
            )])])

    monkeypatch.setattr("app.services.ApiClinicalAiProvider", lambda settings: FakeAi())
    with build_client(tmp_path, ai_chat_api_key="test-key", ai_chat_model="test-model") as client:
        encounter_id, _ = create_visit_with_transcript(client)
        extracted = client.post(f"/api/encounters/{encounter_id}/extract").json()
        assert extracted["status"] == "completed", extracted["error"]
        event = client.get(f"/api/encounters/{encounter_id}/events").json()[0]
        assert event["review_status"] == "pending"

        before_review = client.post(f"/api/encounters/{encounter_id}/drafts").json()
        assert before_review["status"] == "failed"
        client.patch(f"/api/encounters/{encounter_id}/events/{event['id']}", json={"review_status": "confirmed"})
        generated = client.post(f"/api/encounters/{encounter_id}/drafts").json()
        assert generated["status"] == "completed", generated["error"]
        draft = client.get(f"/api/encounters/{encounter_id}/drafts").json()[0]
        assert draft["model_id"] == "test-model"
        assert draft["evidence_map"][0]["event_ids"] == [event["id"]]


def test_editing_transcript_requires_event_review_again(tmp_path):
    with build_client(tmp_path) as client:
        encounter_id, transcript_id = create_visit_with_transcript(client)
        event = client.post(f"/api/encounters/{encounter_id}/events/manual", json={
            "transcript_id": transcript_id, "type": "chief_complaint", "text": "胸痛三天",
            "source_quote": "胸痛三天",
        }).json()
        client.patch(f"/api/encounters/{encounter_id}/events/{event['id']}", json={"review_status": "confirmed"})
        edited = client.patch(
            f"/api/encounters/{encounter_id}/transcripts/{transcript_id}",
            json={"text": "患者无胸痛，神志清楚。"},
        )
        assert edited.status_code == 200
        events = client.get(f"/api/encounters/{encounter_id}/events").json()
        assert events[0]["review_status"] == "pending"
        stale_review = client.patch(f"/api/encounters/{encounter_id}/events/{event['id']}", json={"review_status": "confirmed"})
        assert stale_review.status_code == 409
        generated = client.post(f"/api/encounters/{encounter_id}/drafts").json()
        assert generated["status"] == "failed"
