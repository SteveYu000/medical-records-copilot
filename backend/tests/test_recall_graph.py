# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""召回链路图：病名 → 查询 → 命中子块 → 父块/指南。"""

from app.modules.reasonableness import recall_graph


def _run():
    return {"id": "run-1", "state_version": 2, "grade": "良", "total_score": 82,
            "degrade_reason": None}


def _hit(rank, parent_id, score, heading="脑出血"):
    return {"rank": rank, "chunk_id": f"child-{rank}", "parent_id": parent_id,
            "doc_id": "guide", "heading_path": heading, "score": score,
            "content": f"子块 {rank}", "parent_content": "父块"}


def _queries():
    return [
        {"term": "脑出血", "query": "脑出血", "query_kind": "standard", "query_index": 0,
         "hit_count": 2, "error": None, "hits": [_hit(0, "p1", 0.91), _hit(1, "p2", 0.42)]},
        {"term": "脑出血", "query": "自发性脑出血", "query_kind": "retrieval_key", "query_index": 1,
         "hit_count": 1, "error": None, "hits": [_hit(0, "p1", 0.88)]},
    ]


def _guidelines():
    return [{"parent_chunk_id": "p1", "doc_id": "guide", "heading_path": "脑出血指南",
             "relevance": 1.0, "relevance_label": "高度相关", "matched_child_ids": ["child-0"]}]


def test_build_links_run_term_query_hit_and_parent():
    graph = recall_graph.build(run=_run(), queries=_queries(), guidelines=_guidelines(), threshold=0.12)

    ids = {node["id"] for node in graph["nodes"]}
    assert {"run", "term-0", "query-0", "query-1", "hit-0-0", "hit-1-0", "parent-p1", "parent-p2"} <= ids
    edges = {(edge["from"], edge["to"], edge["relation"]) for edge in graph["edges"]}
    assert ("run", "term-0", "contains") in edges
    assert ("term-0", "query-1", "contains") in edges
    assert ("query-1", "hit-1-0", "retrieved_from") in edges
    assert ("hit-1-0", "parent-p1", "references") in edges
    assert "2 个病名" not in graph["summary"]  # one distinct term, two queries
    assert "1 个病名" in graph["summary"] and "2 条查询" in graph["summary"]


def test_build_marks_passed_parent_as_guideline_and_other_as_evidence():
    graph = recall_graph.build(run=_run(), queries=_queries(), guidelines=_guidelines(), threshold=0.12)
    nodes = {node["id"]: node for node in graph["nodes"]}

    assert nodes["parent-p1"]["type"] == "guideline"
    assert nodes["parent-p1"]["similarity"] == 1.0
    assert nodes["parent-p2"]["type"] == "evidence"
    assert "未达阈值" in nodes["parent-p2"]["detail"]


def test_build_includes_query_error_and_web_supplement():
    queries = _queries() + [{"term": "脑出血", "query": "失败查询", "query_kind": "retrieval_key",
                             "query_index": 2, "hit_count": 0, "error": "服务不可用", "hits": []}]
    guidelines = _guidelines() + [{"parent_chunk_id": "web:脑出血", "doc_id": "web:脑出血",
                                   "heading_path": "网络脑出血", "relevance": 0.6,
                                   "relevance_label": "部分相关", "matched_child_ids": []}]
    graph = recall_graph.build(run=_run(), queries=queries, guidelines=guidelines, threshold=0.12)

    nodes = {node["id"]: node for node in graph["nodes"]}
    assert nodes["query-2"]["severity"] == "yellow"
    assert "失败" in nodes["query-2"]["detail"]
    assert nodes["web-1"]["source"] == "web_search"
    assert "网络补充 1 条" in graph["summary"]
    assert "1 条查询失败" in graph["summary"]


def test_build_marks_history_scope():
    queries = _queries() + [{
        "term": "糖尿病", "query": "糖尿病", "query_kind": "standard", "scope": "history",
        "query_index": 0, "hit_count": 1, "error": None, "hits": [_hit(0, "p3", 0.7, "糖尿病指南")],
    }]
    graph = recall_graph.build(run=_run(), queries=queries, guidelines=[], threshold=0.12)

    nodes = {node["id"]: node for node in graph["nodes"]}
    assert any(node["label"] == "糖尿病（既往）" for node in nodes.values())
    assert any("既往召回" in node["detail"] for node in nodes.values() if node["type"] == "query")
    assert "既往 1" in graph["summary"]
    assert "query-history-0" in nodes and nodes["query-history-0"]["type"] == "query"


def test_build_handles_old_run_without_trace():
    graph = recall_graph.build(run=_run(), queries=[], guidelines=[], threshold=0.12)

    assert [node["id"] for node in graph["nodes"]] == ["run"]
    assert "未记录召回链路" in graph["summary"]
