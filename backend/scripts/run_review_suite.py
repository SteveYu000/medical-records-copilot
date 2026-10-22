# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Run the 50-case review suite and write a reproducible report.

Usage (from backend/):
    python scripts/run_review_suite.py --start 1 --count 10
    python scripts/run_review_suite.py --report-only

The checkpoint makes the run resumable; completed reviews are reused because
execute_review is idempotent per document revision.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from sqlalchemy import select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.db import all_models, session_factory  # noqa: E402
from app.dev_review_suite import CATEGORY_LABELS, SPECS  # noqa: E402
from app.modules.documents.models import ClinicalDocument  # noqa: E402
from app.modules.history import service as history_service  # noqa: E402
from app.modules.identity.models import User  # noqa: E402
from app.modules.patients.models import Encounter  # noqa: E402
from app.modules.reasonableness import service as review_service  # noqa: E402

DATA = BACKEND / "data"
CHECKPOINT = DATA / "review_suite_checkpoint.json"
REPORT_JSON = DATA / "review_suite_report.json"
REPORT_MD = DATA / "review_suite_report.md"


def _load_checkpoint() -> dict:
    if not CHECKPOINT.exists():
        return {"results": {}}
    return json.loads(CHECKPOINT.read_text(encoding="utf-8"))


def _save_checkpoint(payload: dict) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    CHECKPOINT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _document_map() -> dict[str, str]:
    with session_factory()() as db:
        rows = db.execute(
            select(ClinicalDocument, Encounter)
            .join(Encounter, ClinicalDocument.encounter_id == Encounter.id)
            .where(Encounter.external_id.like("review-suite-%-current"))
        ).all()
        return {encounter.external_id.removeprefix("review-suite-").removesuffix("-current"): document.id
                for document, encounter in rows}


def _run_case(spec: dict, document_id: str, force: bool = False) -> dict:
    with session_factory()() as db:
        document = db.get(ClinicalDocument, document_id)
        if document is None:
            raise RuntimeError("文书不存在")
        encounter = db.get(Encounter, document.encounter_id)
        history_available = history_service.history_bundle(db, encounter)["available"] if encounter else False
        actor = db.scalar(select(User).where(User.username == "doctor"))
        try:
            result = review_service.execute_review(db, document, actor.id, force=force)
            db.commit()
        except Exception:
            db.rollback()
            # The scheduler may have won the race; fetch the existing result.
            result = review_service.execute_review(db, document, actor.id, force=force)
            db.commit()
    actual = list(dict.fromkeys(item.get("code") for item in result.get("findings", [])))
    expected = list(dict.fromkeys(spec["expected"]))
    guidelines = result.get("guidelines", [])
    guideline_details = [{
        "doc_id": item.get("doc_id"),
        "source": item.get("source"),
        "source_label": item.get("source_label"),
        "heading_path": item.get("heading_path"),
        "relevance": item.get("relevance"),
        "relevance_label": item.get("relevance_label"),
        "similarity": item.get("similarity"),
        "similarity_label": item.get("similarity_label"),
        "similarity_type": item.get("similarity_type"),
        "similarity_threshold": item.get("similarity_threshold"),
        "low_confidence": item.get("low_confidence"),
    } for item in guidelines]
    provenance = result.get("provenance", {})
    source_counts = provenance.get("guideline_sources") or {
        "knowledge_base": sum(1 for item in guideline_details if item.get("source") == "knowledge_base"),
        "web_search": sum(1 for item in guideline_details if item.get("source") == "web_search"),
    }
    finding_sources = provenance.get("finding_sources") or {
        "hardcoded_rule": sum(1 for item in result.get("findings", [])
                              if item.get("source") != "retrieval_rule"),
        "retrieval_rule": sum(1 for item in result.get("findings", [])
                              if item.get("source") == "retrieval_rule"),
    }
    return {
        "key": spec["key"],
        "index": spec["index"],
        "category": spec["category"],
        "category_label": CATEGORY_LABELS[spec["category"]],
        "label": spec["label"],
        "name": spec["name"],
        "expected": expected,
        "actual": actual,
        "missed": [code for code in expected if code not in actual],
        "extra": [code for code in actual if code not in expected],
        "score": result.get("total_score"),
        "grade": result.get("grade"),
        "degraded": result.get("degraded"),
        "degrade_reason": result.get("degrade_reason"),
        "guidelines": len(guidelines),
        "guideline_details": guideline_details,
        "source_counts": source_counts,
        "finding_sources": finding_sources,
        "model_id": result.get("model_id"),
        "history_available": history_available,
        "factors": result.get("factor_scores", []),
    }


