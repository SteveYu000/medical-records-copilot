"""S4 · 父块相关度评分（0–1）。

流程：
1. 粗筛：按 RAG 稠密相似度（若有 `score`）或启发式，把候选从 N 降到 M（`review_score_prefilter`）。
2. 分批：每批 B 块（`review_score_batch`）一次交给模型整批打分。
3. 采样：每批用多个固定种子各评一次，聚合（去极值均值 + 多数标签 + 方差过大标 low_confidence）。
4. 兜底：某批模型调用失败 → 该批逐块评分；再失败 → 确定性启发式。无模型时全程启发式。
5. 聚合后按 relevance 降序返回（上层取 top-k）。
"""

from __future__ import annotations

import logging
import statistics
from concurrent.futures import ThreadPoolExecutor

from app.core.config import get_settings
from app.modules.reasonableness import prompts, text_ai

logger = logging.getLogger(__name__)

_LABELS = {"高度相关", "部分相关", "不相关"}

SCORE_SCHEMA = {
    "type": "object",
    "properties": {
        "total": {"type": "number"},
        "reason": {"type": "string"},
        "label": {"type": "string", "enum": ["高度相关", "部分相关", "不相关"]},
    },
    "required": ["total", "reason", "label"],
    "additionalProperties": False,
}

BATCH_SCORE_SCHEMA = {
    "type": "object",
    "properties": {
        "scores": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "total": {"type": "number"},
                    "reason": {"type": "string"},
                    "label": {"type": "string", "enum": ["高度相关", "部分相关", "不相关"]},
                },
                "required": ["index", "total"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["scores"],
    "additionalProperties": False,
}

_ACTION_WORDS = ("诊断", "治疗", "检查", "处理", "手术", "用药", "指南", "规范", "推荐", "证据")


def heuristic_score(question: str, parent_content: str, heading_path: str | None) -> float:
    """无模型时的确定性相关度（0–1）。"""
    score = 0.0
    terms = [t for t in question.replace("；", ",").split(",") if t.strip()]
    text = parent_content or ""
    heading = heading_path or ""
    if any(t and t in text for t in terms):
        score += 0.4
    if any(t and t in heading for t in terms):
        score += 0.2
    score += 0.05 * sum(1 for word in _ACTION_WORDS if word in text)
    if len(text) >= 120:
        score += 0.1
    return round(min(1.0, score), 3)


def _label(score: float) -> str:
    if score >= 0.7:
        return "高度相关"
    if score >= 0.4:
        return "部分相关"
    return "不相关"


def _score_once(question: str, parent: dict, seed: int) -> tuple[float, str]:
    raw = text_ai.structured(prompts.P4_SCORE, prompts.score_user(question, parent.get("parent_content", "")),
                             SCORE_SCHEMA, name="guideline_relevance", seed=seed)
    total = max(0.0, min(1.0, float(raw.get("total", 0))))
    label = raw.get("label") if raw.get("label") in _LABELS else _label(total)
    return total, label


def _score_batch(question: str, blocks: list[str], seed: int) -> list[tuple[float, str]]:
    raw = text_ai.structured(prompts.P4_SCORE_BATCH, prompts.score_batch_user(question, blocks),
                             BATCH_SCORE_SCHEMA, name="guideline_relevance_batch", seed=seed)
    by_index: dict[int, tuple[float, str]] = {}
    for item in raw.get("scores", []):
        index = item.get("index")
        if isinstance(index, int):
            total = max(0.0, min(1.0, float(item.get("total", 0))))
            label = item.get("label") if item.get("label") in _LABELS else _label(total)
            by_index[index] = (total, label)
    out: list[tuple[float, str]] = []
    for index, content in enumerate(blocks):
        if index in by_index:
            out.append(by_index[index])
        else:  # 该块模型漏答 → 启发式兜底
            base = heuristic_score(question, content, None)
            out.append((base, _label(base)))
    return out


def _aggregate(scores: list[float], labels: list[str]) -> tuple[float, str, bool]:
    ordered = sorted(scores)
    trimmed = ordered[1:-1] if len(ordered) >= 3 else ordered
    relevance = round(statistics.fmean(trimmed), 3) if trimmed else 0.0
    label = max(set(labels), key=labels.count) if labels else _label(relevance)
    low_confidence = len(scores) >= 3 and statistics.pstdev(scores) > 0.25
    return relevance, label, low_confidence


def _coarse_sort_key(parent: dict) -> float:
    dense = parent.get("score")
    if isinstance(dense, (int, float)):
        return float(dense)
    return heuristic_score("", parent.get("parent_content", ""), parent.get("heading_path"))


def score_parents(parents: list[dict], question: str, samples: int, concurrency: int) -> list[dict]:
    """粗筛 → 分批 → 多种子 → 聚合；按 relevance 降序返回。"""
    if not parents:
        return []
    settings = get_settings()
    seeds = [101, 202, 303, 404, 505, 606, 707, 808, 909][:samples] or [101]
    use_model = text_ai.available()

    candidates = sorted(parents, key=_coarse_sort_key, reverse=True)[: settings.review_score_prefilter]
    batch_size = max(1, settings.review_score_batch)
    batches = [candidates[i:i + batch_size] for i in range(0, len(candidates), batch_size)]

    def evaluate_batch(batch: list[dict]) -> list[dict]:
        scores: list[list[float]] = [[] for _ in batch]
        labels: list[list[str]] = [[] for _ in batch]
        if use_model:
            for seed in seeds:
                try:
                    pairs = _score_batch(question, [b.get("parent_content", "") for b in batch], seed)
                except Exception as exc:  # noqa: BLE001 - 该批失败 → 回退逐块
                    logger.warning("批量评分失败（seed=%s，%d 块）：%s", seed, len(batch), type(exc).__name__)
                    pairs = [_per_block_score(question, b, seed) for b in batch]
                for index, (total, label) in enumerate(pairs):
                    scores[index].append(total)
                    if label:
                        labels[index].append(label)
        out: list[dict] = []
        for index, parent in enumerate(batch):
            if scores[index]:
                relevance, label, low_confidence = _aggregate(scores[index], labels[index])
            else:
                base = heuristic_score(question, parent.get("parent_content", ""), parent.get("heading_path"))
                relevance, label, low_confidence = base, _label(base), True
                scores[index] = [base]
            out.append({**parent, "relevance": relevance, "relevance_label": label,
                        "scores": [round(s, 4) for s in scores[index]], "seeds": seeds,
                        "low_confidence": low_confidence})
        return out

    scored: list[dict] = []
    workers = max(1, min(concurrency, len(batches)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for part in pool.map(evaluate_batch, batches):
            scored.extend(part)
    scored.sort(key=lambda p: (-p["relevance"], p["parent_chunk_id"]))
    return scored


def _per_block_score(question: str, parent: dict, seed: int) -> tuple[float, str]:
    try:
        return _score_once(question, parent, seed)
    except Exception as exc:  # noqa: BLE001 - 单块失败 → 启发式
        logger.warning("单块评分失败（seed=%s）：%s", seed, type(exc).__name__)
        base = heuristic_score(question, parent.get("parent_content", ""), parent.get("heading_path"))
        return base, _label(base)
