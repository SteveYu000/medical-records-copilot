# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""S3 · 指南召回链路（代理 `app/modules/pdf检索` 混合检索服务）。



链路：病名 → `recall_plan`（标准术语 + `retrieval_keys`）→ 逐 query 召回 →

按父块聚合（子块用于高亮）→ `scoring.rrf_score_parents` 融合。



复用 `knowledge.service.search`，不在此层加载模型或访问向量库。

"""



from __future__ import annotations



import logging



from fastapi import HTTPException



from app.modules.knowledge import service as knowledge



log = logging.getLogger(__name__)



MAX_QUERY_CHARS = 80





class RetrievalUnavailable(RuntimeError):

    pass





def available() -> bool:

    return knowledge.configured()





def recall_plan(terms: list[dict | str], max_queries: int = 12) -> list[tuple[str, str]]:

    """把病名展开成 `(查询, 标准术语)`：标准术语 + 模型给出的检索上下文关键词。



    去重（忽略大小写和首尾空白）、跳过空串和超长串，并按 `max_queries` 截断。

    调用方负责过滤否定/既往术语；这里只做查询展开。

    查询回落到标准术语是 RRF 评分的前提：`retrieval_keys` 只是同一概念的不同说法，

    不能让它们参与「查询数」归一化，否则阈值为 0.12 时单条命中会被稀释掉。

    """

    plan: list[tuple[str, str]] = []

    seen: set[str] = set()

    for term in terms:

        if isinstance(term, str):

            standard, candidates = term, [term]

        else:

            standard = term.get("std_term")

            candidates = [standard, *(term.get("retrieval_keys") or [])]

        standard = standard.strip() if isinstance(standard, str) else ""

        for candidate in candidates:

            if not isinstance(candidate, str):

                continue

            query = candidate.strip()

            if not query or len(query) > MAX_QUERY_CHARS:

                continue

            key = query.casefold()

            if key in seen:

                continue

            seen.add(key)

            plan.append((query, standard or query))

            if len(plan) >= max_queries:

                return plan

    return plan





def recall_queries(terms: list[dict | str], max_queries: int = 12) -> list[str]:

    """只取查询词，便于观察或调试；召回本身建议用 `recall_plan` 保留术语映射。"""

    return [query for query, _term in recall_plan(terms, max_queries)]





def _clip(value, limit: int) -> str:

    return str(value or "").strip()[:limit]





def _batch_payloads(queries: list[str], topk: int, doc: str | None,

                    min_score: float | None) -> list[dict] | None:

    """一次性批量召回；批量接口不可用时返回 None，由调用方逐条回退。"""

    if len(queries) < 2:

        return None

    search_many = getattr(knowledge, "search_many", None)

    if search_many is None:

        return None

    try:

        items = search_many(queries, topk=topk, doc=doc, min_score=min_score)

    except (HTTPException, AttributeError):

        return None

    by_query = {}

    for item in items or []:

        if isinstance(item, dict) and isinstance(item.get("query"), str):

            by_query[item["query"]] = item

    if any(query not in by_query for query in queries):

        return None

    return [by_query[query] for query in queries]





def retrieve(queries: list[str], topk: int, doc: str | None = None, min_score: float | None = None,

             *, term_map: dict[str, str] | None = None, trace: list[dict] | None = None) -> list[dict]:

    """按多个 query 召回，按父块聚合（去重子块）。`min_score` 为稠密相似度阈值。



    `term_map` 把扩展查询回落到标准术语，使 `rank_by_query` 仍按术语计数。

    `trace` 传入列表时，按查询记录一条链路快照（含命中子块），供审查结果落库。

    单个查询失败不会丢弃已经召回的结果；只有全部查询都失败且没有命中时才抛

    `RetrievalUnavailable`，让上层决定是否降级到网络检索。

    """

    parents: dict[str, dict] = {}

    errors: list[str] = []

    cleaned = list(dict.fromkeys(q.strip() for q in queries if isinstance(q, str) and q.strip()))

    batch = _batch_payloads(cleaned, topk, doc, min_score)

    for query_index, query in enumerate(cleaned):

        rank_key = (term_map or {}).get(query, query)

        step = None

        if trace is not None:

            step = {"query": query, "term": rank_key,

                    "query_kind": "standard" if query == rank_key else "retrieval_key",

                    "query_index": query_index, "error": None, "hits": []}

            trace.append(step)

        try:

            payload = batch[query_index] if batch is not None else knowledge.search(

                query, topk=topk, doc=doc, min_score=min_score)

        except HTTPException as exc:  # 服务未配置/不可用

            errors.append(str(exc.detail))

            if step is not None:

                step["error"] = _clip(exc.detail, 200)

            log.warning("指南召回失败（%s）：%s", query, exc.detail)

            continue

        for hit in payload.get("results", []):

            parent_id = hit.get("parent_id") or hit.get("chunk_id")

            if not parent_id:

                continue

            entry = parents.get(parent_id)

            if entry is None:

                entry = {

                    "parent_chunk_id": parent_id,

                    "doc_id": hit.get("doc_id"),

                    "heading_path": hit.get("heading_path"),

                    "parent_content": hit.get("parent_content") or hit.get("content", ""),

                    "matched_child_ids": [],

                    "matched_child_texts": [],

                    "queries": [],

                    "score": 0.0,

                    "rank_by_query": {},

                }

                parents[parent_id] = entry

            entry["score"] = max(entry["score"], hit.get("score") or 0.0)

            rank = hit.get("rank")

            if isinstance(rank, int):

                best = entry["rank_by_query"].get(rank_key)

                if best is None or rank < best:

                    entry["rank_by_query"][rank_key] = rank

            child_id = hit.get("chunk_id")

            if child_id and child_id not in entry["matched_child_ids"]:

                entry["matched_child_ids"].append(child_id)

                child_text = (hit.get("content") or "").strip()

                if child_text:

                    entry["matched_child_texts"].append(child_text)

            if step is not None:

                score = hit.get("score")

                step["hits"].append({

                    "rank": rank if isinstance(rank, int) else len(step["hits"]),

                    "chunk_id": _clip(hit.get("chunk_id"), 64),

                    "parent_id": _clip(parent_id, 64),

                    "doc_id": _clip(hit.get("doc_id"), 80) or None,

                    "heading_path": _clip(hit.get("heading_path"), 300) or None,

                    "score": float(score) if isinstance(score, (int, float)) else None,

                    "content": _clip(hit.get("content"), 600),

                    "parent_content": _clip(hit.get("parent_content"), 800),

                })

            if query not in entry["queries"]:

                entry["queries"].append(query)

    if not parents and errors:

        raise RetrievalUnavailable("；".join(dict.fromkeys(errors)) or "指南检索服务不可用")

    return list(parents.values())

