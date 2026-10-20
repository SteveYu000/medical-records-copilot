import time

from sqlalchemy import select

from app.core.config import Settings
from app.modules.documents.models import ClinicalDocument
from app.modules.identity.models import User
from app.modules.patients.models import Encounter
from app.modules.reasonableness import service


def _seed_document(environment, *, text, revision=2):
    with environment.begin() as db:
        doctor = db.scalar(select(User).where(User.username == "doctor"))
        encounter = db.scalar(select(Encounter).where(Encounter.department == doctor.department).limit(1))
        document = ClinicalDocument(
            encounter_id=encounter.id, owner_id=doctor.id, client_key=f"review-{revision}-{time.time_ns()}",
            document_type="admission", revision=revision,
            sections=[{"id": "subjective", "title": "主诉与现病史", "editor_json": {"type": "doc"},
                       "text": text, "bindings": []}],
            pending_note="", updated_at=time.time() - 3600)
        db.add(document)
        db.flush()
        return document.id


def test_reasonableness_review_runs_without_model(client, environment):
    document_id = _seed_document(environment, text="诊断：脑出血。患者诉头痛3小时。")

    result = client.post(f"/api/documents/{document_id}/reasonableness").json()

    assert result["document_id"] == document_id
    assert result["state_version"] == 2
    assert result["grade"] in {"优", "良", "存疑"}
    assert result["degraded"] is True  # 无文本模型 + 无既往病历
    assert result["degrade_reason"] and "model_unavailable" in result["degrade_reason"]
    assert len(result["factor_scores"]) == 6
    assert any(term["std_term"] == "脑出血" for term in result["terms"])
    codes = {finding["code"] for finding in result["findings"]}
    assert "triad_missing_exam" in codes

    latest = client.get(f"/api/documents/{document_id}/reasonableness").json()
    assert latest["id"] == result["id"]


def test_review_returns_exam_comparison(client, environment):
    document_id = _seed_document(
        environment,
        text="查体：神志清，GCS 12分（E3V3M6），左侧瞳孔3.5mm，对光反射迟钝，右上肢肌力Ⅲ级。")

    result = client.post(f"/api/documents/{document_id}/reasonableness").json()

    comparison = result["exam_comparison"]
    assert comparison["status"] in {"ready", "degraded"}
    keys = {item["key"] for item in comparison["items"]}
    assert {"gcs.total", "pupil.left.size", "limb.right.upper"} <= keys
    gcs = next(item for item in comparison["items"] if item["key"] == "gcs.total")
    assert gcs["current"]["status"] == "recorded"
    assert gcs["current"]["source"]["kind"] == "current"
    assert len(comparison["questions"]) <= 3


def test_question_decision_is_persisted(client, environment):
    document_id = _seed_document(environment, text="查体：瞳孔3.5mm，对光反射迟钝。")

    result = client.post(f"/api/documents/{document_id}/reasonableness").json()
    comparison = result["exam_comparison"]
    question = next(item for item in comparison["questions"] if item["target"] == "pupil.size")

    saved = client.patch(
        f"/api/reasonableness/runs/{result['id']}/questions/{question['target']}",
        json={"status": "deferred", "note": "已知情"}).json()
    updated = next(item for item in saved["questions"] if item["target"] == "pupil.size")
    assert updated["status"] == "deferred"
    assert updated["note"] == "已知情"

    latest = client.get(f"/api/documents/{document_id}/reasonableness").json()
    persisted = next(item for item in latest["exam_comparison"]["questions"] if item["target"] == "pupil.size")
    assert persisted["status"] == "deferred"


def test_web_supplement_keeps_web_evidence():
    web = [{"parent_chunk_id": "web:Castleman", "relevance": 0.7}]
    local = [{"parent_chunk_id": "local:1", "relevance": 1.0},
             {"parent_chunk_id": "local:2", "relevance": 0.9}]

    merged = service._merge_web_supplement(web, local, 5)

    assert merged[0]["parent_chunk_id"] == "web:Castleman"
    assert len(merged) == 3


def test_review_returns_rule_evidence_graph(client, environment):
    document_id = _seed_document(environment, text="诊断：脑出血。患者诉头痛3小时。")

    result = client.post(f"/api/documents/{document_id}/reasonableness").json()

    graph = result["evidence_graph"]
    assert graph["mode"] == "rule"
    ids = {node["id"] for node in graph["nodes"]}
    assert any(node["type"] == "finding" for node in graph["nodes"])
    assert any(node["type"] == "rule" for node in graph["nodes"])
    assert all(edge["from"] in ids and edge["to"] in ids for edge in graph["edges"])


