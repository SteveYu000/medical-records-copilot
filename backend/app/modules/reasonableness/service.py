# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""病历合理性审查流水线（S1–S6）与持久化。



- S1 病历整合：既往 + 本次 → 统一事实集

- S2 病名拆分：JSON 标准术语 + 原文 span

- S3 RAG 父子块检索：子块命中（高亮）+ 父块回溯

- S4 父块相关度评分：RRF（跨病名/检索器名次融合）

- S5 Top-5 父块融入审查模板

- S6 审查输出：分级提示 + 合理度评分



无模型/无检索时透明降级，保证端到端可运行；`degraded`/`degrade_reason` 显式标注。

"""



from __future__ import annotations



import logging

import re

import time



from sqlalchemy import delete, select



from app.core.config import get_settings

from app.modules.audit.service import audit

from app.modules.clinical_facts.models import ClinicalFact

from app.modules.documents.models import ClinicalDocument

from app.modules.documents.service import require_document

from app.modules.history import service as history_service

from app.modules.imaging import service as imaging_service

from app.modules.knowledge import service as knowledge

from app.modules.patients.models import Encounter

from app.modules.reasonableness import (

    evidence_graph,

    exam_comparison,

    model_review,

    prompts,

    recall_graph,

    retrieval,

    scoring,

    selection,

    web_search,

)

from app.modules.reasonableness.models import (

    ReasonablenessFinding,

    ReasonablenessGuideline,

    ReasonablenessRecallQuery,

    ReasonablenessRun,

    ReasonablenessTerm,

)

from app.modules.text_model import structured as text_ai



log = logging.getLogger(__name__)



FACTORS = ("timeline", "completeness", "triad_consistency",

           "history_consistency", "fact_support", "norm_conformance")

FACTOR_WEIGHTS = {"timeline": 0.15, "completeness": 0.20, "triad_consistency": 0.20,

                  "history_consistency": 0.15, "fact_support": 0.15, "norm_conformance": 0.15}

SEVERITY_PENALTY = {"red": 45, "yellow": 20, "green": 5}

# 一票否决：诊断—查体—影像或既往—本次出现不一致即判 0 分。

# 影像质量降级只是证据可用性提示，不属于病历内容不一致，不触发清零。

INCONSISTENCY_FACTORS = {"triad_consistency", "history_consistency"}

INCONSISTENCY_EXEMPT_CODES = {"imaging_degraded"}



# 神经外科高频病名/症状/操作（按长度优先匹配）

DISEASE_TERMS = (

    "蛛网膜下腔出血", "硬膜下血肿", "硬膜外血肿", "脑挫裂伤", "动静脉畸形", "胶质母细胞瘤",

    "三叉神经痛", "面肌痉挛", "下肢深静脉血栓", "颅内感染", "脑膜瘤", "听神经瘤", "垂体瘤",

    "胶质瘤", "星形细胞瘤", "室管膜瘤", "髓母细胞瘤", "脑转移瘤",

    "脑出血", "脑梗死", "脑缺血", "颅脑损伤", "颅内肿瘤", "脑积水", "脑疝", "脑膜炎", "脑脓肿",

    "癫痫", "动脉瘤", "帕金森", "高血压", "糖尿病", "冠心病", "肺炎", "肺栓塞",

    "头痛", "头晕", "呕吐", "抽搐", "意识障碍", "开颅",

)

PROCEDURES = ("开颅",)

SYMPTOMS = ("头痛", "头晕", "呕吐", "抽搐", "意识障碍")



INTEGRATE_SCHEMA = {

    "type": "object",

    "properties": {

        "facts": {"type": "array", "items": {"type": "object", "properties": {

            "text": {"type": "string"}, "kind": {"type": "string", "enum": ["history", "current"]},

            "quote": {"type": "string"}}, "required": ["text", "kind", "quote"], "additionalProperties": False}},

        "conflicts": {"type": "array", "items": {"type": "string"}},

    },

    "required": ["facts"], "additionalProperties": False,

}



TERMS_SCHEMA = {

    "type": "object",

    "properties": {

        "terms": {"type": "array", "items": {"type": "object", "properties": {

            "std_term": {"type": "string"}, "raw_text": {"type": "string"},

            "category": {"type": "string", "enum": ["diagnosis", "symptom", "syndrome", "past_disease", "complication", "procedure"]},

            "negated": {"type": "boolean"},

            "certainty": {"type": "string", "enum": ["confirmed", "suspected", "unknown"]},

            "kind": {"type": "string", "enum": ["history", "current"]},

            "retrieval_keys": {"type": "array", "items": {"type": "string"}}},

            "required": ["std_term", "category", "kind"], "additionalProperties": False}},

    },

    "required": ["terms"], "additionalProperties": False,

}





def _document_text(document) -> str:

    parts = [section.get("text", "") for section in document.sections if section.get("text")]

    if document.pending_note:

        parts.append(document.pending_note)

    return "\n".join(parts).strip()





def _category(term: str, kind: str) -> str:

    if term in PROCEDURES:

        return "procedure"

    if term in SYMPTOMS:

        return "symptom"

    if kind == "history":

        return "past_disease"

    return "diagnosis"





def _rule_terms(text: str, kind: str) -> list[dict]:

    terms = []

    for term in DISEASE_TERMS:

        for match in re.finditer(re.escape(term), text or ""):

            start, end = match.start(), match.end()

            window = text[max(0, start - 4):start]

            negated = bool(re.search(r"无|否认|未见|不伴|阴性|未", window))

            suspected = bool(re.search(r"疑似|待排|考虑", window))

            terms.append({

                "std_term": term, "raw_text": term, "category": _category(term, kind),

                "negated": negated, "certainty": "suspected" if suspected else "confirmed",

                "kind": kind, "span_start": start, "span_end": end, "retrieval_keys": [term],

            })

    return terms





def _integrate(current_text: str, history_text: str, timeline: list[dict] | None = None,

               warnings: list[str] | None = None) -> dict:

    settings = get_settings()

    if text_ai.available():

        try:

            return text_ai.structured(

                prompts.P1_INTEGRATE,

                prompts.integrate_user(history_text, current_text, timeline,

                                       examples=settings.text_model_examples_enabled),

                INTEGRATE_SCHEMA, name="case_integration",

                max_output_tokens=settings.text_model_max_output_tokens)

        except Exception:  # noqa: BLE001 - 模型失败回退规则

            if warnings is not None:

                warnings.append("model_fallback:case_integration")

    elif warnings is not None:

        warnings.append("model_unavailable")

    if timeline:

        facts = [{"text": f"{str(item.get('admitted_at') or '')[:10]} "

                           f"{item.get('department') or ''}：{item.get('text') or ''}".strip(),

                  "kind": "history", "quote": (item.get("text") or "").strip()}

                 for item in timeline if (item.get("text") or "").strip()]

    else:

        facts = [{"text": line.strip(), "kind": "history", "quote": line.strip()}

                 for line in history_text.splitlines() if line.strip()]

    facts += [{"text": line.strip(), "kind": "current", "quote": line.strip()}

              for line in current_text.splitlines() if line.strip()]

    return {"facts": facts, "conflicts": []}





def _split_terms(current_text: str, history_text: str,

                 warnings: list[str] | None = None) -> list[dict]:

    settings = get_settings()

    if text_ai.available():

        try:

            result = text_ai.structured(

                prompts.P2_TERMS,

                prompts.terms_user(current_text + "\n" + history_text,

                                   examples=settings.text_model_examples_enabled),

                TERMS_SCHEMA, name="diagnosis_terms",

                max_output_tokens=settings.text_model_max_output_tokens)

            terms = []

            for item in result.get("terms", []):

                if not item.get("std_term"):

                    continue

                terms.append({"std_term": item["std_term"], "raw_text": item.get("raw_text", item["std_term"]),

                              "category": item.get("category", "diagnosis"), "negated": bool(item.get("negated")),

                              "certainty": item.get("certainty", "unknown"), "kind": item.get("kind", "current"),

                              "span_start": 0, "span_end": 0, "retrieval_keys": item.get("retrieval_keys") or [item["std_term"]]})

            if terms:

                # The model is not reliable for low-frequency terms; merge the

                # deterministic rule terms so triad checks never depend on a

                # single model response.

                known = {(item["std_term"], item["kind"]) for item in terms}

                for item in _rule_terms(history_text, "history") + _rule_terms(current_text, "current"):

                    if (item["std_term"], item["kind"]) not in known:

                        terms.append(item)

                        known.add((item["std_term"], item["kind"]))

                return terms

        except Exception:  # noqa: BLE001

            if warnings is not None:

                warnings.append("model_fallback:diagnosis_terms")

    elif warnings is not None:

        warnings.append("model_unavailable")

    return _rule_terms(history_text, "history") + _rule_terms(current_text, "current")





def _build_findings(current_text: str, history_text: str, terms: list[dict], facts: list[dict],

                    imaging: list[dict] | None = None) -> list[dict]:

    findings: list[dict] = []

    imaging = imaging or []

    confirmed_imaging = [item for item in imaging if item.get("status") == "confirmed"]



    def add(code, severity, factor, message, suggestion=None, evidence=None):

        findings.append({"code": code, "severity": severity, "factor": factor, "message": message,

                         "suggestion": suggestion, "evidence": evidence or [], "location": None,

                         "highlight_start": None, "highlight_end": None})



    # 1. 完整性：主诉/查体

    if not re.search(r"主诉", current_text):

        add("missing_chief_complaint", "yellow", "completeness", "未记录主诉（症状+时长）。",

            "请补写主诉，含主要症状与持续时间。")

    if not re.search(r"神志|意识|瞳孔|肌力|GCS|查体", current_text):

        add("missing_physical_exam", "yellow", "completeness", "未记录神经系统查体。",

            "请补记意识/GCS、瞳孔、肌力等必查查体。")



    # 2. 诊断—查体—影像三方一致

    diagnoses = [t["std_term"] for t in terms if t["kind"] == "current" and t["category"] == "diagnosis" and not t["negated"]]

    if diagnoses and not re.search(r"瞳孔|意识|GCS|神志", current_text):

        add("triad_missing_exam", "yellow", "triad_consistency",

            f"诊断含「{diagnoses[0]}」，但缺少对应神经系统查体。",

            "脑部病变须记录意识/GCS、瞳孔、肌力。", [{"kind": "current", "ref": "document", "quote": diagnoses[0]}])

    text_imaging = bool(re.search(r"CT|MRI|磁共振|CTA|MRA|DSA|脑血管造影|影像|头颅",

                                  current_text, re.I))

    neuro_diagnosis = any(d in current_text for d in ("脑出血", "脑梗死", "颅脑损伤"))

    if neuro_diagnosis and not confirmed_imaging and not text_imaging:

        add("triad_missing_imaging", "yellow", "triad_consistency",

            "诊断涉及脑血管/颅脑病变，但未见已确认的影像依据。",

            "请补充头颅 CT/MRI 所见与结论，并在影像输入中由医生确认。")

    if neuro_diagnosis and confirmed_imaging:

        studies_text = "\n".join(

            f"{item.get('findings') or ''}\n{item.get('impression') or ''}" for item in confirmed_imaging)

        for term, conflict_pattern in (("脑出血", r"未见.{0,6}出血|无出血|排除.{0,4}出血"),

                                       ("脑梗死", r"未见.{0,6}梗死|无梗死|排除.{0,4}梗死")):

            if term not in current_text:

                continue

            matched = next((item for item in confirmed_imaging

                            if re.search(conflict_pattern,

                                         f"{item.get('findings') or ''} {item.get('impression') or ''}")), None)

            if matched:

                quote = (matched.get("impression") or matched.get("findings") or "")[:200]

                add("triad_imaging_conflict", "red", "triad_consistency",

                    f"诊断含「{term}」，但已确认影像结论未支持该诊断，需立即核对。",

                    "请核对影像结论与诊断，确认是否为术后改变、不同时间点或报告录入错误。",

                    [{"kind": "imaging", "ref": matched.get("id"), "quote": quote}])

                break

        if not studies_text.strip():

            add("imaging_degraded", "yellow", "triad_consistency",

                "已确认的影像记录没有可用的所见/印象文本。",

                "请重新分析或补充影像结论后再作为审查依据。")

        elif any(item.get("degraded") or item.get("quality") in {"poor", "unusable"}

                 for item in confirmed_imaging):

            first = next(item for item in confirmed_imaging

                         if item.get("degraded") or item.get("quality") in {"poor", "unusable"})

            add("imaging_degraded", "yellow", "triad_consistency",

                "部分已确认影像为降级/低质量结果，不能作为确定性依据。",

                "请核对影像质量，必要时重新上传或人工补充报告。",

                [{"kind": "imaging", "ref": first.get("id"),

                  "quote": (first.get("impression") or first.get("findings") or "")[:200]}])



    # 3. 既往—本次一致性

    if "高血压" in history_text and not re.search(r"血压", current_text):

        add("history_hypertension_unverified", "yellow", "history_consistency",

            "既往有高血压，本次未见血压记录。", "请补记本次血压并与既往对照。")

    if "青霉素" in history_text and "青霉素" in current_text:

        # red 仅用于**高度错误嫌疑**（明确矛盾/患者信息不符）：既往过敏 vs 本次用药。

        add("history_allergy_conflict", "red", "history_consistency",

            "既往青霉素过敏，本次病历出现青霉素相关用药——高度错误嫌疑，可能构成用药错误。",

            "请立即核对用药与过敏史，确认无过敏冲突后再提交。",

            [{"kind": "history", "ref": "history", "quote": "青霉素"}])



    # 4. 事实—证据支持率

    if facts:

        confirmed = sum(1 for f in facts if f.get("status") == "confirmed")

        if confirmed / len(facts) < 0.5:

            add("low_fact_support", "yellow", "fact_support",

                f"已确认事实占比偏低（{confirmed}/{len(facts)}）。", "请先核对并确认临床事实再成文。")



    # 5. 书写规范符合度

    required = ("主诉", "现病史", "查体", "诊断")

    missing = [name for name in required if name not in current_text]

    if missing and len(missing) < len(required):

        add("norm_missing_fields", "green", "norm_conformance", f"书写规范强制项缺失：{'、'.join(missing)}。",

            "按书写规范补齐强制章节。")



    # 6. 时间线：章节顺序自洽的弱检查

    if diagnoses and not re.search(r"起病|发病|小时|天|周|月|年", current_text):

        add("timeline_missing_onset", "green", "timeline", "未记录起病/病程时间要素。",

            "请补充起病时间与病程演进。")

    return findings





def _factor_scores(findings: list[dict]) -> tuple[list[dict], int, str]:

    settings = get_settings()

    factors = []

    total = 0.0

    for factor in FACTORS:

        penalty = sum(SEVERITY_PENALTY[f["severity"]] for f in findings if f["factor"] == factor)

        score = max(0, 100 - penalty)

        factors.append({"factor": factor, "score": score,

                        "reason": "无相关提示" if score == 100 else f"命中 {sum(1 for f in findings if f['factor'] == factor)} 条提示"})

        total += score * FACTOR_WEIGHTS[factor]



    # 一票否决：任一红色提示，或诊断—查体—影像/既往—本次出现不一致，

    # 总分直接归零；影像质量降级等可用性提示不计入。

    inconsistent = [

        item for item in findings

        if item.get("severity") == "red"

        or (item.get("factor") in INCONSISTENCY_FACTORS

            and item.get("code") not in INCONSISTENCY_EXEMPT_CODES)

    ]

    if inconsistent:

        blocked = {item["factor"] for item in inconsistent}

        for factor in factors:

            if factor["factor"] in blocked:

                factor["score"] = 0

                factor["reason"] = "存在不一致，直接判 0 分"

        return factors, 0, "存疑"



    total_score = int(round(total))

    grade = "优" if total_score >= settings.reasonableness_grade_good else (

        "良" if total_score >= settings.reasonableness_grade_fair else "存疑")

    return factors, total_score, grade





def interval_for(department: str) -> int:

    settings = get_settings()

    mapping = {}

    for pair in settings.review_interval_by_department.split(","):

        if ":" in pair:

            key, _, value = pair.partition(":")

            if value.strip().isdigit():

                mapping[key.strip()] = int(value.strip())

    return mapping.get(department, settings.review_interval_seconds)





def execute_review(db, document, actor_id: str | None, *, force: bool = False) -> dict:

    settings = get_settings()

    existing = db.scalar(select(ReasonablenessRun).where(

        ReasonablenessRun.document_id == document.id,

        ReasonablenessRun.state_version == document.revision))

    if existing and not force:

        return build_view(db, existing)

    previous_comparison = existing.exam_comparison if existing else None

    if existing:

        # 同一版本重算：先移除旧结果，避免唯一约束冲突（document_id, state_version）。

        for model in (ReasonablenessFinding, ReasonablenessGuideline, ReasonablenessRecallQuery,

                      ReasonablenessTerm):

            db.execute(delete(model).where(model.run_id == existing.id))

        db.delete(existing)

        db.flush()



    encounter = db.get(Encounter, document.encounter_id)

    current_text = _document_text(document)

    baseline_status = "ok"

    try:

        history_bundle = history_service.history_bundle(db, encounter)

        history_text = history_bundle["text"]

        history_timeline = history_bundle.get("timeline") or []

    except Exception as exc:  # noqa: BLE001 - 历史读取失败按不可用降级

        log.warning("读取既往病历失败：%s", exc)

        history_bundle = {"items": []}

        history_text = ""

        history_timeline = []

        baseline_status = "unavailable"

    facts = list(db.scalars(select(ClinicalFact).where(

        ClinicalFact.encounter_id == document.encounter_id)))

    fact_dicts = [{"id": f.id, "statement": f.statement, "status": f.status} for f in facts]

    comparison = None

    if settings.exam_comparison_enabled:

        try:

            baseline_docs = exam_comparison.same_encounter_baseline(db, document)

            baseline_docs += list(history_bundle.get("items", []))

            comparison = exam_comparison.build(

                current_text=current_text, current_facts=facts,

                baseline_docs=baseline_docs, baseline_status=baseline_status,

                current_document=document)

            comparison = _carry_question_state(comparison, previous_comparison)

        except Exception as exc:  # noqa: BLE001 - 对照失败不阻断审查

            log.warning("关键查体对照生成失败：%s", exc)

            comparison = {"status": "unavailable", "items": [], "questions": []}



    model_warnings: list[str] = []

    integrated = _integrate(current_text, history_text, history_timeline, warnings=model_warnings)

    current_joined = "\n".join(f["text"] for f in integrated.get("facts", []) if f.get("kind") == "current") or current_text

    history_joined = "\n".join(f["text"] for f in integrated.get("facts", []) if f.get("kind") == "history") or history_text

    terms = _split_terms(current_joined, history_joined, warnings=model_warnings)



    reasons = []

    for warning in dict.fromkeys(model_warnings):

        if warning not in reasons:

            reasons.append(warning)

    if not text_ai.available() and "model_unavailable" not in reasons:

        reasons.append("model_unavailable")

    if not history_text:

        reasons.append("history_unavailable")



    guidelines: list[dict] = []

    recall_trace: list[dict] = []

    history_trace: list[dict] = []

    history_evidence: dict | None = None

    selection_result: dict | None = None

    no_evidence = False

    active_terms = [t for t in terms if t["kind"] == "current" and not t["negated"]]

    query_terms = [t["std_term"] for t in active_terms]

    query = "；".join(dict.fromkeys(query_terms)) or current_text[:120]

    recall_plan = retrieval.recall_plan(active_terms, max_queries=settings.review_recall_max_queries)

    recall_queries = [item for item, _term in recall_plan]

    if recall_queries:

        try:

            # 一级：本地指南 RAG 召回 → RRF 融合 → **按 RRF 相关度阈值过滤**；

            # 全部低于阈值时进入二级：网络爬虫检索；仍无 → 「不知道」。

            term_map = {item: term for item, term in recall_plan}

            parents = retrieval.retrieve(recall_queries, settings.review_topk_children,

                                         term_map=term_map, trace=recall_trace)

            scored = scoring.rrf_score_parents(parents) if parents else []

            pool = [item for item in scored if item["relevance"] >= settings.review_min_rrf

                    ][:settings.review_rerank_candidates]

            selected, selection_result = selection.select_guidelines(

                pool, active_terms, settings.review_top_parents, settings=settings)

            guidelines = scoring.relabel_by_position(selected)

            diagnosis_terms = [t["std_term"] for t in terms if t["kind"] == "current" and not t["negated"]

                               and t["category"] in ("diagnosis", "past_disease")]

            if not diagnosis_terms:

                diagnosis_terms = [t["std_term"] for t in terms if t["kind"] == "current" and not t["negated"]]

            web_items: list[dict] = []

            if settings.reasonableness_web_enable and settings.reasonableness_web_supplement and diagnosis_terms:

                web_items = _web_guidelines(diagnosis_terms, query)

                if web_items:

                    guidelines = _merge_web_supplement(web_items, guidelines, settings.review_top_parents)

            if not guidelines:

                if settings.reasonableness_web_enable and not web_items:

                    guidelines = _web_guidelines(query_terms, query)

                if not guidelines:

                    reasons.append("web_unavailable")

                if not guidelines:

                    no_evidence = True

        except retrieval.RetrievalUnavailable:

            reasons.append("retrieval_unavailable")



    history_terms = [t for t in terms if t["kind"] == "history" and not t["negated"]]

    history_plan = retrieval.recall_plan(

        history_terms, max_queries=min(settings.review_recall_max_queries, 8))

    history_queries = [item for item, _term in history_plan]

    if history_queries:

        try:

            history_term_map = {item: term for item, term in history_plan}

            history_parents = retrieval.retrieve(

                history_queries, settings.review_topk_children,

                term_map=history_term_map, trace=history_trace)

            history_scored = scoring.rrf_score_parents(history_parents) if history_parents else []

            history_selected = [

                item for item in history_scored if item["relevance"] >= settings.review_min_rrf

            ][:settings.review_top_parents]

            history_evidence = {

                "queries": history_queries,

                "guidelines": [{

                    "parent_chunk_id": item.get("parent_chunk_id"),

                    "doc_id": item.get("doc_id"),

                    "heading_path": item.get("heading_path"),

                    "relevance": item.get("relevance"),

                    "relevance_label": item.get("relevance_label"),

                    "matched_child_ids": item.get("matched_child_ids", []),

                    "matched_child_texts": item.get("matched_child_texts", []),

                } for item in history_selected],

                "error": None,

            }

        except retrieval.RetrievalUnavailable:

            history_evidence = {"queries": history_queries, "guidelines": [],

                                "error": "retrieval_unavailable"}



    imaging_studies: list[dict] = []

    try:

        imaging_studies = imaging_service.review_bundle(db, document.encounter_id)

    except Exception as exc:  # noqa: BLE001 - imaging evidence is optional

        log.warning("读取影像证据失败：%s", exc)

        reasons.append("imaging_unavailable")

    findings = _build_findings(current_text, history_text, terms, fact_dicts, imaging=imaging_studies)

    if settings.model_review_enabled:

        model_evidence = [{"id": f"g{index}", "quote": str(item.get("parent_content") or "")[:500],

                           "heading_path": item.get("heading_path")}

                          for index, item in enumerate(guidelines)]

        model_result = model_review.review(

            document=current_text, history=history_text, terms=terms,

            evidence=model_evidence, facts=fact_dicts,

            max_findings=settings.model_review_max_findings)

        if model_result.get("mode") != "model":

            reasons.append("model_review_unavailable")

        existing_codes = {item.get("code") for item in findings}

        for item in model_result.get("findings", []):

            if item.get("code") in existing_codes:

                continue

            evidence_list = [

                {"kind": "knowledge_base", "ref": evidence_id,

                 "quote": next((entry["quote"] for entry in model_evidence if entry["id"] == evidence_id), "")}

                for evidence_id in item.get("evidence_ids", [])

            ]

            findings.append({"code": item["code"], "severity": item["severity"],

                             "factor": "model_review", "message": item["message"],

                             "suggestion": "", "evidence": evidence_list})

            existing_codes.add(item["code"])

    if no_evidence:

        reasons.append("no_evidence")

        findings.append({"code": "no_guideline_evidence", "severity": "yellow", "factor": "fact_support",

                         "message": f"未检索到 RRF 相关度不低于 {settings.review_min_rrf} 的指南依据，无法据指南给出结论（不知道）。",

                         "suggestion": "请补充更明确的诊断/检查信息，或人工查阅指南。",

                         "evidence": [], "location": None, "highlight_start": None, "highlight_end": None})

    factors, total_score, grade = _factor_scores(findings)

    graph = evidence_graph.generate(current_text=current_text, history_text=history_text,

                                    findings=findings, terms=terms, guidelines=guidelines,

                                    history_available=bool(history_text), score=total_score, grade=grade,

                                    imaging=imaging_studies)



    run = ReasonablenessRun(encounter_id=document.encounter_id, document_id=document.id,

                            state_version=document.revision, total_score=total_score, grade=grade,

                            factor_scores=factors, evidence_graph=graph, degraded=bool(reasons),

                            degrade_reason=",".join(reasons) or None,

                            model_id=settings.text_model_name or None, scored_at=time.time(),

                            exam_comparison=comparison, selection=selection_result,

                            history_timeline=history_timeline or None,

                            history_evidence=history_evidence,

                            imaging_evidence=imaging_studies or None)

    db.add(run)

    db.flush()

    for scope, trace in (("current", recall_trace), ("history", history_trace)):

        for step in trace:

            db.add(ReasonablenessRecallQuery(

                run_id=run.id, scope=scope, term=str(step.get("term") or "")[:80],

                query=str(step.get("query") or "")[:120],

                query_kind=str(step.get("query_kind") or "standard")[:16],

                query_index=int(step.get("query_index") or 0),

                hit_count=len(step.get("hits") or []),

                error=str(step["error"])[:200] if step.get("error") else None,

                hits=step.get("hits") or [],

            ))

    for term in terms:

        db.add(ReasonablenessTerm(run_id=run.id, **term))

    for item in guidelines:

        db.add(ReasonablenessGuideline(run_id=run.id, parent_chunk_id=item["parent_chunk_id"],

                                       doc_id=item.get("doc_id"), heading_path=item.get("heading_path"),

                                       parent_content=item.get("parent_content", "")[:8000],

                                       matched_child_ids=item.get("matched_child_ids", []),

                                       matched_child_texts=item.get("matched_child_texts", []),

                                       relevance=item["relevance"], relevance_label=item["relevance_label"],

                                       scores=item.get("scores", []), seeds=item.get("seeds", []),

                                       low_confidence=item.get("low_confidence", False)))

    for finding in findings:

        db.add(ReasonablenessFinding(run_id=run.id, **finding))

    audit(db, actor_id, "reasonableness_scored", "reasonableness_run", run.id,

          document_id=document.id, total_score=total_score, grade=grade,

          finding_count=len(findings), degraded=bool(reasons))

    db.flush()

    return build_view(db, run)





def _cosine(a: list[float], b: list[float]) -> float:

    import math



    if not a or not b:

        return 0.0

    dot = sum(x * y for x, y in zip(a, b, strict=False))

    norm_a = math.sqrt(sum(x * x for x in a))

    norm_b = math.sqrt(sum(y * y for y in b))

    return dot / (norm_a * norm_b) if norm_a and norm_b else 0.0





def _merge_web_supplement(web: list[dict], local: list[dict], limit: int = 5) -> list[dict]:

    """Keep at most two web items, then fill the rest from local guidelines."""

    merged: list[dict] = []

    seen: set[str] = set()

    for item in (web[:2] + local):

        key = item.get("parent_chunk_id") or f"{item.get('doc_id')}:{item.get('heading_path')}"

        if key in seen:

            continue

        seen.add(key)

        merged.append(item)

        if len(merged) >= limit:

            break

    return scoring.relabel_by_position(merged)





def _web_guidelines(query_terms: list[str], query: str) -> list[dict]:

    """二级检索（网络爬虫，移植 HyKGE search_web）：抓病名在 A+医学百科的摘要，

    按“查询—摘要”相似度阈值过滤后作为指南依据；无 embedder 时不过滤、保留全部。"""

    settings = get_settings()

    names = list(dict.fromkeys(t for t in query_terms if t and t.strip()))

    names = names[: settings.reasonableness_web_max_entities]

    descriptions = web_search.dictionary().search_entity_descriptions(names)

    if not descriptions:

        return []



    threshold = settings.reasonableness_web_sim_threshold

    similarity: dict[str, float] = {}

    try:

        vectors = knowledge.embed([query, *descriptions.values()])

    except Exception as exc:  # noqa: BLE001 - 无 embedder 时退化为不过滤

        log.warning("二级检索向量化失败，跳过相似度过滤：%s", exc)

        vectors = []

    if len(vectors) == len(descriptions) + 1:

        query_vec = vectors[0]

        for (name, _text), vector in zip(descriptions.items(), vectors[1:], strict=False):

            similarity[name] = _cosine(query_vec, vector)



    items: list[dict] = []

    for name, text in descriptions.items():

        score = similarity.get(name)

        if score is not None and score < threshold:

            continue

        items.append({

            "parent_chunk_id": f"web:{name}",

            "doc_id": "web:a-hospital.com",

            "heading_path": f"A+医学百科 · {name}",

            "parent_content": text,

            "matched_child_ids": [],

            "matched_child_texts": [text],

            "relevance": round(score, 3) if score is not None else 0.0,

            "relevance_label": scoring._label(score) if score is not None else "网络来源",

            "scores": [round(score, 4)] if score is not None else [],

            "seeds": [],

            "low_confidence": score is None,

        })

    items.sort(key=lambda item: item["relevance"], reverse=True)

    return items[: settings.review_top_parents]





def _similarity_label(value: float) -> str:

    if value >= 0.7:

        return "高度相关"

    if value >= 0.4:

        return "部分相关"

    return "不相关"





def build_view(db, run: ReasonablenessRun) -> dict:

    settings = get_settings()

    terms = db.scalars(select(ReasonablenessTerm).where(ReasonablenessTerm.run_id == run.id)).all()

    guidelines = db.scalars(select(ReasonablenessGuideline).where(ReasonablenessGuideline.run_id == run.id)

                            .order_by(ReasonablenessGuideline.relevance.desc())).all()

    findings = db.scalars(select(ReasonablenessFinding).where(ReasonablenessFinding.run_id == run.id)).all()



    guideline_rows = _rows(guidelines)

    local_count = web_count = 0

    for row in guideline_rows:

        is_web = (row.get("doc_id") or "").startswith("web:")

        if is_web:

            web_count += 1

        else:

            local_count += 1

        row["source"] = "web_search" if is_web else "knowledge_base"

        row["source_label"] = "网络检索（A+医学百科）" if is_web else "本地知识库检索"

        row["similarity"] = row.get("relevance")

        row["similarity_label"] = ("未评分" if is_web and not row.get("scores")

                                   else _similarity_label(row.get("relevance") or 0.0))

        row["similarity_type"] = (

            "cosine_embedding" if is_web and row.get("scores") else

            "unavailable" if is_web else "rrf_rank_fusion"

        )

        row["similarity_threshold"] = (settings.reasonableness_web_sim_threshold if is_web

                                       else settings.review_min_rrf)



    term_rows = _rows(terms)

    finding_rows = _rows(findings)

    graph = run.evidence_graph or evidence_graph.rule_graph(

        findings=finding_rows, terms=term_rows, guidelines=guideline_rows,

        history_available="history_unavailable" not in (run.degrade_reason or ""),

        score=run.total_score, grade=run.grade, imaging=run.imaging_evidence or [])

    finding_sources = {"hardcoded_rule": 0, "retrieval_rule": 0, "model_review": 0}

    for row in finding_rows:

        if row.get("factor") == "model_review":

            row["source"] = "model_review"

            row["source_label"] = "AI 文本审查"

            row["similarity"] = None

            row["similarity_type"] = "model_review"

        else:

            retrieval_rule = row.get("code") == "no_guideline_evidence"

            row["source"] = "retrieval_rule" if retrieval_rule else "hardcoded_rule"

            row["source_label"] = "检索阈值规则" if retrieval_rule else "硬编码规则"

            row["similarity"] = None if retrieval_rule else 1.0

            row["similarity_type"] = "coverage_gate" if retrieval_rule else "deterministic_match"

        finding_sources[row["source"]] += 1



    return {"id": run.id, "encounter_id": run.encounter_id, "document_id": run.document_id,

            "state_version": run.state_version, "total_score": run.total_score, "grade": run.grade,

            "factor_scores": run.factor_scores, "degraded": run.degraded, "degrade_reason": run.degrade_reason,

            "model_id": run.model_id, "scored_at": run.scored_at,

            "no_evidence": "no_evidence" in (run.degrade_reason or ""),

            "provenance": {

                "findings_engine": ("hybrid_rule_and_model" if settings.model_review_enabled

                                    else "hardcoded_rule_engine"),

                "model_review_enabled": bool(settings.model_review_enabled),

                "finding_sources": finding_sources,

                "guideline_sources": {"knowledge_base": local_count, "web_search": web_count},

                "similarity": {

                    "knowledge_base": {"method": "RRF rank fusion", "field": "relevance",

                                       "range": [0, 1], "threshold": settings.review_min_rrf},

                    "web_search": {"method": "embedding cosine", "field": "relevance",

                                   "range": [-1, 1], "threshold": settings.reasonableness_web_sim_threshold},

                    "hardcoded_rule": {"method": "deterministic exact match", "field": "similarity",

                                       "range": [1, 1], "threshold": None},

                },

                "text_model": {

                    "id": run.model_id,

                    "role": ("S1 history integration, S2 term extraction, and AI review findings"

                             if settings.model_review_enabled else

                             "S1 history integration and S2 term extraction; findings are rule-generated"),

                },

                "web_search_enabled": bool(settings.reasonableness_web_enable),

                "imaging_sources": len(run.imaging_evidence or []),

            },

            "terms": term_rows, "guidelines": guideline_rows, "findings": finding_rows,

            "exam_comparison": run.exam_comparison, "selection": run.selection,

            "history_timeline": run.history_timeline, "history_evidence": run.history_evidence,

            "imaging_evidence": run.imaging_evidence,

            "evidence_graph": graph}





def _rows(items):

    view = []

    for item in items:

        data = {column.name: getattr(item, column.name) for column in item.__table__.columns}

        data.pop("run_id", None)

        view.append(data)

    return view





def _carry_question_state(comparison: dict | None, previous: dict | None) -> dict | None:

    """同一 state_version 强制重算时，继承上次的“暂不处理/已补充”状态。"""

    if not comparison or not previous:

        return comparison

    prior = {

        item.get("target"): item

        for item in previous.get("questions", [])

        if item.get("status") in ("deferred", "supplemented")

    }

    for question in comparison.get("questions", []):

        old = prior.get(question.get("target"))

        if not old:

            continue

        question["status"] = old["status"]

        if old.get("note"):

            question["note"] = old["note"]

    return comparison





def decide_question(db, user, run_id: str, target: str, status: str, note: str | None = None) -> dict:

    from app.core.errors import fail

    run = db.get(ReasonablenessRun, run_id)

    if not run:

        fail(404, "审查记录不存在")

    require_document(db, user, run.document_id)

    data = dict(run.exam_comparison or {})

    questions = [dict(item) for item in data.get("questions", [])]

    selected = next((item for item in questions

                     if item.get("target") == target or item.get("id") == target), None)

    if not selected:

        fail(404, "核对问题不存在")

    selected["status"] = status

    if note:

        selected["note"] = note.strip()[:500]

    data["questions"] = questions

    run.exam_comparison = data

    audit(db, user.id, "reasonableness_question_decided", "reasonableness_run", run.id,

          target=target, status=status)

    db.flush()

    return data





def run_for_user(db, user, document_id: str, *, force: bool = False) -> dict:

    document = require_document(db, user, document_id)

    return execute_review(db, document, user.id, force=force)





def latest_for_document(db, user, document_id: str) -> dict | None:

    document = require_document(db, user, document_id)

    run = db.scalar(select(ReasonablenessRun).where(ReasonablenessRun.document_id == document.id)

                    .order_by(ReasonablenessRun.scored_at.desc()))

    return build_view(db, run) if run else None





def list_for_encounter(db, user, encounter_id: str) -> list[dict]:

    from app.modules.patients.service import require_encounter

    require_encounter(db, user, encounter_id)

    runs = db.scalars(select(ReasonablenessRun).where(ReasonablenessRun.encounter_id == encounter_id)

                      .order_by(ReasonablenessRun.scored_at.desc()).limit(50)).all()

    return [build_view(db, run) for run in runs]





def recall_view(db, user, run_id: str) -> dict:

    """返回某次审查的召回链路图：病名 → 查询 → 命中子块 → 父块。"""

    from app.core.errors import fail

    run = db.get(ReasonablenessRun, run_id)

    if not run:

        fail(404, "审查记录不存在")

    require_document(db, user, run.document_id)

    queries = db.scalars(select(ReasonablenessRecallQuery)

                         .where(ReasonablenessRecallQuery.run_id == run.id)

                         .order_by(ReasonablenessRecallQuery.scope,

                                   ReasonablenessRecallQuery.query_index)).all()

    guidelines = db.scalars(select(ReasonablenessGuideline)

                            .where(ReasonablenessGuideline.run_id == run.id)

                            .order_by(ReasonablenessGuideline.relevance.desc())).all()

    chain = recall_graph.build(

        run=_rows([run])[0], queries=_rows(queries), guidelines=_rows(guidelines),

        threshold=get_settings().review_min_rrf,

    )

    return {"run_id": run.id, **chain,

            "queries": [{"term": row.term, "query": row.query, "query_kind": row.query_kind,

                         "scope": row.scope, "query_index": row.query_index,

                         "hit_count": row.hit_count, "error": row.error} for row in queries]}





def decide_finding(db, user, finding_id: str, status: str) -> dict:

    finding = db.get(ReasonablenessFinding, finding_id)

    if not finding:

        from app.core.errors import fail

        fail(404, "审查提示不存在")

    run = db.get(ReasonablenessRun, finding.run_id)

    require_document(db, user, run.document_id)

    finding.review_status = status

    audit(db, user.id, "reasonableness_finding_decided", "reasonableness_finding", finding.id, status=status)

    db.flush()

    return {column.name: getattr(finding, column.name) for column in finding.__table__.columns}





def due_targets(db, now: float | None = None) -> list[str]:

    """返回「有内容、间隔已到、当前版本尚未审查」的文书 id。"""

    now = now or time.time()

    rows = db.execute(select(ClinicalDocument, Encounter).join(

        Encounter, Encounter.id == ClinicalDocument.encounter_id)).all()

    targets = []

    for document, encounter in rows:

        if document.revision <= 0:

            continue

        if now - document.updated_at < interval_for(encounter.department):

            continue

        scored = db.scalar(select(ReasonablenessRun.id).where(

            ReasonablenessRun.document_id == document.id,

            ReasonablenessRun.state_version == document.revision))

        if scored:

            continue

        targets.append(document.id)

    return targets

