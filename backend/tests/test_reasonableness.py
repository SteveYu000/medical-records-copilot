# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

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





def test_review_recall_expands_retrieval_keys(client, environment, monkeypatch):

    document_id = _seed_document(environment, text="诊断：脑出血。患者诉头痛3小时。")

    terms = [{"std_term": "脑出血", "raw_text": "脑出血", "category": "diagnosis", "negated": False,

              "certainty": "confirmed", "kind": "current", "span_start": 0, "span_end": 0,

              "retrieval_keys": ["自发性脑出血", "脑出血 诊疗指南"]}]

    monkeypatch.setattr(service, "_split_terms", lambda *args, **kwargs: terms)

    captured: dict = {}



    def fake_retrieve(queries, topk, doc=None, min_score=None, **kwargs):

        captured["queries"] = queries

        captured["term_map"] = kwargs.get("term_map")

        return []



    monkeypatch.setattr(service.retrieval, "retrieve", fake_retrieve)

    client.post(f"/api/documents/{document_id}/reasonableness")



    assert captured["queries"] == ["脑出血", "自发性脑出血", "脑出血 诊疗指南"]

    assert captured["term_map"] == {"脑出血": "脑出血", "自发性脑出血": "脑出血", "脑出血 诊疗指南": "脑出血"}





def test_review_recall_chain_is_persisted_and_queryable(client, environment, monkeypatch):

    document_id = _seed_document(environment, text="诊断：脑出血。")

    terms = [{"std_term": "脑出血", "raw_text": "脑出血", "category": "diagnosis", "negated": False,

              "certainty": "confirmed", "kind": "current", "span_start": 0, "span_end": 0,

              "retrieval_keys": ["自发性脑出血"]}]

    monkeypatch.setattr(service, "_split_terms", lambda *args, **kwargs: terms)



    def fake_retrieve(queries, topk, doc=None, min_score=None, *, term_map=None, trace=None):

        if trace is not None:

            trace.extend([

                {"query": "脑出血", "term": "脑出血", "query_kind": "standard", "query_index": 0,

                 "error": None, "hits": [{"rank": 0, "chunk_id": "c1", "parent_id": "p1",

                                          "doc_id": "guide", "heading_path": "脑出血指南", "score": 0.9,

                                          "content": "脑出血内容", "parent_content": "父块"}]},

                {"query": "自发性脑出血", "term": "脑出血", "query_kind": "retrieval_key",

                 "query_index": 1, "error": "指南知识库服务不可用", "hits": []},

            ])

        return [{"parent_chunk_id": "p1", "doc_id": "guide", "heading_path": "脑出血指南",

                 "parent_content": "父块", "matched_child_ids": ["c1"],

                 "matched_child_texts": ["脑出血内容"], "queries": ["脑出血"],

                 "score": 0.9, "rank_by_query": {"脑出血": 0}}]



    monkeypatch.setattr(service.retrieval, "retrieve", fake_retrieve)

    result = client.post(f"/api/documents/{document_id}/reasonableness").json()



    chain = client.get(f"/api/reasonableness/runs/{result['id']}/recall").json()

    assert chain["run_id"] == result["id"]

    assert [item["query_kind"] for item in chain["queries"]] == ["standard", "retrieval_key"]

    assert chain["queries"][1]["error"] == "指南知识库服务不可用"

    nodes = {node["id"]: node for node in chain["nodes"]}

    assert {"run", "term-0", "query-0", "hit-0-0", "parent-p1"} <= set(nodes)

    assert nodes["parent-p1"]["type"] == "guideline"

    assert any(edge["relation"] == "references" for edge in chain["edges"])

    assert client.get("/api/reasonableness/runs/missing/recall").status_code == 404





def test_review_persists_agentic_selection_meta(client, environment, monkeypatch):

    document_id = _seed_document(environment, text="诊断：脑出血。")

    terms = [{"std_term": "脑出血", "raw_text": "脑出血", "category": "diagnosis", "negated": False,

              "certainty": "confirmed", "kind": "current", "span_start": 0, "span_end": 0,

              "retrieval_keys": []}]

    monkeypatch.setattr(service, "_split_terms", lambda *args, **kwargs: terms)



    def fake_retrieve(queries, topk, doc=None, min_score=None, *, term_map=None, trace=None):

        return [{"parent_chunk_id": "p1", "doc_id": "guide", "heading_path": "脑出血指南",

                 "parent_content": "脑出血诊疗指南", "matched_child_ids": ["c1"],

                 "matched_child_texts": ["脑出血"], "queries": ["脑出血"],

                 "score": 0.9, "rank_by_query": {"脑出血": 0}}]



    def fake_select(pool, active_terms, limit, settings=None):

        chosen = pool[:1]

        return chosen, {"enabled": True, "mode": "agentic", "model_id": "stub",

                        "candidates": [item["parent_chunk_id"] for item in pool],

                        "selected": [item["parent_chunk_id"] for item in chosen],

                        "reasons": {chosen[0]["parent_chunk_id"]: "直接支持"},

                        "error": None, "duration_ms": 12}



    monkeypatch.setattr(service.retrieval, "retrieve", fake_retrieve)

    monkeypatch.setattr(service.selection, "select_guidelines", fake_select)



    result = client.post(f"/api/documents/{document_id}/reasonableness").json()



    assert result["selection"]["mode"] == "agentic"

    assert result["selection"]["reasons"] == {"p1": "直接支持"}

    assert result["guidelines"][0]["parent_chunk_id"] == "p1"





def test_inconsistency_forces_zero_score():

    findings = [{"severity": "yellow", "factor": "history_consistency",

                 "code": "history_hypertension_unverified"}]

    factors, total, grade = service._factor_scores(findings)

    assert (total, grade) == (0, "存疑")

    assert next(item for item in factors if item["factor"] == "history_consistency")["score"] == 0





def test_red_finding_forces_zero_score():

    findings = [{"severity": "red", "factor": "triad_consistency",

                 "code": "triad_imaging_conflict"}]

    _, total, grade = service._factor_scores(findings)

    assert (total, grade) == (0, "存疑")





def test_missing_field_alone_does_not_zero_score():

    findings = [{"severity": "yellow", "factor": "completeness",

                 "code": "missing_chief_complaint"}]

    _, total, grade = service._factor_scores(findings)

    assert total > 0

    assert grade in {"优", "良", "存疑"}





def test_imaging_quality_warning_does_not_zero_score():

    findings = [{"severity": "yellow", "factor": "triad_consistency",

                 "code": "imaging_degraded"}]

    _, total, _ = service._factor_scores(findings)

    assert total > 0