def test_reasonableness_is_idempotent_per_version(client, environment):
    document_id = _seed_document(environment, text="诊断：脑梗死。")

    first = client.post(f"/api/documents/{document_id}/reasonableness?force=false").json()
    second = client.post(f"/api/documents/{document_id}/reasonableness?force=false").json()

    assert first["id"] == second["id"]


def test_force_review_replaces_existing_run(client, environment):
    document_id = _seed_document(environment, text="诊断：脑出血。患者诉头痛3小时。")

    first = client.post(f"/api/documents/{document_id}/reasonableness").json()
    second = client.post(f"/api/documents/{document_id}/reasonableness?force=true").json()

    assert first["id"] != second["id"]
    assert second["grade"] in {"优", "良", "存疑"}


def test_scheduler_reviews_due_documents(environment):
    from app.modules.reasonableness import scheduler

    _seed_document(environment, text="诊断：脑积水。")
    reviewed = scheduler.tick(force=True)
    assert reviewed >= 1


def _review_settings():
    return Settings(reasonableness_web_enable=True, reasonableness_web_supplement=False,
                    text_model_provider="disabled", review_min_rrf=0.12)


def _local_guideline():
    return [{
        "parent_chunk_id": "p-local", "doc_id": "guide", "heading_path": "脑出血",
        "parent_content": "脑出血诊疗指南", "matched_child_ids": [], "matched_child_texts": [],
        "queries": ["脑出血"], "score": 0.9, "rank_by_query": {"脑出血": 0},
    }]


def test_review_uses_web_crawler_when_local_guidelines_empty(client, environment, monkeypatch):
    document_id = _seed_document(environment, text="诊断：脑出血。患者诉头痛3小时。")
    monkeypatch.setattr(service, "get_settings", _review_settings)
    monkeypatch.setattr(service.retrieval, "retrieve", lambda *args, **kwargs: [])

    class _Dict:
        def search_entity_descriptions(self, names):
            return {"脑出血": "脑出血是颅内出血。"}

    def _no_embed(texts):
        raise RuntimeError("no embedder")

    monkeypatch.setattr(service.web_search, "dictionary", lambda: _Dict())
    monkeypatch.setattr(service.knowledge, "embed", _no_embed)

    result = client.post(f"/api/documents/{document_id}/reasonableness").json()
    assert result["guidelines"]
    assert result["guidelines"][0]["doc_id"] == "web:a-hospital.com"
    assert result["guidelines"][0]["parent_chunk_id"] == "web:脑出血"
    assert "web_unavailable" not in (result["degrade_reason"] or "")
    assert "no_evidence" not in (result["degrade_reason"] or "")


def test_review_reports_web_unavailable_when_crawler_empty(client, environment, monkeypatch):
    document_id = _seed_document(environment, text="诊断：脑出血。")
    monkeypatch.setattr(service, "get_settings", _review_settings)
    monkeypatch.setattr(service.retrieval, "retrieve", lambda *args, **kwargs: [])

    class _Dict:
        def search_entity_descriptions(self, names):
            return {}

    monkeypatch.setattr(service.web_search, "dictionary", lambda: _Dict())
    result = client.post(f"/api/documents/{document_id}/reasonableness").json()
    assert result["no_evidence"] is True
    assert "web_unavailable" in result["degrade_reason"]
    assert "no_evidence" in result["degrade_reason"]
    assert any(item["code"] == "no_guideline_evidence" for item in result["findings"])


def test_review_does_not_crawl_when_local_guidelines_exist(client, environment, monkeypatch):
    document_id = _seed_document(environment, text="诊断：脑出血。")
    monkeypatch.setattr(service, "get_settings", _review_settings)
    monkeypatch.setattr(service.retrieval, "retrieve", lambda *args, **kwargs: _local_guideline())

    def _unexpected():
        raise AssertionError("本地指南命中时不应抓取网络")

    monkeypatch.setattr(service.web_search, "dictionary", _unexpected)
    result = client.post(f"/api/documents/{document_id}/reasonableness").json()
    assert result["guidelines"][0]["parent_chunk_id"] == "p-local"
    assert all(item["doc_id"] != "web:a-hospital.com" for item in result["guidelines"])