def run(start: int, count: int, force: bool = False) -> None:
    payload = _load_checkpoint()
    results = payload.setdefault("results", {})
    docs = _document_map()
    selected = [spec for spec in SPECS if count <= 0 or start <= spec["index"] < start + count]
    for spec in selected:
        document_id = docs.get(spec["key"])
        if document_id is None:
            results[spec["key"]] = {
                "key": spec["key"], "index": spec["index"], "category": spec["category"],
                "category_label": CATEGORY_LABELS[spec["category"]], "label": spec["label"],
                "name": spec["name"], "expected": spec["expected"], "actual": [],
                "missed": spec["expected"], "extra": [], "score": None, "grade": None,
                "degraded": None, "degrade_reason": None, "guidelines": 0,
                "guideline_details": [], "source_counts": {}, "finding_sources": {}, "model_id": None,
                "history_available": None, "error": "文书未找到",
            }
            print(f"[{spec['index']:02d}] MISSING {spec['label']}", flush=True)
        else:
            print(f"[{spec['index']:02d}] {spec['label']} ...", flush=True)
            try:
                item = _run_case(spec, document_id, force=force)
            except Exception as error:  # noqa: BLE001 - report the failure and continue
                item = {
                    "key": spec["key"], "index": spec["index"], "category": spec["category"],
                    "category_label": CATEGORY_LABELS[spec["category"]], "label": spec["label"],
                    "name": spec["name"], "expected": spec["expected"], "actual": [],
                    "missed": spec["expected"], "extra": [], "score": None, "grade": None,
                    "degraded": None, "degrade_reason": None, "guidelines": 0,
                    "guideline_details": [], "source_counts": {}, "finding_sources": {}, "model_id": None,
                    "history_available": None, "error": str(error),
                }
            else:
                item["error"] = None
            results[spec["key"]] = item
            print(f"    score={item['score']} grade={item['grade']} expected={item['expected']} "
                  f"actual={item['actual']} error={item['error']}", flush=True)
        payload["updated_at"] = datetime.now(timezone.utc).isoformat()
        _save_checkpoint(payload)


def _split_reasons(value: str | None) -> list[str]:
    return [part for part in (value or "").split(",") if part]


