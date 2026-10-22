# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from pydantic import BaseModel, Field


class GuidelineHit(BaseModel):
    rank: int
    chunk_id: str
    doc_id: str | None = None
    heading_path: str | None = None
    block_type: str | None = None
    content: str
    parent_id: str | None = None
    parent_content: str = ""
    score: float | None = None


class GuidelineSearch(BaseModel):
    query: str
    model: str | None = None
    count: int
    cached: bool = False
    results: list[GuidelineHit] = Field(default_factory=list)


def guideline_search(raw: dict, fallback_query: str = "") -> GuidelineSearch:
    """把 `app/modules/pdf检索` 服务的返回映射为接口响应模型。"""
    results = [
        GuidelineHit(
            rank=item.get("rank", 0),
            chunk_id=item.get("chunk_id", ""),
            doc_id=item.get("doc_id"),
            heading_path=item.get("heading_path"),
            block_type=item.get("block_type"),
            content=item.get("content", ""),
            parent_id=item.get("parent_id") or None,
            parent_content=item.get("parent_content") or "",
            score=item.get("score"),
        )
        for item in raw.get("results", [])
    ]
    return GuidelineSearch(
        query=raw.get("query", fallback_query),
        model=raw.get("model"),
        count=len(results),
        cached=bool(raw.get("cached", False)),
        results=results,
    )
