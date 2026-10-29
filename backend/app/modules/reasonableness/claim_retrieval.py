# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Sentence-level clinical-claim retrieval.

Pipeline:
   sections -> clinical claim sentences -> contextual queries
   -> batched RAG retrieval -> parent/sentence dedupe -> capped evidence

This layer is for evidence lookup, not for replacing P1/P2 context. The
record text is still passed to P1/P2; claims only get cited evidence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.modules.knowledge import service as knowledge

DEFAULT_TOPK = 5
DEFAULT_PER_CLAIM = 3
DEFAULT_GLOBAL_CAP = 30
DEFAULT_PARENT_CAP = 5
DEFAULT_MIN_SCORE = 0.70
MAX_QUERY_CHARS = 500
TEMPLATE_HEADING_RE = re.compile(r"书写|记录格式|模板|入院记录|出院记录|病历书写")

SENTENCE_RE = re.compile(r"[^。！？；\n]+[。！？；]?")
CLAIM_PATTERNS = {
    "diagnosis": re.compile(r"诊断|考虑|符合|疑似|待查|排除|占位|梗死|出血|肿瘤|腺瘤|动脉瘤|狭窄|癫痫|糖尿病|高血压"),
    "exam": re.compile(r"查体|神志|意识|瞳孔|肌力|GCS|血压|心率|呼吸|体温|反射|病理征|阳性|阴性"),
    "medication": re.compile(r"予|口服|静滴|静脉|肌注|皮下|药物|mg|μg|片|胶囊|注射液|抗生素|肝素|阿司匹林|华法林"),
    "surgery": re.compile(r"手术|开颅|切除|置入|植入|麻醉|穿刺|引流|吻合|修补"),
    "symptom": re.compile(r"头痛|头晕|恶心|呕吐|麻木|无力|疼痛|发热|抽搐|意识|黑朦|失语|偏瘫"),
    "timeline": re.compile(r"起病|发病|小时|天|周|月|年|术后|入院|出院|急诊"),
    "abnormal": re.compile(r"升高|降低|增高|减低|异常|↑|↓|大于|小于|超过|低于|阳性"),
}
NEGATION_RE = re.compile(r"无|否认|未见|未发现|排除|阴性")
LATERALITY_RE = re.compile(r"左侧?|右侧?|双侧|左|右")
TIME_RE = re.compile(r"\d+\s*(?:小时|天|周|月|年)|术后|入院|出院|急诊")


@dataclass
class Claim:
    claim_id: str
    sentence_id: str
    section: str
    text: str
    kinds: list[str]
    context: str
    query: str
    anchors: dict = field(default_factory=dict)


def _sentences(text: str):
    for match in SENTENCE_RE.finditer(text or ""):
        sentence = match.group(0).strip()
        if sentence:
            yield sentence, match.start(), match.end()


def _kinds(text: str) -> list[str]:
    return [name for name, pattern in CLAIM_PATTERNS.items() if pattern.search(text)]


def _anchors(text: str) -> dict:
    laterality = None
    match = LATERALITY_RE.search(text)
    if match:
        laterality = match.group(0)
    time_match = TIME_RE.search(text)
    return {
        "negated": bool(NEGATION_RE.search(text)),
        "laterality": laterality,
        "time": time_match.group(0) if time_match else None,
    }


def extract_claims(sections: list[dict], max_claims: int = 60) -> list[Claim]:
    """Extract claim-bearing sentences; split multi-claim comma clauses."""
    claims: list[Claim] = []
    for section_index, section in enumerate(sections):
        title = str(section.get("title") or section.get("id") or "").strip()
        sentences = list(_sentences(section.get("text") or ""))
        for index, (sentence, _start, _end) in enumerate(sentences):
            kinds = _kinds(sentence)
            if not kinds or kinds == ["timeline"]:
                continue
            prev = sentences[index - 1][0][:40] if index > 0 else ""
            nxt = sentences[index + 1][0][:40] if index + 1 < len(sentences) else ""
            parts = [part.strip() for part in re.split(r"[，,；;]", sentence) if part.strip()]
            part_kinds = [(_kinds(part), part) for part in parts]
            multi = len(parts) > 1 and len({tuple(sorted(k)) for k, _ in part_kinds if k}) > 1
            fragments = part_kinds if multi else [(kinds, sentence)]
            for fragment_kinds, fragment in fragments:
                if not fragment_kinds or fragment_kinds == ["timeline"]:
                    continue
                context = " ".join(item for item in (title, prev, fragment, nxt) if item)
                query = context[:MAX_QUERY_CHARS]
                claims.append(Claim(
                    claim_id=f"c{len(claims) + 1}",
                    sentence_id=f"s{section_index + 1}-{index + 1}",
                    section=title,
                    text=fragment,
                    kinds=fragment_kinds,
                    context=context,
                    query=query,
                    anchors=_anchors(sentence),
                ))
                if len(claims) >= max_claims:
                    return claims
    return claims


