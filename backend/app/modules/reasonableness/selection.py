# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""S3.5 · 指南依据语义选择（可选）。



大范围召回仍由 RRF 负责；这里只在一个已经过阈值过滤的小候选集内，让文本模型

判断哪些父块真正支持当前病名。模型只返回候选 id，代码做白名单校验和回退，

不回写任何患者事实。

"""



from __future__ import annotations



import json

import logging

import time



from app.core.config import get_settings

from app.modules.reasonableness import prompts

from app.modules.text_model import structured as text_ai



log = logging.getLogger(__name__)



MAX_CONTENT_CHARS = 1200

MAX_CHILD_SNIPPETS = 3





def _candidate(item: dict) -> dict:

    return {

        "parent_chunk_id": item.get("parent_chunk_id"),

        "heading_path": str(item.get("heading_path") or "")[:200],

        "doc_id": item.get("doc_id"),

        "relevance": round(float(item.get("relevance") or 0.0), 4),

        "content": str(item.get("parent_content") or "")[:MAX_CONTENT_CHARS],

        "matched_children": [

            str(text)[:300] for text in (item.get("matched_child_texts") or [])[:MAX_CHILD_SNIPPETS]

        ],

    }





def _term(item: dict) -> dict:

    return {"std_term": item.get("std_term"), "category": item.get("category"),

            "negated": bool(item.get("negated")), "certainty": item.get("certainty"),

            "kind": item.get("kind")}





def select_guidelines(pool: list[dict], terms: list[dict], limit: int,

                      settings=None) -> tuple[list[dict], dict]:

    """在 `pool` 内做语义选择；失败/关闭/空结果时回退 RRF 前 `limit` 条。"""

    settings = settings or get_settings()

    started = time.monotonic()

    limit = max(1, int(limit))

    fallback = pool[:limit]

    meta = {

        "enabled": bool(settings.review_agentic_rerank_enabled),

        "mode": "rrf",

        "model_id": settings.text_model_name or None,

        "candidates": [item.get("parent_chunk_id") for item in pool],

        "selected": [],

        "reasons": {},

        "error": None,

        "duration_ms": 0,

    }



    def finish(chosen: list[dict], mode: str, error: str | None = None) -> tuple[list[dict], dict]:

        meta.update(mode=mode, error=error,

                    selected=[item.get("parent_chunk_id") for item in chosen],

                    duration_ms=int((time.monotonic() - started) * 1000))

        return chosen, meta



    if not pool:

        return finish([], "rrf")

    if not meta["enabled"] or not text_ai.available():

        return finish(fallback, "rrf")



    payload = {"limit": limit, "terms": [_term(item) for item in terms],

               "guidelines": [_candidate(item) for item in pool]}

    try:

        raw = text_ai.structured(

            prompts.P3_RERANK,

            prompts.rerank_user(json.dumps(payload, ensure_ascii=False)),

            prompts.RERANK_SCHEMA, name="guideline_selection", max_output_tokens=2000,

            timeout_seconds=settings.review_rerank_timeout_seconds,

        )

        selections = raw.get("selections") if isinstance(raw, dict) else None

        if not isinstance(selections, list):

            return finish(fallback, "rrf_fallback", "invalid_selection")

        allowed = {item.get("parent_chunk_id"): item for item in pool}

        chosen: list[dict] = []

        reasons: dict[str, str] = {}

        seen: set[str] = set()

        saw_item = False

        for item in selections:

            if not isinstance(item, dict):

                continue

            saw_item = True

            parent_id = item.get("parent_chunk_id")

            if not isinstance(parent_id, str) or parent_id not in allowed or parent_id in seen:

                continue

            seen.add(parent_id)

            reason = item.get("reason")

            if isinstance(reason, str) and reason.strip():

                reasons[parent_id] = reason.strip()[:300]

            chosen.append(allowed[parent_id])

            if len(chosen) >= limit:

                break

        if not chosen:

            # 合法的“全不选”是语义判断结果，交给上层走 no_guideline_evidence；

            # 只有模型给了条目但全部越界（幻觉）才回退 RRF。

            if saw_item:

                return finish(fallback, "rrf_fallback", "no_valid_selection")

            meta["reasons"] = {}

            return finish([], "agentic")

        meta["reasons"] = reasons

        return finish(chosen, "agentic")

    except Exception as exc:  # noqa: BLE001 - 选择失败不阻断审查

        log.warning("指南语义选择失败，回退 RRF：%s", exc)

        return finish(fallback, "rrf_fallback", type(exc).__name__)

