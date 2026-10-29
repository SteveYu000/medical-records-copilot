# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Build a graph snapshot of the guideline recall chain.



Chain shape: run → term → query → child hit → parent chunk → (guideline if it

passed the RRF threshold). The front end renders nodes/edges directly, so this

module only emits display-ready data and never re-runs retrieval.

"""



from __future__ import annotations



MAX_QUERIES = 24

MAX_HITS_PER_QUERY = 3



RELATION_LABELS = {

    "contains": "包含",

    "retrieved_from": "检索命中",

    "references": "所属父块",

}





def _clip(value, limit: int = 160) -> str:

    text = str(value or "").strip()

    return text if len(text) <= limit else text[:limit - 1] + "…"





def _sim_label(value) -> str:

    if not isinstance(value, (int, float)):

        return "未评分"

    if value >= 0.7:

        return "高度相关"

    if value >= 0.4:

        return "部分相关"

    return "不相关"





def _node(node_id: str, kind: str, label: str, source: str, *, detail: str = "",

          severity: str = "info", similarity=None, similarity_label=None, ref=None) -> dict:

    return {"id": node_id, "type": kind, "label": _clip(label), "detail": _clip(detail, 500),

            "source": source, "severity": severity,

            "similarity": float(similarity) if isinstance(similarity, (int, float)) else None,

            "similarity_label": similarity_label,

            "ref": _clip(ref, 120) or None}





def _edge(source: str, target: str, relation: str, label: str | None = None) -> dict:

    return {"from": source, "to": target, "relation": relation,

            "label": label or RELATION_LABELS.get(relation, relation)}





def build(*, run: dict, queries: list[dict], guidelines: list[dict], threshold: float) -> dict:

    nodes: list[dict] = []

    edges: list[dict] = []

    node_ids: set[str] = set()

    edge_keys: set[tuple[str, str, str]] = set()



    def add_node(item: dict) -> None:

        if item["id"] in node_ids:

            return

        node_ids.add(item["id"])

        nodes.append(item)



    def add_edge(item: dict) -> None:

        key = (item["from"], item["to"], item["relation"])

        if key in edge_keys:

            return

        edge_keys.add(key)

        edges.append(item)



    add_node(_node(

        "run", "conclusion",

        f"审查 v{run.get('state_version', '')} · {run.get('grade', '')} {run.get('total_score', 0)} 分",

        "hardcoded_rule",

        detail=f"降级：{run['degrade_reason']}" if run.get("degrade_reason") else "召回链路快照",

    ))



    guideline_map = {item.get("parent_chunk_id"): item for item in guidelines}

    term_ids: dict[str, str] = {}

    parent_order: list[str] = []

    parent_score: dict[str, float] = {}

    parent_hits: dict[str, int] = {}

    parent_label: dict[str, str] = {}

    hit_total = 0



    for row in queries[:MAX_QUERIES]:

        scope = row.get("scope") or "current"

        history = scope == "history"

        term = _clip(row.get("term") or row.get("query"), 80)

        term_key = (scope, term)

        if term_key not in term_ids:

            term_id = f"term-{len(term_ids)}"

            term_ids[term_key] = term_id

            add_node(_node(

                term_id, "term", f"{term}（既往）" if history else term, "clinical_text",

                detail="既往病名/术语" if history else "本次病名/术语", ref=term))

            add_edge(_edge("run", term_id, "contains", "既往病名" if history else "病名"))



        query_index = int(row.get("query_index") or 0)

        kind = row.get("query_kind") or "standard"

        error = row.get("error")

        prefix = "" if scope == "current" else "history-"

        query_id = f"query-{prefix}{query_index}"

        hits = row.get("hits") or []

        add_node(_node(

            query_id, "query", row.get("query") or term,

            "text_model" if kind == "retrieval_key" else "clinical_text",

            detail=("既往召回 · " if history else "")

                   + ("检索关键词" if kind == "retrieval_key" else "标准术语")

                   + f" · 命中 {row.get('hit_count', len(hits))} 条"

                   + (f" · 失败：{error}" if error else ""),

            severity="yellow" if error else "info",

            ref=row.get("query"),

        ))

        add_edge(_edge(term_ids[term_key], query_id, "contains", "既往查询" if history else "查询"))



        for index, hit in enumerate(hits[:MAX_HITS_PER_QUERY]):

            hit_total += 1

            parent_id = hit.get("parent_id") or hit.get("chunk_id") or ""

            score = hit.get("score")

            hit_id = f"hit-{prefix}{query_index}-{index}"

            add_node(_node(

                hit_id, "evidence",

                hit.get("heading_path") or hit.get("chunk_id") or "命中子块",

                "knowledge_base", detail=hit.get("content") or "",

                similarity=score, similarity_label=_sim_label(score),

                ref=hit.get("chunk_id"),

            ))

            add_edge(_edge(query_id, hit_id, "retrieved_from", "命中"))

            if not parent_id:

                continue

            if parent_id not in parent_score:

                parent_order.append(parent_id)

                parent_score[parent_id] = -1.0

                parent_hits[parent_id] = 0

                parent_label[parent_id] = hit.get("heading_path") or hit.get("doc_id") or "父块"

            if isinstance(score, (int, float)):

                parent_score[parent_id] = max(parent_score[parent_id], float(score))

            parent_hits[parent_id] += 1

            add_edge(_edge(hit_id, f"parent-{parent_id}", "references", "所属父块"))



    passed = 0

    for parent_id in parent_order:

        guideline = guideline_map.get(parent_id)

        node_id = f"parent-{parent_id}"

        if guideline:

            passed += 1

            relevance = guideline.get("relevance")

            add_node(_node(

                node_id, "guideline",

                guideline.get("heading_path") or guideline.get("doc_id") or parent_label[parent_id],

                "knowledge_base",

                detail=f"入选 · RRF {float(relevance or 0):.3f} · "

                       f"{guideline.get('relevance_label') or _sim_label(relevance)} · "

                       f"命中 {parent_hits[parent_id]} 次",

                similarity=relevance, similarity_label=guideline.get("relevance_label"),

                ref=parent_id,

            ))

        else:

            best = max(parent_score[parent_id], 0.0)

            add_node(_node(

                node_id, "evidence", parent_label[parent_id], "knowledge_base",

                detail=f"未达阈值 {threshold} · 最高命中 {best:.3f} · 命中 {parent_hits[parent_id]} 次",

                similarity=best, similarity_label=_sim_label(best), ref=parent_id,

            ))



    web_added = 0

    for guideline in guidelines:

        if guideline.get("parent_chunk_id") in parent_order:

            continue

        if not str(guideline.get("doc_id") or "").startswith("web:"):

            continue

        web_added += 1

        node_id = f"web-{web_added}"

        relevance = guideline.get("relevance")

        add_node(_node(

            node_id, "guideline",

            guideline.get("heading_path") or guideline.get("doc_id") or "网络指南依据",

            "web_search", detail="二级网络检索补充（未走本地召回链路）",

            similarity=relevance, similarity_label=guideline.get("relevance_label"),

            ref=guideline.get("parent_chunk_id"),

        ))

        add_edge(_edge("run", node_id, "retrieved_from", "二级检索"))



    failed = sum(1 for row in queries if row.get("error"))

    keys = sum(1 for row in queries if row.get("query_kind") == "retrieval_key")

    current_queries = sum(1 for row in queries if (row.get("scope") or "current") != "history")

    history_queries = len(queries) - current_queries

    if not queries:

        summary = "该次审查未记录召回链路（旧版本运行）。"

    else:

        summary = (f"{len(term_ids)} 个病名 → {len(queries)} 条查询"

                   f"（本次 {current_queries} / 既往 {history_queries}，检索关键词 {keys}）"

                   f"→ {hit_total} 条展示命中 → {len(parent_order)} 个父块；"

                   f"入选 {passed} 条（阈值 {threshold}）"

                   + (f"；{failed} 条查询失败" if failed else "")

                   + (f"；网络补充 {web_added} 条" if web_added else "") + "。")

    valid = {item["id"] for item in nodes}

    edges = [item for item in edges if item["from"] in valid and item["to"] in valid]

    return {"mode": "recall", "summary": summary, "nodes": nodes, "edges": edges}

