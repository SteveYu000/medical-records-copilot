# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""指南知识库服务客户端（F-05 自动检索指南）。

复用 `app/modules/pdf检索` 的混合检索服务（硅基流动 bge-m3 API + BM25 + RRF + 父块回溯），
本模块只做 HTTP 代理，不在主后端进程内加载检索模型/向量库。

服务地址由 `PDF_RETRIEVAL_URL` 配置；未配置或不可用时统一返回 503。
"""

from __future__ import annotations

import time

import httpx
from sqlalchemy import select

from app.core import cache
from app.core.config import get_settings
from app.core.errors import fail
from app.modules.clinical_facts.models import ClinicalFact
from app.modules.patients.service import require_encounter

CACHE_NAMESPACE = "knowledge"
_VERSION_TTL_SECONDS = 30.0

# 复用单个连接池，避免每次请求重建客户端；连接要快，读取给足冷启动余量。
_client: httpx.Client | None = None
_version = {"value": "base", "at": 0.0}


def _http() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(timeout=httpx.Timeout(connect=2.0, read=30.0, write=10.0, pool=2.0))
    return _client


def _base_url() -> str:
    return (get_settings().pdf_retrieval_url or "").rstrip("/")


def configured() -> bool:
    return bool(_base_url())


def _request(method: str, path: str, **kwargs) -> dict:
    base = _base_url()
    if not base:
        fail(503, "指南知识库服务未配置")
    try:
        response = _http().request(method, f"{base}{path}", **kwargs)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as exc:
        fail(503, f"指南知识库返回错误：{exc.response.status_code}")
    except httpx.HTTPError:
        fail(503, "指南知识库服务不可用")
    raise AssertionError("unreachable")


def _index_version() -> str:
    """检索服务当前的索引/发布版本，用于缓存键；短时缓存避免每次探测。"""
    now = time.monotonic()
    if now - _version["at"] >= _VERSION_TTL_SECONDS:
        try:
            _version["value"] = str(_request("GET", "/health").get("active_release") or "base")
        except Exception:  # noqa: BLE001 - 探测失败沿用上次值
            pass
        _version["at"] = now
    return _version["value"]


def health() -> dict:
    return _request("GET", "/health")


def search(query: str, topk: int = 5, doc: str | None = None, min_score: float | None = None,
           *, timeout_seconds: float | None = None) -> dict:
    """检索指南要点；结果按 (索引版本, query, topk, doc, min_score) 走 Redis 缓存（TTL 见配置）。"""
    version = _index_version()
    cached = cache.get(CACHE_NAMESPACE, "search", version, query, topk, doc or "", min_score)
    if cached is not None:
        return {**cached, "cached": True}
    body: dict = {"query": query, "topk": topk}
    if doc:
        body["doc"] = doc
    if min_score is not None:
        body["min_score"] = min_score
    options = {"timeout": httpx.Timeout(timeout_seconds, connect=min(2.0, timeout_seconds))} if timeout_seconds else {}
    payload = _request("POST", "/search", json=body, **options)
    cache.set(CACHE_NAMESPACE, payload, get_settings().knowledge_cache_ttl_seconds,
              "search", version, query, topk, doc or "", min_score)
    return {**payload, "cached": False}


def search_many(queries: list[str], topk: int = 5, doc: str | None = None,
                min_score: float | None = None, *, timeout_seconds: float | None = None) -> list[dict]:
    """批量检索：缓存命中的 query 直接复用，其余合并成一次 `/search/batch`。"""
    cleaned = list(dict.fromkeys(q for q in queries if isinstance(q, str) and q.strip()))
    if not cleaned:
        return []
    version = _index_version()
    cached = {
        query: cache.get(CACHE_NAMESPACE, "search", version, query, topk, doc or "", min_score)
        for query in cleaned
    }
    misses = [query for query in cleaned if cached[query] is None]
    fetched: dict[str, dict] = {}
    if misses:
        body: dict = {"queries": misses, "topk": topk}
        if doc:
            body["doc"] = doc
        if min_score is not None:
            body["min_score"] = min_score
        options = ({"timeout": httpx.Timeout(timeout_seconds, connect=min(2.0, timeout_seconds))}
                   if timeout_seconds else {})
        payload = _request("POST", "/search/batch", json=body, **options)
        for item in payload.get("results", []):
            if not isinstance(item, dict):
                continue
            query = item.get("query")
            if query not in cached:
                continue
            result = {"query": query, "model": payload.get("model"),
                      "count": len(item.get("results", [])), "results": item.get("results", [])}
            fetched[query] = result
            cache.set(CACHE_NAMESPACE, result, get_settings().knowledge_cache_ttl_seconds,
                      "search", version, query, topk, doc or "", min_score)
    results = []
    for query in cleaned:
        hit = cached[query]
        payload = hit if hit is not None else fetched.get(query)
        if payload is not None:
            results.append({**payload, "cached": hit is not None})
    return results


def clear_cache() -> int:
    return cache.clear(CACHE_NAMESPACE)


def embed(texts: list[str]) -> list[list[float]]:
    """取文本的归一化向量（代理检索服务 /embed）；用于二级检索的相关度过滤。"""
    cleaned = [t for t in texts if t and t.strip()]
    if not cleaned:
        return []
    return _request("POST", "/embed", json={"texts": cleaned}).get("vectors", [])


def guidelines_for_encounter(db, user, encounter_id: str, topk: int = 5) -> dict:
    """按本次住院已确认的临床事实（事实文本）检索指南卡片。"""
    require_encounter(db, user, encounter_id)
    facts = db.scalars(
        select(ClinicalFact)
        .where(ClinicalFact.encounter_id == encounter_id, ClinicalFact.status == "confirmed")
        .order_by(ClinicalFact.created_at)
    ).all()
    statements = [fact.statement.strip() for fact in facts if fact.statement and fact.statement.strip()]
    # Skip document headings and metadata; otherwise they dominate the query prefix
    # and retrieve generic writing-format guidance instead of clinical content.
    statements = [statement for statement in statements if not statement.startswith(("#", "**"))]
    query = "；".join(dict.fromkeys(statements))[:200]
    if not query:
        return {"query": "", "model": None, "count": 0, "results": [], "cached": False}
    return search(query, topk)
