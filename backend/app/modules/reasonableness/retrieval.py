"""S3 · 指南父子块检索（代理 `modules/pdf检索` 混合检索服务）。

复用 `knowledge.service.search`：子块命中用于高亮，按 `parent_id` 回溯父块全文做上下文。
"""

from __future__ import annotations

from fastapi import HTTPException

from app.modules.knowledge import service as knowledge


class RetrievalUnavailable(RuntimeError):
    pass


def available() -> bool:
    return knowledge.configured()


def retrieve(queries: list[str], topk: int, doc: str | None = None, min_score: float | None = None) -> list[dict]:
    """按多个 query 召回，按父块聚合（去重子块）。`min_score` 为稠密相似度阈值。"""
    parents: dict[str, dict] = {}
    for query in dict.fromkeys(q for q in queries if q and q.strip()):
        try:
            payload = knowledge.search(query, topk=topk, doc=doc, min_score=min_score)
        except HTTPException as exc:  # 服务未配置/不可用
            raise RetrievalUnavailable(str(exc.detail)) from exc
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
                best = entry["rank_by_query"].get(query)
                if best is None or rank < best:
                    entry["rank_by_query"][query] = rank
            child_id = hit.get("chunk_id")
            if child_id and child_id not in entry["matched_child_ids"]:
                entry["matched_child_ids"].append(child_id)
                child_text = (hit.get("content") or "").strip()
                if child_text:
                    entry["matched_child_texts"].append(child_text)
            if query not in entry["queries"]:
                entry["queries"].append(query)
    return list(parents.values())
