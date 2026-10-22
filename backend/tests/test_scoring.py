# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""S4 评分：RRF 名次融合、归一化、排序与标签。"""

from app.modules.reasonableness import scoring


def _parent(parent_id: str, **ranks: int) -> dict:
    return {"parent_chunk_id": parent_id, "parent_content": "", "heading_path": "",
            "rank_by_query": dict(ranks)}


def test_label_by_rank_uses_position_ratio():
    assert [scoring._label_by_rank(i, 5) for i in range(5)] == [
        "高度相关", "高度相关", "部分相关", "部分相关", "不相关"]


def test_rrf_score_parents_fuses_ranks_across_queries():
    parents = [
        _parent("a", q1=0, q2=0),
        _parent("b", q1=1),
        _parent("c", q2=1),
    ]
    out = scoring.rrf_score_parents(parents)
    assert [item["parent_chunk_id"] for item in out] == ["a", "b", "c"]
    assert out[0]["relevance"] == 1.0
    assert out[0]["relevance"] >= out[1]["relevance"] >= out[2]["relevance"]
    assert [item["relevance_label"] for item in out] == ["高度相关", "部分相关", "不相关"]
    assert out[0]["scores"] == [round(1 / 61, 5), round(1 / 61, 5)]
    assert out[0]["seeds"] == []
    assert out[0]["low_confidence"] is False


def test_rrf_score_parents_applies_top_and_relabels():
    parents = [_parent(f"p{i}", q=i) for i in range(5)]
    out = scoring.rrf_score_parents(parents, top=3)
    assert [item["parent_chunk_id"] for item in out] == ["p0", "p1", "p2"]
    assert [item["relevance_label"] for item in out] == ["高度相关", "部分相关", "不相关"]


def test_rrf_score_parents_handles_missing_ranks():
    parents = [_parent("empty"), _parent("hit", q=0)]
    out = scoring.rrf_score_parents(parents)
    assert [item["parent_chunk_id"] for item in out] == ["hit", "empty"]
    assert out[0]["relevance"] == 1.0
    assert out[1]["relevance"] == 0.0
    assert out[1]["relevance_label"] == "不相关"


def test_rrf_score_parents_empty_input():
    assert scoring.rrf_score_parents([]) == []


def test_relabel_by_position_after_filtering():
    items = [{"parent_chunk_id": "a"}, {"parent_chunk_id": "b"}, {"parent_chunk_id": "c"}]
    scoring.relabel_by_position(items)
    assert [item["relevance_label"] for item in items] == ["高度相关", "部分相关", "不相关"]