def _clean_hits(payload: dict | None, min_score: float) -> list[dict]:
    if not payload:
        return []
    hits = []
    for hit in payload.get("results", []):
        score = hit.get("score")
        if score is None or float(score) < min_score:
            continue
        quote = str(hit.get("content") or "").strip()
        if not quote:
            continue
        if TEMPLATE_HEADING_RE.search(str(hit.get("heading_path") or "")):
            continue
        hits.append({
            "chunk_id": hit.get("chunk_id"),
            "parent_id": hit.get("parent_id") or hit.get("chunk_id"),
            "heading_path": hit.get("heading_path"),
            "score": round(float(score), 4),
            "quote": quote[:500],
        })
    return hits


def retrieve_claims(
    sections: list[dict],
    *,
    topk: int = DEFAULT_TOPK,
    per_claim: int = DEFAULT_PER_CLAIM,
    global_cap: int = DEFAULT_GLOBAL_CAP,
    parent_cap: int = DEFAULT_PARENT_CAP,
    min_score: float = DEFAULT_MIN_SCORE,
    max_claims: int = 60,
) -> dict:
    """Retrieve evidence sentences for clinical claims.

    Returns:
      {"claims": [...], "warnings": [...], "stats": {...}}

    Each claim carries `evidence` (up to per_claim) or `status=no_evidence`.
    """
    claims = extract_claims(sections, max_claims=max_claims)
    warnings: list[str] = []
    if not claims:
        return {"claims": [], "warnings": [], "stats": {"claims": 0, "evidence": 0}}

    payloads: dict[str, dict] = {}
    queries = [claim.query for claim in claims]
    try:
        # search_many batches/caches; the API caps 64 per request, so the
        # knowledge client is expected to handle the list. Fall back per query
        # if an older service does not support batch.
        results = knowledge.search_many(queries, topk=topk)
        for item in results or []:
            if isinstance(item, dict) and item.get("query"):
                payloads[item["query"]] = item
    except Exception as exc:  # noqa: BLE001 - evidence is best-effort
        warnings.append(f"claim_retrieval_failed:{type(exc).__name__}")
        for claim in claims:
            try:
                payloads[claim.query] = knowledge.search(claim.query, topk=topk)
            except Exception as fallback_exc:  # noqa: BLE001
                warnings.append(f"claim_retrieval_failed:{type(fallback_exc).__name__}")
                break

    used_parent: dict[str, int] = {}
    used_evidence: set[str] = set()
    evidence_total = 0
    for claim in claims:
        selected: list[dict] = []
        seen_chunks: set[str] = set()
        for hit in _clean_hits(payloads.get(claim.query), min_score):
            if evidence_total >= global_cap:
                break
            chunk_id = hit.get("chunk_id")
            parent_id = hit.get("parent_id")
            if not chunk_id or chunk_id in seen_chunks or chunk_id in used_evidence:
                continue
            if used_parent.get(parent_id, 0) >= parent_cap:
                continue
            seen_chunks.add(chunk_id)
            selected.append(hit)
            used_evidence.add(chunk_id)
            used_parent[parent_id] = used_parent.get(parent_id, 0) + 1
            evidence_total += 1
            if len(selected) >= per_claim or evidence_total >= global_cap:
                break
        claim_dict = {
            "claim_id": claim.claim_id,
            "sentence_id": claim.sentence_id,
            "section": claim.section,
            "text": claim.text,
            "kinds": claim.kinds,
            "anchors": claim.anchors,
            "status": "supported" if selected else "no_evidence",
            "evidence": selected,
        }
        # attach for a dict-friendly return
        setattr(claim, "result", claim_dict)

    output = [getattr(claim, "result") for claim in claims]
    return {
        "claims": output,
        "warnings": warnings,
        "stats": {
            "claims": len(output),
            "supported": sum(1 for item in output if item["status"] == "supported"),
            "evidence": sum(len(item["evidence"]) for item in output),
            "queries": len(queries),
        },
    }

