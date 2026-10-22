# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""S4 · 父块相关度评分：RRF（Reciprocal Rank Fusion）。

把每个「病名 query」的检索结果看作一个有序列表，按名次融合：

    rrf(parent) = Σ_q 1 / (k + rank_q(parent) + 1)

- 只依赖名次，不依赖各检索器的分数尺度，天然适合融合多 query / 多检索器。
- `relevance` 归一化到 0–1（相对理论最大值）用于展示；
- `relevance_label` 按融合后的名次给出（前 1/3 高度相关，其次部分相关，其余不相关）。
"""

from __future__ import annotations

RRF_K = 60


def _label(score: float) -> str:
    if score >= 0.7:
        return "高度相关"
    if score >= 0.4:
        return "部分相关"
    return "不相关"


def _label_by_rank(position: int, total: int) -> str:
    if total <= 0:
        return "不相关"
    ratio = (position + 1) / total
    if ratio <= 0.4:
        return "高度相关"
    if ratio <= 0.8:
        return "部分相关"
    return "不相关"


def relabel_by_position(items: list[dict]) -> list[dict]:
    """按最终展示列表的名次重新标注相关度（过滤/截断后调用）。"""
    total = len(items)
    for position, item in enumerate(items):
        item["relevance_label"] = _label_by_rank(position, total)
    return items


def rrf_score_parents(parents: list[dict], k: int = RRF_K, top: int | None = None) -> list[dict]:
    """按 RRF 融合多个 query 的父子块检索结果，按融合分降序返回（可按 top 截断后再定标签）。"""
    if not parents:
        return []
    queries = {query for parent in parents for query in (parent.get("rank_by_query") or {})}
    max_possible = (len(queries) / (k + 1)) if queries else 0.0

    scored: list[dict] = []
    for parent in parents:
        ranks = parent.get("rank_by_query") or {}
        contributions = [1.0 / (k + int(rank) + 1) for rank in ranks.values()]
        raw = sum(contributions)
        relevance = round(min(1.0, raw / max_possible), 4) if max_possible else 0.0
        scored.append({**parent, "_rrf": raw, "relevance": relevance,
                       "scores": [round(value, 5) for value in contributions]})

    scored.sort(key=lambda item: (-item["_rrf"], item["parent_chunk_id"]))
    if top is not None:
        scored = scored[:top]
    total = len(scored)
    for position, parent in enumerate(scored):
        parent["relevance_label"] = _label_by_rank(position, total)
        parent["seeds"] = []
        parent["low_confidence"] = False
        parent.pop("_rrf", None)
    return scored
