# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""S3 召回链路：术语 + 检索关键词展开、父块聚合与部分失败容错。"""

import pytest
from fastapi import HTTPException

from app.modules.reasonableness import retrieval


def _term(std_term, keys=()):
    return {"std_term": std_term, "retrieval_keys": list(keys), "kind": "current", "negated": False}


def _no_batch(monkeypatch):
    def unavailable(*args, **kwargs):
        raise AttributeError("batch unavailable")

    monkeypatch.setattr(retrieval.knowledge, "search_many", unavailable)


def test_recall_queries_expands_standard_term_and_retrieval_keys():
    terms = [_term("脑出血", ["自发性脑出血", "脑出血 诊疗指南"]), _term("头痛", ["头痛"])]

    assert retrieval.recall_queries(terms, max_queries=10) == [
        "脑出血", "自发性脑出血", "脑出血 诊疗指南", "头痛"]


def test_recall_queries_dedupes_ignoring_case_and_whitespace():
    terms = [_term("脑出血", [" 脑出血 ", "脑出血"]), _term("MCA"), _term("mca")]

    assert retrieval.recall_queries(terms, max_queries=10) == ["脑出血", "MCA"]


def test_recall_queries_skips_blank_and_oversized_values():
    terms = [_term("脑出血", ["", "   ", "x" * 81, "自发性脑出血"])]

    assert retrieval.recall_queries(terms, max_queries=10) == ["脑出血", "自发性脑出血"]


def test_recall_queries_respects_max_queries():
    terms = [_term("a", ["b", "c", "d"])]

    assert retrieval.recall_queries(terms, max_queries=2) == ["a", "b"]


def test_recall_queries_accepts_plain_strings():
    assert retrieval.recall_queries(["脑出血", "脑出血", "", "头痛"], max_queries=5) == ["脑出血", "头痛"]


def test_recall_plan_keeps_mapping_back_to_standard_term():
    plan = retrieval.recall_plan([_term("脑出血", ["自发性脑出血"])], max_queries=5)

    assert plan == [("脑出血", "脑出血"), ("自发性脑出血", "脑出血")]


def test_retrieve_aggregates_parents_across_expanded_queries(monkeypatch):
    def fake_search(query, topk=5, doc=None, min_score=None):
        return {"results": [{
            "rank": 0, "chunk_id": f"child-{query}", "content": f"{query}内容",
            "parent_id": "p1", "parent_content": "脑出血诊疗指南", "doc_id": "guide",
            "heading_path": "脑出血", "score": 0.8}]}

    monkeypatch.setattr(retrieval.knowledge, "search", fake_search)
    _no_batch(monkeypatch)

    parents = retrieval.retrieve(["脑出血", "自发性脑出血"], 3)

    assert len(parents) == 1
    entry = parents[0]
    assert entry["parent_chunk_id"] == "p1"
    assert entry["queries"] == ["脑出血", "自发性脑出血"]
    assert entry["matched_child_ids"] == ["child-脑出血", "child-自发性脑出血"]
    assert entry["rank_by_query"] == {"脑出血": 0, "自发性脑出血": 0}
    assert entry["score"] == 0.8


def test_retrieve_resolves_expanded_queries_to_standard_term(monkeypatch):
    def fake_search(query, topk=5, doc=None, min_score=None):
        return {"results": [{"rank": 0, "chunk_id": f"child-{query}", "content": "内容",
                             "parent_id": "p1", "score": 0.8}]}

    monkeypatch.setattr(retrieval.knowledge, "search", fake_search)
    _no_batch(monkeypatch)

    parents = retrieval.retrieve(
        ["脑出血", "自发性脑出血"], 3,
        term_map={"脑出血": "脑出血", "自发性脑出血": "脑出血"})

    assert parents[0]["queries"] == ["脑出血", "自发性脑出血"]
    assert parents[0]["rank_by_query"] == {"脑出血": 0}


def test_retrieve_keeps_partial_results_when_one_query_fails(monkeypatch):
    calls = {"count": 0}

    def fake_search(query, topk=5, doc=None, min_score=None):
        calls["count"] += 1
        if calls["count"] == 1:
            raise HTTPException(status_code=503, detail="指南知识库服务不可用")
        return {"results": [{"rank": 0, "chunk_id": "c1", "content": "命中",
                             "parent_id": "p1", "score": 0.5}]}

    monkeypatch.setattr(retrieval.knowledge, "search", fake_search)
    _no_batch(monkeypatch)

    parents = retrieval.retrieve(["脑出血", "自发性脑出血"], 3)

    assert [item["parent_chunk_id"] for item in parents] == ["p1"]


def test_retrieve_raises_when_every_query_fails(monkeypatch):
    def fake_search(*args, **kwargs):
        raise HTTPException(status_code=503, detail="指南知识库服务不可用")

    monkeypatch.setattr(retrieval.knowledge, "search", fake_search)
    _no_batch(monkeypatch)

    with pytest.raises(retrieval.RetrievalUnavailable):
        retrieval.retrieve(["脑出血", "自发性脑出血"], 3)


def test_retrieve_records_per_query_trace(monkeypatch):
    def fake_search(query, topk=5, doc=None, min_score=None):
        return {"results": [{"rank": 0, "chunk_id": f"child-{query}", "content": f"{query}内容",
                             "parent_id": "p1", "parent_content": "父块", "doc_id": "guide",
                             "heading_path": "脑出血", "score": 0.8}]}

    monkeypatch.setattr(retrieval.knowledge, "search", fake_search)
    _no_batch(monkeypatch)
    trace: list[dict] = []

    retrieval.retrieve(["脑出血", "自发性脑出血"], 3,
                       term_map={"脑出血": "脑出血", "自发性脑出血": "脑出血"}, trace=trace)

    assert [step["query_kind"] for step in trace] == ["standard", "retrieval_key"]
    assert [step["term"] for step in trace] == ["脑出血", "脑出血"]
    assert trace[0]["hits"][0]["parent_id"] == "p1"
    assert trace[1]["hits"][0]["content"] == "自发性脑出血内容"


def test_trace_keeps_failed_query_before_raising(monkeypatch):
    def fake_search(*args, **kwargs):
        raise HTTPException(status_code=503, detail="指南知识库服务不可用")

    monkeypatch.setattr(retrieval.knowledge, "search", fake_search)
    _no_batch(monkeypatch)
    trace: list[dict] = []

    with pytest.raises(retrieval.RetrievalUnavailable):
        retrieval.retrieve(["脑出血"], 3, trace=trace)

    assert trace and trace[0]["error"] == "指南知识库服务不可用"


def test_retrieve_uses_one_batch_call(monkeypatch):
    calls: list[list[str]] = []

    def fake_many(queries, topk=5, doc=None, min_score=None):
        calls.append(list(queries))
        return [{"query": query, "results": [{"rank": 0, "chunk_id": f"child-{query}",
                                              "content": "内容", "parent_id": "p1", "score": 0.8}]}
                for query in queries]

    monkeypatch.setattr(retrieval.knowledge, "search_many", fake_many)
    trace: list[dict] = []

    parents = retrieval.retrieve(
        ["脑出血", "自发性脑出血"], 3,
        term_map={"脑出血": "脑出血", "自发性脑出血": "脑出血"}, trace=trace)

    assert calls == [["脑出血", "自发性脑出血"]]
    assert parents[0]["matched_child_ids"] == ["child-脑出血", "child-自发性脑出血"]
    assert parents[0]["rank_by_query"] == {"脑出血": 0}
    assert [step["query"] for step in trace] == ["脑出血", "自发性脑出血"]
