import importlib.util
import math
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "benchmark_rag_architectures.py"
spec = importlib.util.spec_from_file_location("rag_ab_benchmark", SCRIPT)
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


def test_queries_do_not_leak_expected_defect_labels_or_history():
    case = {"facts": [
        {"text": "脑梗死", "kind": "current", "category": "diagnosis", "status": "confirmed"},
        {"text": "肿瘤", "kind": "history", "category": "diagnosis", "status": "confirmed"},
        {"text": "脑出血", "kind": "current", "category": "diagnosis", "status": "pending"},
        {"text": " 脑梗死 ", "kind": "current", "category": "diagnosis", "status": "confirmed"}],
        "gold": {"expected_checks": [{"code": "allergy"}]}, "patch": [{"text": "青霉素过敏"}]}
    assert benchmark.make_queries(case) == ["脑梗死"]


def test_no_query_is_not_silently_replaced_with_gold():
    with pytest.raises(ValueError, match="no_supported_query"):
        benchmark.make_queries({"facts": [], "gold": {"code": "missing_exam"}})


def test_metrics_penalize_missing_slots_and_use_the_full_judged_pool():
    result = benchmark.ranking_metrics(["weak", "direct"], {"weak": 1, "direct": 3, "unreturned": 2})
    assert result["precision@5"] == .2
    assert result["pool_recall@5"] == .5
    assert result["mrr@5"] == .5
    expected = (1 + 7 / math.log2(3)) / (7 + 3 / math.log2(3) + 1 / math.log2(4))
    assert result["ndcg@5"] == pytest.approx(expected)


def test_unjudged_candidates_are_not_treated_as_irrelevant():
    with pytest.raises(ValueError, match="unjudged"):
        benchmark.ranking_metrics(["unknown"], {"known": 3})


def test_absent_relevance_has_no_defined_recall_or_ndcg():
    result = benchmark.ranking_metrics(["irrelevant"], {"irrelevant": 0})
    assert result["ndcg@5"] is None
    assert result["pool_recall@5"] is None


def test_judge_requires_literal_source_quote_and_complete_ids():
    candidates = [{"parent_id": "p1", "excerpt": "脑梗死患者需要进行临床评估。"}]
    good = {"judgments": [{"parent_id": "p1", "grade": 3, "quote": "脑梗死患者需要进行临床评估。", "reason": "直接相关"}]}
    assert benchmark.validate_judgments(good, candidates)["p1"]["grade"] == 3
    with pytest.raises(ValueError, match="incomplete"):
        benchmark.validate_judgments({"judgments": []}, candidates)
    good["judgments"][0]["quote"] = "来源中没有出现的医学结论"
    with pytest.raises(ValueError, match="unsupported"):
        benchmark.validate_judgments(good, candidates)


@pytest.mark.parametrize("payload", [
    {"results": [{"index": 0, "relevance_score": .8}]},
    {"results": [{"index": 0, "relevance_score": .8}, {"index": 0, "relevance_score": .7}]},
    {"results": [{"index": 0, "relevance_score": float("nan")}, {"index": 1, "relevance_score": .7}]},
])
def test_invalid_rerank_responses_cannot_become_silent_zero_scores(payload):
    with pytest.raises(ValueError):
        benchmark.validate_rerank_response(payload, 2)


def test_quantile_interpolates_instead_of_nearest_rank():
    assert benchmark.quantile([10, 20, 30, 40], .95) == pytest.approx(38.5)


def test_repeated_case_variants_share_labels_and_changed_evidence_invalidates_cache():
    candidate = {"parent_id": "p1", "excerpt": "用于检索评测的指南文本"}
    pools = [{"case_id": case_id, "queries": ["脑梗死"], "candidates": [candidate]}
             for case_id in ["C-0001", "C-0001-variant"]]
    groups = benchmark.judgment_groups(pools, "judge", "provider")
    assert len(groups) == 1
    assert len(next(iter(groups.values()))) == 2
    changed = [{**pools[0], "candidates": [{**candidate, "excerpt": "证据已经更改"}]}]
    assert set(groups).isdisjoint(benchmark.judgment_groups(changed, "judge", "provider"))
    assert set(groups).isdisjoint(benchmark.judgment_groups(pools, "different-judge", "provider"))
