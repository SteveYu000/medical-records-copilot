"""S4 评分：0–1 标度、粗筛、分批评分、多种子聚合、失败回退。"""

import re

from app.core.config import Settings
from app.modules.reasonableness import scoring


def _parents(n: int) -> list[dict]:
    return [{"parent_chunk_id": f"p{i}", "parent_content": f"脑膜瘤 治疗 手术 指南 {i}",
             "heading_path": "脑膜瘤"} for i in range(n)]


def test_heuristic_score_is_normalized_and_labeled():
    score = scoring.heuristic_score("脑膜瘤", "脑膜瘤 治疗 手术 指南 规范", "脑膜瘤")
    assert 0.0 <= score <= 1.0
    assert scoring._label(0.8) == "高度相关"
    assert scoring._label(0.5) == "部分相关"
    assert scoring._label(0.1) == "不相关"


def test_score_parents_without_model_uses_heuristic_and_coarse(monkeypatch):
    monkeypatch.setattr(scoring.text_ai, "available", lambda: False)
    monkeypatch.setattr(scoring, "get_settings", lambda: Settings(review_score_prefilter=5, review_score_batch=2))
    out = scoring.score_parents(_parents(20), "脑膜瘤", samples=3, concurrency=4)
    assert len(out) == 5  # 粗筛 N→M
    assert all(0.0 <= item["relevance"] <= 1.0 for item in out)
    assert [item["relevance"] for item in out] == sorted((item["relevance"] for item in out), reverse=True)


def test_score_parents_scores_in_batches(monkeypatch):
    monkeypatch.setattr(scoring.text_ai, "available", lambda: True)
    monkeypatch.setattr(scoring, "get_settings",
                        lambda: Settings(review_score_prefilter=4, review_score_batch=2, review_score_samples=2))
    calls = {"n": 0}

    def fake_structured(system, user, schema, name=None, seed=None):
        calls["n"] += 1
        indices = [int(m) for m in re.findall(r"\[(\d+)\]", user)]
        return {"scores": [{"index": i, "total": round(0.9 - 0.1 * i, 2), "label": "高度相关"} for i in indices]}

    monkeypatch.setattr(scoring.text_ai, "structured", fake_structured)
    out = scoring.score_parents(_parents(4), "脑膜瘤", samples=2, concurrency=2)
    assert calls["n"] == 4  # 2 批 × 2 种子（整批各一次）
    assert len(out) == 4
    assert out[0]["relevance"] >= out[-1]["relevance"]


def test_score_parents_batch_failure_falls_back_to_per_block(monkeypatch):
    monkeypatch.setattr(scoring.text_ai, "available", lambda: True)
    monkeypatch.setattr(scoring, "get_settings",
                        lambda: Settings(review_score_prefilter=2, review_score_batch=2, review_score_samples=1))

    def fake_structured(system, user, schema, name=None, seed=None):
        if name == "guideline_relevance_batch":
            raise RuntimeError("batch down")
        return {"total": 0.6, "label": "部分相关", "reason": "ok"}

    monkeypatch.setattr(scoring.text_ai, "structured", fake_structured)
    out = scoring.score_parents(_parents(2), "脑膜瘤", samples=1, concurrency=1)
    assert out and all(item["relevance"] == 0.6 for item in out)
