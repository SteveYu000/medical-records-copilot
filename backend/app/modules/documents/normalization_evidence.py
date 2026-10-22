# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Terminology-only retrieval. Patient sentences and identifiers stay out of web queries."""

import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

from app.core.config import get_settings
from app.modules.knowledge import service as knowledge
from app.modules.knowledge import terminology as local_terms
from app.modules.reasonableness import web_search


def public_term(term, excluded=()):
    if not isinstance(term, str) or not re.fullmatch(r"[\u4e00-\u9fffA-Za-z][\u4e00-\u9fffA-Za-z -]{1,23}", term):
        return False
    if re.search(r"患者|病人|姓名|住院|床号|床位|电话|身份证|地址|医院|医生|先生|女士|编号|某", term):
        return False
    return not any(value and value.casefold() in term.casefold() for value in excluded)


def _local_hits(term, result):
    if not isinstance(result, dict) or not isinstance(result.get("results"), list):
        return []
    items = []
    for hit in result["results"][:3]:
        if not isinstance(hit, dict):
            continue
        text = "\n".join(str(hit.get(key) or "") for key in ("content", "parent_content"))[:4000]
        if term.casefold() in text.casefold():
            items.append({"source": "knowledge_base", "term": term, "text": text,
                "title": str(hit.get("heading_path") or hit.get("doc_id") or "本地知识库")[:200],
                "reference": str(hit.get("chunk_id") or hit.get("parent_id") or "")[:200], "url": "",
                "retrieval_mode": result.get("retrieval_mode", "hybrid")})
    return items


def _lookup(term):
    items, warnings = [], []
    if knowledge.configured():
        try:
            items = _local_hits(term, knowledge.search(term, topk=3, timeout_seconds=8))
        except Exception:
            warnings.append("知识库检索服务暂不可用，尝试现有本地分块资料。")
    if not items:
        try:
            items = _local_hits(term, local_terms.search(term, topk=3))
        except (OSError, ValueError):
            pass
    if not items:
        warnings.append("本地知识库未检索到该术语的可用依据。")
    if get_settings().document_normalization_web_enabled:
        try:
            # Reuse the project's entity retrieval and cache; never follow URLs supplied by a model.
            descriptions = web_search.dictionary().search_entity_descriptions([term])
            text = str(descriptions.get(term) or "")[:4000]
            if text and term.casefold() in text.casefold():
                items.append({"source": "web_search", "term": term, "text": text,
                    "title": "A+医学百科 · " + term, "reference": term,
                    "url": web_search.BASE_URL + quote(term)})
        except Exception:
            pass
        if not any(item["source"] == "web_search" for item in items):
            warnings.append("联网检索未获得该术语的可用依据。")
    return items, warnings


def retrieve(terms, excluded=()):
    queries = list(dict.fromkeys(term for term in terms if public_term(term, excluded)))
    queries = queries[:get_settings().document_normalization_max_terms]
    evidence, warnings = [], []
    if not queries:
        return evidence, warnings
    with ThreadPoolExecutor(max_workers=min(4, len(queries))) as pool:
        for items, notes in pool.map(_lookup, queries):
            evidence.extend(items)
            warnings.extend(notes)
    for index, item in enumerate(evidence):
        item["id"] = f"e{index}"
    return evidence, list(dict.fromkeys(warnings))
