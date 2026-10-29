# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Model-driven medical-record review.

This is separate from `_build_findings` rules. The model receives the record,
history, terms, candidate evidence and a closed code list, and returns findings
with verbatim quotes. Outputs are validated; invalid codes/quotes are dropped.
"""

from __future__ import annotations

import json
import logging

from app.core.config import get_settings
from app.modules.reasonableness import prompts
from app.modules.text_model import structured as text_ai

log = logging.getLogger(__name__)

ALLOWED_CODES = {
    "missing_chief_complaint": ("yellow", "缺主诉"),
    "missing_physical_exam": ("yellow", "缺查体"),
    "triad_missing_exam": ("yellow", "诊断缺少神经系统查体"),
    "triad_missing_imaging": ("yellow", "脑部诊断缺少影像"),
    "history_hypertension_unverified": ("yellow", "既往高血压未测血压"),
    "history_allergy_conflict": ("red", "任何药物过敏与本次用药冲突（含青霉素、头孢等）"),
    "low_fact_support": ("yellow", "事实支持率低"),
    "norm_missing_fields": ("green", "规范章节缺失"),
    "timeline_missing_onset": ("green", "缺少起病时间"),
    "NEW:contrast_allergy": ("red", "造影剂过敏与增强检查冲突"),
    "NEW:anticoagulant_bleeding_conflict": ("red", "活动性出血使用抗凝"),
    "NEW:antiplatelet_periop_not_stopped": ("red", "抗血小板未停即手术"),
    "NEW:dose_route_error": ("red", "剂量/给药途径错误"),
    "NEW:dose_unit_error": ("red", "剂量单位错误"),
    "NEW:identity_mismatch": ("red", "患者身份/住院号不一致"),
    "NEW:surgery_site_mismatch": ("red", "手术侧别与诊断/记录冲突"),
    "NEW:sex_incompatible_diagnosis": ("red", "性别与诊断不符"),
    "NEW:age_duration_mismatch": ("yellow", "年龄与病程矛盾"),
    "NEW:preop_intraop_conflict": ("yellow", "术前/术中诊断冲突"),
    "NEW:procedure_diagnosis_mismatch": ("red", "手术与主诊断不匹配"),
    "NEW:diagnosis_imaging_site_mismatch": ("red", "诊断与影像侧别不符"),
    "NEW:onset_after_admission": ("red", "起病晚于入院"),
    "NEW:event_after_discharge": ("red", "检查/事件晚于出院"),
    "NEW:missing_operation_note": ("yellow", "有手术但缺手术记录"),
    "NEW:missing_present_illness": ("yellow", "缺现病史"),
    "NEW:missing_past_history": ("yellow", "缺既往史"),
    "NEW:missing_discharge_orders": ("yellow", "缺出院医嘱"),
    "NEW:imaging_without_impression": ("yellow", "影像无结论"),
}


def _clip(text, limit):
    value = str(text or "").strip()
    return value[:limit]


def _valid_quote(quote: str, document: str, history: str, evidence: list[dict]) -> bool:
    if not quote:
        return False
    if quote in document or quote in history:
        return True
    return any(quote in str(item.get("quote") or "") for item in evidence)


def review(*, document: str, history: str = "", terms: list[dict] | None = None,
           evidence: list[dict] | None = None, facts: list[dict] | None = None,
           max_findings: int = 10) -> dict:
    settings = get_settings()
    meta = {"mode": "model", "model_id": settings.text_model_name or None,
            "findings": [], "warnings": []}
    if not text_ai.available():
        meta["mode"] = "unavailable"
        meta["warnings"].append("model_unavailable")
        return meta

    evidence = evidence or []
    facts = facts or []
    allowed = dict(ALLOWED_CODES)
    payload = {
        "document": document[:8000],
        "history": history[:3000],
        "terms": [{"std_term": item.get("std_term"), "category": item.get("category"),
                   "negated": bool(item.get("negated")), "kind": item.get("kind")}
                  for item in (terms or [])],
        "facts": [{"text": item.get("text"), "status": item.get("status"),
                   "kind": item.get("kind"), "category": item.get("category")}
                  for item in facts[:40]],
        "allowed_codes": [{"code": code, "default_severity": severity, "description": description}
                          for code, (severity, description) in allowed.items()],
        "evidence": [{"id": item.get("id"), "quote": _clip(item.get("quote"), 500),
                      "heading_path": item.get("heading_path")} for item in evidence[:20]],
        "max_findings": max_findings,
    }
    try:
        raw = text_ai.structured(
            prompts.P4_REVIEW,
            prompts.review_user(json.dumps(payload, ensure_ascii=False)),
            prompts.REVIEW_SCHEMA, name="model_review", max_output_tokens=8192)
    except Exception as exc:  # noqa: BLE001 - explicit failure for model review
        log.warning("模型审查失败：%s", exc)
        meta["mode"] = "failed"
        meta["warnings"].append(f"model_review_failed:{type(exc).__name__}")
        return meta

    items = raw.get("findings") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        meta["mode"] = "failed"
        meta["warnings"].append("model_review_invalid_payload")
        return meta

    allowed_evidence = {str(item.get("id")) for item in evidence if item.get("id")}
    seen = set()
    findings = []
    for item in items:
        if not isinstance(item, dict):
            continue
        code = item.get("code")
        severity = item.get("severity")
        message = _clip(item.get("message"), 500)
        quote = _clip(item.get("quote"), 500)
        if code not in allowed or severity not in ("red", "yellow", "green"):
            meta["warnings"].append("model_review_invalid_code_or_severity")
            continue
        if not message or not _valid_quote(quote, document, history, evidence):
            meta["warnings"].append("model_review_invalid_quote")
            continue
        key = (code, quote)
        if key in seen:
            continue
        seen.add(key)
        evidence_ids = [str(value) for value in (item.get("evidence_ids") or [])
                        if str(value) in allowed_evidence]
        findings.append({"code": code, "severity": severity, "message": message,
                         "quote": quote, "evidence_ids": evidence_ids})
        if len(findings) >= max_findings:
            break
    meta["findings"] = findings
    return meta

