"""S4 · 父块相关度并发评分。

同模型、3 个不同随机种子各评一次（`review_score_samples`），并发执行；
去极值取均值，方差过大标 `low_confidence`。无模型时用确定性启发式评分。
"""

from __future__ import annotations

import logging
import statistics
from concurrent.futures import ThreadPoolExecutor

from app.modules.reasonableness import prompts, text_ai

logger = logging.getLogger(__name__)

SCORE_SCHEMA = {
    "type": "object",
    "properties": {
        "diagnosis_match": {"type": "number"},
        "management_relevance": {"type": "number"},
        "evidence_directness": {"type": "number"},
        "authority": {"type": "number"},
        "actionability": {"type": "number"},
        "total": {"type": "number"},
        "reason": {"type": "string"},
        "label": {"type": "string", "enum": ["高度相关", "部分相关", "不相关"]},
    },
    "required": ["total", "reason", "label"],
    "additionalProperties": False,
}

_ACTION_WORDS = ("诊断", "治疗", "检查", "处理", "手术", "用药", "指南", "规范", "推荐", "证据")


def heuristic_score(question: str, parent_content: str, heading_path: str | None) -> float:
    """无模型时的确定性相关度（0–5）。"""
    score = 0.0
    terms = [t for t in question.replace("；", ",").split(",") if t.strip()]
    text = parent_content or ""
    heading = heading_path or ""
    if any(t and t in text for t in terms):
        score += 1.6
    if any(t and t in heading for t in terms):
        score += 1.0
    score += 0.4 * sum(1 for word in _ACTION_WORDS if word in text)
    if len(text) >= 120:
        score += 0.6
    return round(min(5.0, score), 2)


def _label(score: float) -> str:
    if score >= 3.5:
        return "高度相关"
    if score >= 2.0:
        return "部分相关"
    return "不相关"


def _score_once(question: str, parent: dict, seed: int) -> tuple[float, str]:
    raw = text_ai.structured(
        prompts.P4_SCORE,
        prompts.score_user(question, parent.get("parent_content", "")),
        SCORE_SCHEMA,
        name="guideline_relevance",
        seed=seed,
    )
    total = max(0.0, min(5.0, float(raw.get("total", 0))))
    label = raw.get("label") if raw.get("label") in {"高度相关", "部分相关", "不相关"} else _label(total)
    return total, label


def _aggregate(scores: list[float], labels: list[str]) -> tuple[float, str, bool]:
    ordered = sorted(scores)
    trimmed = ordered[1:-1] if len(ordered) >= 3 else ordered
    relevance = round(statistics.fmean(trimmed), 2) if trimmed else 0.0
    label = max(set(labels), key=labels.count) if labels else _label(relevance)
    low_confidence = len(scores) >= 3 and statistics.pstdev(scores) > 1.5
    return relevance, label, low_confidence


def score_parents(parents: list[dict], question: str, samples: int, concurrency: int) -> list[dict]:
    """并发评分并写回每个父块的 relevance 字段。"""
    seeds = [101, 202, 303, 404, 505, 606, 707, 808, 909][:samples]
    use_model = text_ai.available()
    scored: list[dict] = []

    def evaluate(parent: dict) -> dict:
        scores: list[float] = []
        labels: list[str] = []
        if use_model:
            for seed in seeds:
                try:
                    total, label = _score_once(question, parent, seed)
                except Exception as exc:  # noqa: BLE001 - 单次失败用启发式兜底
                    logger.warning("父块评分失败（seed=%s）：%s", seed, type(exc).__name__)
                    total, label = heuristic_score(question, parent.get("parent_content", ""), parent.get("heading_path")), ""
                scores.append(total)
                if label:
                    labels.append(label)
        if not scores:
            base = heuristic_score(question, parent.get("parent_content", ""), parent.get("heading_path"))
            scores, labels = [base] * len(seeds), [_label(base)] * len(seeds)
        relevance, label, low_confidence = _aggregate(scores, labels)
        return {**parent, "relevance": relevance, "relevance_label": label,
                "scores": scores, "seeds": seeds, "low_confidence": low_confidence}

    if not parents:
        return []
    workers = max(1, min(concurrency, len(parents)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        scored = list(pool.map(evaluate, parents))
    return scored
