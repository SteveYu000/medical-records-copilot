# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""S3.5 语义选择：白名单、限额、空结果与失败回退。"""

from types import SimpleNamespace

import pytest

from app.modules.reasonableness import selection


def _settings(enabled=True):
    return SimpleNamespace(review_agentic_rerank_enabled=enabled, review_rerank_timeout_seconds=20,
                           text_model_name="stub-model")


def _pool(size=5):
    return [{"parent_chunk_id": f"p{index}", "relevance": 1.0 - index * 0.1,
             "parent_content": f"指南内容 {index}", "heading_path": f"章节 {index}",
             "doc_id": "guide", "matched_child_texts": [f"命中 {index}"]}
            for index in range(size)]


def _terms():
    return [{"std_term": "脑出血", "category": "diagnosis", "negated": False,
             "certainty": "confirmed", "kind": "current"}]


def _enable(monkeypatch, result):
    monkeypatch.setattr(selection.text_ai, "available", lambda: True)
    monkeypatch.setattr(selection.text_ai, "structured", lambda *args, **kwargs: result)


def test_disabled_returns_rrf_top(monkeypatch):
    monkeypatch.setattr(selection.text_ai, "available", lambda: True)
    monkeypatch.setattr(selection.text_ai, "structured",
                        lambda *args, **kwargs: pytest.fail("should not call model"))

    chosen, meta = selection.select_guidelines(_pool(), _terms(), 2, settings=_settings(False))

    assert [item["parent_chunk_id"] for item in chosen] == ["p0", "p1"]
    assert meta["mode"] == "rrf"
    assert meta["enabled"] is False


def test_model_unavailable_returns_rrf(monkeypatch):
    monkeypatch.setattr(selection.text_ai, "available", lambda: False)

    chosen, meta = selection.select_guidelines(_pool(), _terms(), 2, settings=_settings(True))

    assert [item["parent_chunk_id"] for item in chosen] == ["p0", "p1"]
    assert meta["mode"] == "rrf"


def test_agentic_filters_hallucinated_ids_and_limits(monkeypatch):
    _enable(monkeypatch, {"selections": [
        {"parent_chunk_id": "p0", "supports": ["脑出血"], "reason": "直接支持"},
        {"parent_chunk_id": "ghost", "supports": ["脑出血"], "reason": "不存在"},
        {"parent_chunk_id": "p0", "supports": ["脑出血"], "reason": "重复"},
        {"parent_chunk_id": "p3", "supports": ["脑出血"], "reason": "部分支持"},
        {"parent_chunk_id": "p4", "supports": ["脑出血"], "reason": "超出上限"},
    ]})

    chosen, meta = selection.select_guidelines(_pool(), _terms(), 2, settings=_settings(True))

    assert [item["parent_chunk_id"] for item in chosen] == ["p0", "p3"]
    assert meta["mode"] == "agentic"
    assert meta["reasons"] == {"p0": "直接支持", "p3": "部分支持"}
    assert meta["selected"] == ["p0", "p3"]


def test_empty_selection_is_respected(monkeypatch):
    _enable(monkeypatch, {"selections": []})

    chosen, meta = selection.select_guidelines(_pool(), _terms(), 2, settings=_settings(True))

    assert chosen == []
    assert meta["mode"] == "agentic"
    assert meta["selected"] == []
    assert meta["error"] is None


def test_all_hallucinated_falls_back(monkeypatch):
    _enable(monkeypatch, {"selections": [
        {"parent_chunk_id": "ghost", "supports": [], "reason": "不存在"}]})

    chosen, meta = selection.select_guidelines(_pool(), _terms(), 2, settings=_settings(True))

    assert [item["parent_chunk_id"] for item in chosen] == ["p0", "p1"]
    assert meta["mode"] == "rrf_fallback"


def test_invalid_payload_falls_back(monkeypatch):
    _enable(monkeypatch, {"items": []})

    chosen, meta = selection.select_guidelines(_pool(), _terms(), 2, settings=_settings(True))

    assert [item["parent_chunk_id"] for item in chosen] == ["p0", "p1"]
    assert meta["mode"] == "rrf_fallback"
    assert meta["error"] == "invalid_selection"


def test_model_exception_falls_back(monkeypatch):
    monkeypatch.setattr(selection.text_ai, "available", lambda: True)

    def explode(*args, **kwargs):
        raise TimeoutError("timeout")

    monkeypatch.setattr(selection.text_ai, "structured", explode)

    chosen, meta = selection.select_guidelines(_pool(), _terms(), 2, settings=_settings(True))

    assert [item["parent_chunk_id"] for item in chosen] == ["p0", "p1"]
    assert meta["mode"] == "rrf_fallback"
    assert meta["error"] == "TimeoutError"


def test_empty_pool_returns_empty(monkeypatch):
    monkeypatch.setattr(selection.text_ai, "available", lambda: True)

    chosen, meta = selection.select_guidelines([], _terms(), 5, settings=_settings(True))

    assert chosen == []
    assert meta["mode"] == "rrf"
    assert meta["candidates"] == []