def report() -> None:
    payload = _load_checkpoint()
    results = payload.get("results", {})
    rows = [results[spec["key"]] for spec in SPECS if spec["key"] in results]
    if not rows:
        raise SystemExit("没有可汇总的审查结果，请先运行测试批次")

    categories: dict[str, dict] = defaultdict(lambda: {"count": 0, "passed": 0, "scores": []})
    code_stats: dict[str, dict] = defaultdict(lambda: {"expected": 0, "detected": 0, "missed": 0,
                                                       "extra": 0})
    grade_counts = Counter()
    reason_counts = Counter()
    score_bins = Counter()
    guideline_bins = Counter()
    history_available = 0
    errors = 0
    failed = []
    source_totals: Counter = Counter()
    finding_totals: Counter = Counter()
    local_sims: list[float] = []
    web_sims: list[float] = []
    label_counts: Counter = Counter()
    model_ids: Counter = Counter()
    for item in rows:
        category = item["category"]
        categories[category]["count"] += 1
        if item.get("score") is not None:
            categories[category]["scores"].append(item["score"])
        passed = not item["missed"] and not item.get("error")
        if passed:
            categories[category]["passed"] += 1
        else:
            failed.append(item)
        for code in item["expected"]:
            code_stats[code]["expected"] += 1
            if code in item["actual"]:
                code_stats[code]["detected"] += 1
            else:
                code_stats[code]["missed"] += 1
        for code in item["extra"]:
            code_stats[code]["extra"] += 1
        grade_counts[str(item.get("grade") or "无")] += 1
        for reason in _split_reasons(item.get("degrade_reason")):
            reason_counts[reason] += 1
        for source, count in (item.get("source_counts") or {}).items():
            source_totals[source] += count
        for source, count in (item.get("finding_sources") or {}).items():
            finding_totals[source] += count
        for detail in item.get("guideline_details") or []:
            value = detail.get("similarity")
            if value is None:
                value = detail.get("relevance")
            if value is not None:
                (web_sims if detail.get("source") == "web_search" else local_sims).append(value)
            label = detail.get("similarity_label") or detail.get("relevance_label")
            if label:
                label_counts[label] += 1
        if item.get("model_id"):
            model_ids[item["model_id"]] += 1
        score = item.get("score")
        if score is None:
            score_bins["无结果"] += 1
        elif score == 100:
            score_bins["100"] += 1
        elif score >= 90:
            score_bins["90-99"] += 1
        elif score >= 80:
            score_bins["80-89"] += 1
        elif score >= 70:
            score_bins["70-79"] += 1
        else:
            score_bins["<70"] += 1
        guidelines = item.get("guidelines", 0)
        guideline_bins["0" if guidelines == 0 else ("1-4" if guidelines < 5 else "5+")] += 1
        if item.get("history_available"):
            history_available += 1
        if item.get("error"):
            errors += 1

    settings = get_settings()

    def _dist(values: list[float]) -> dict:
        if not values:
            return {"count": 0, "min": None, "median": None, "max": None}
        return {"count": len(values), "min": round(min(values), 3),
                "median": round(median(values), 3), "max": round(max(values), 3)}

    source_summary = {
        "findings": {"hardcoded_rule": finding_totals.get("hardcoded_rule", 0),
                     "retrieval_rule": finding_totals.get("retrieval_rule", 0)},
        "guidelines": {"knowledge_base": source_totals.get("knowledge_base", 0),
                       "web_search": source_totals.get("web_search", 0)},
        "web_search_enabled": bool(settings.reasonableness_web_enable),
        "knowledge_base_similarity": {
            **_dist(local_sims), "method": "RRF rank fusion", "field": "relevance",
            "threshold": settings.review_min_rrf, "labels": dict(label_counts),
        },
        "web_search_similarity": {
            **_dist(web_sims), "method": "embedding cosine", "field": "relevance",
            "threshold": settings.reasonableness_web_sim_threshold,
        },
        "model_ids": dict(model_ids),
    }

    summary = {
        "total_cases": len(rows),
        "passed": sum(1 for item in rows if not item["missed"] and not item.get("error")),
        "failed": len(failed),
        "errors": errors,
        "average_score": round(sum(item["score"] for item in rows if item.get("score") is not None)
                               / max(1, sum(1 for item in rows if item.get("score") is not None)), 1),
        "grade_counts": dict(grade_counts),
        "score_bins": dict(score_bins),
        "guideline_bins": dict(guideline_bins),
        "history_available": history_available,
        "degrade_reasons": dict(reason_counts),
        "categories": {category: {
            "label": CATEGORY_LABELS[category],
            "count": value["count"],
            "passed": value["passed"],
            "failed": value["count"] - value["passed"],
            "average_score": round(sum(value["scores"]) / len(value["scores"]), 1) if value["scores"] else None,
        } for category, value in categories.items()},
        "codes": code_stats,
        "sources": source_summary,
    }
    payload["summary"] = summary
    payload["rows"] = rows
    _save_checkpoint(payload)
    REPORT_JSON.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2),
                           encoding="utf-8")

    web_enabled = bool(settings.reasonableness_web_enable)
    web_count = source_summary["guidelines"]["web_search"]
    web_status = ("未启用" if not web_enabled else
                  ("已触发" if web_count else "已启用但未触发"))
    web_similarity = source_summary["web_search_similarity"]
    web_range = ("—" if not web_similarity["count"]
                 else f"{web_similarity['min']}–{web_similarity['max']}，中位 {web_similarity['median']}")
    lines = [
        "# 50 份病历审查测试报告",
        "",
        f"生成时间：{datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')}",
        f"运行环境：APP_ENV={get_settings().app_env}，文本模型={get_settings().text_model_name}，"
        f"指南检索={'启用' if get_settings().pdf_retrieval_url else '关闭'}",
        "",
        "## 总览",
        "",
        "| 指标 | 数值 |",
        "|---|---|",
        f"| 用例数 | {summary['total_cases']} |",
        f"| 期望规则全部命中 | {summary['passed']} |",
        f"| 存在漏检/异常 | {summary['failed']} |",
        f"| 平均分 | {summary['average_score']} |",
        f"| 有可用既往病历 | {summary['history_available']} |",
        f"| 执行异常 | {summary['errors']} |",
        "",
        "## 数据来源与相似度",
        "",
        "| 来源 | 用途 | 本次数量 | 相似度方法 | 阈值 | 分数范围 |",
        "|---|---|---|---|---|---|",
        f"| 硬编码规则 | 审查发现 | {source_summary['findings']['hardcoded_rule']} | 确定性文本/字段匹配，不计算相似度 | - | 匹配=1.0 |",
        f"| 检索阈值规则 | 无指南依据时的「不知道」 | {source_summary['findings']['retrieval_rule']} | 覆盖门控 | - | - |",
        f"| 本地知识库 RAG | 指南依据 | {source_summary['guidelines']['knowledge_base']} | RRF 名次融合相关度 | {source_summary['knowledge_base_similarity']['threshold']} | "
        f"{source_summary['knowledge_base_similarity']['min']}–{source_summary['knowledge_base_similarity']['max']}，中位 {source_summary['knowledge_base_similarity']['median']} |",
        f"| 网络检索（A+医学百科） | 本地无命中时兜底 | {web_count}（{web_status}） | 向量余弦相似度 | {web_similarity['threshold']} | "
        f"{web_range} |",
        "",
        f"- 文本模型：{get_settings().text_model_name or '未使用'}，仅用于 S1 既往+本次整合和 S2 术语抽取；审查结论全部由硬编码规则生成。",
        f"- 本地知识库相关度标签分布：{json.dumps(source_summary['knowledge_base_similarity']['labels'], ensure_ascii=False)}。"
        "RRF 相关度是名次融合分（0–1），不是单一向量余弦。",
        "- 展示标签与准入阈值是两回事：相关度 ≥0.7 为高度相关，0.4–0.7 为部分相关，<0.4 为不相关；"
        f"{source_summary['knowledge_base_similarity']['threshold']} 是检索准入阈值（低于它才判为无依据）。",
        f"- 网络检索：{web_status}（REASONABLENESS_WEB_ENABLE={'true' if web_enabled else 'false'}），"
        f"本次 {web_count} 条；仅在本地知识库无达到阈值的命中时作为二级兜底。",
        "",
        "## 分类结果",
        "",
        "| 类别 | 用例 | 通过 | 未通过 | 平均分 |",
        "|---|---|---|---|---|",
    ]
    for category, value in summary["categories"].items():
        lines.append(f"| {value['label']} | {value['count']} | {value['passed']} | {value['failed']} | "
                     f"{value['average_score']} |")
    lines += ["", "## 规则检出", "", "| 规则 | 期望病例 | 检出 | 漏检 | 额外触发 |", "|---|---|---|---|---|"]
    for code, value in sorted(code_stats.items(), key=lambda pair: (-pair[1]["expected"], pair[0])):
        lines.append(f"| `{code}` | {value['expected']} | {value['detected']} | {value['missed']} | "
                     f"{value['extra']} |")
    lines += [
        "",
        "## 分数与降级",
        "",
        f"- 分数分布：{json.dumps(summary['score_bins'], ensure_ascii=False)}",
        f"- 分级分布：{json.dumps(summary['grade_counts'], ensure_ascii=False)}",
        f"- 指南条数分布：{json.dumps(summary['guideline_bins'], ensure_ascii=False)}",
        f"- 降级原因：{json.dumps(summary['degrade_reasons'], ensure_ascii=False)}",
        "",
        "## 未通过用例",
        "",
    ]
    if failed:
        lines += ["| # | 类别 | 期望 | 实际 | 分数 | 说明 |", "|---|---|---|---|---|---|"]
        for item in failed:
            note = item.get("error") or f"漏检={item['missed']} 额外={item['extra']}"
            lines.append(f"| {item['index']} | {item['category_label']} | {item['expected']} | "
                         f"{item['actual']} | {item['score']} | {note} |")
    else:
        lines.append("无。")
    lines += ["", "## 全部用例", "",
              "| # | 类别 | 来源（规则/知识库/网络） | 最高相似度 | 期望 | 实际 | 分数 | 分级 | 降级 |",
              "|---|---|---|---|---|---|---|---|---|"]
    for item in rows:
        source_counts = item.get("source_counts") or {}
        finding_sources = item.get("finding_sources") or {}
        source_text = (f"{finding_sources.get('hardcoded_rule', 0)}/"
                       f"{source_counts.get('knowledge_base', 0)}/{source_counts.get('web_search', 0)}")
        sims = [detail.get("similarity") if detail.get("similarity") is not None else detail.get("relevance")
                for detail in item.get("guideline_details") or []]
        sims = [value for value in sims if value is not None]
        max_sim = f"{round(max(sims) * 100)}%" if sims else "-"
        lines.append(f"| {item['index']} | {item['category_label']} | {source_text} | {max_sim} | "
                     f"{item['expected']} | {item['actual']} | {item['score']} | {item['grade']} | "
                     f"{item['degrade_reason'] or '-'} |")
    REPORT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n=== SUMMARY ===")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\n报告：{REPORT_MD}")
    print(f"JSON：{REPORT_JSON}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", type=int, default=1)
    parser.add_argument("--count", type=int, default=0, help="0 表示全部")
    parser.add_argument("--report-only", action="store_true")
    parser.add_argument("--force", action="store_true", help="重算已存在的审查版本")
    args = parser.parse_args()
    if get_settings().app_env == "production":
        raise SystemExit("生产环境禁止运行审查测试套件")
    all_models()
    if args.report_only:
        report()
    else:
        run(args.start, args.count, force=args.force)


if __name__ == "__main__":
    main()
