# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""F-05 指南检索：knowledge 模块的代理、映射与不可用降级。"""

from app.modules.knowledge import service
from app.modules.knowledge.schemas import guideline_search


def test_guideline_search_mapping_normalizes_empty_parent():
    raw = {
        "query": "脑膜瘤",
        "model": "bge-m3",
        "results": [
            {"rank": 0, "chunk_id": "c1", "content": "脑膜瘤影像", "doc_id": "data",
             "heading_path": "第三章 / 第二节 脑膜瘤", "block_type": "正文", "parent_id": "", "parent_content": ""}
        ],
    }
    out = guideline_search(raw, "fallback")
    assert out.query == "脑膜瘤"
    assert out.model == "bge-m3"
    assert out.count == 1
    assert out.results[0].parent_id is None
    assert out.results[0].heading_path.endswith("脑膜瘤")


def test_knowledge_search_endpoint_proxies(client, monkeypatch):
    monkeypatch.setattr(
        service, "_request",
        lambda method, path, **kwargs: {
            "query": kwargs["json"]["query"], "model": "stub",
            "results": [{"rank": 0, "chunk_id": "c1", "content": "脑膜瘤MRI表现为等T1、稍长T2信号。",
                         "doc_id": "data", "heading_path": "第三章 / 第二节 脑膜瘤",
                         "block_type": "正文", "parent_id": "p1", "parent_content": "父块"}],
        },
    )
    response = client.get("/api/knowledge/search", params={"q": "脑膜瘤", "topk": 3})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["count"] == 1
    assert body["results"][0]["doc_id"] == "data"
    assert body["results"][0]["parent_id"] == "p1"


def test_knowledge_health_endpoint(client, monkeypatch):
    monkeypatch.setattr(service, "_request", lambda method, path, **kwargs: {"status": "ok", "active_release": None})
    assert client.get("/api/knowledge/health").json()["status"] == "ok"


def test_knowledge_unavailable_returns_503(client, monkeypatch):
    class _Settings:
        pdf_retrieval_url = ""

    monkeypatch.setattr(service, "get_settings", lambda: _Settings())
    assert client.get("/api/knowledge/search", params={"q": "脑膜瘤"}).status_code == 503


def test_guidelines_query_uses_confirmed_facts(monkeypatch):
    monkeypatch.setattr(service, "require_encounter", lambda *args, **kwargs: None)
    captured: dict = {}

    def fake_search(query, topk=5, doc=None):
        captured["query"] = query
        captured["topk"] = topk
        return {"query": query, "model": "stub", "count": 0, "results": []}

    monkeypatch.setattr(service, "search", fake_search)
    facts = [type("F", (), {"statement": "发现脑膜瘤3月"})(), type("F", (), {"statement": "头痛"})()]
    db = type("DB", (), {"scalars": lambda self, stmt: type("R", (), {"all": lambda self: facts})()})()
    service.guidelines_for_encounter(db, object(), "enc-1", 5)
    assert "脑膜瘤3月" in captured["query"] and "头痛" in captured["query"]
    assert captured["topk"] == 5


def test_knowledge_search_uses_redis_cache(client, monkeypatch):
    store: dict = {}
    monkeypatch.setattr(service.cache, "get", lambda ns, *parts: store.get((ns, *parts)))
    monkeypatch.setattr(service.cache, "set",
                        lambda ns, value, ttl, *parts: store.__setitem__((ns, *parts), value))
    monkeypatch.setattr(service, "_index_version", lambda: "base")
    calls = {"n": 0}

    def fake_request(method, path, **kwargs):
        calls["n"] += 1
        return {"query": kwargs["json"]["query"], "model": "stub",
                "results": [{"rank": 0, "chunk_id": "c1", "content": "脑膜瘤影像", "doc_id": "data"}]}

    monkeypatch.setattr(service, "_request", fake_request)
    first = client.get("/api/knowledge/search", params={"q": "脑膜瘤", "topk": 3}).json()
    second = client.get("/api/knowledge/search", params={"q": "脑膜瘤", "topk": 3}).json()
    assert first["cached"] is False
    assert second["cached"] is True
    assert calls["n"] == 1            # 第二次命中缓存，未再次请求检索服务
    assert second["count"] == 1


def test_knowledge_cache_key_includes_index_version(client, monkeypatch):
    keys: list[tuple] = []
    monkeypatch.setattr(service.cache, "get", lambda ns, *parts: keys.append(parts) or None)
    monkeypatch.setattr(service.cache, "set", lambda ns, value, ttl, *parts: None)
    monkeypatch.setattr(service, "_index_version", lambda: "release-2")
    monkeypatch.setattr(service, "_request", lambda method, path, **kwargs: {"query": "q", "results": []})
    client.get("/api/knowledge/search", params={"q": "脑膜瘤"})
    assert keys and keys[0][0] == "search" and keys[0][1] == "release-2"


def test_knowledge_cache_clear_requires_admin(environment, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app

    monkeypatch.setattr(service, "clear_cache", lambda: 7)
    with TestClient(app) as doctor:
        assert doctor.post("/api/auth/login", json={"username": "doctor", "password": "demo-change-me"}).status_code == 200
        assert doctor.post("/api/knowledge/cache/clear").status_code == 403
    with TestClient(app) as admin:
        assert admin.post("/api/auth/login", json={"username": "admin", "password": "demo-change-me"}).status_code == 200
        assert admin.post("/api/knowledge/cache/clear").json() == {"cleared": 7}


def test_cache_module_degrades_when_disabled(monkeypatch):
    from app.core import cache

    class _Settings:
        cache_enabled = False

    cache.reset()
    monkeypatch.setattr(cache, "get_settings", lambda: _Settings())
    assert cache.get("knowledge", "k") is None
    cache.set("knowledge", {"a": 1}, 10, "k")
    cache.reset()


def test_cache_backoff_skips_after_failure(monkeypatch):
    from app.core import cache

    class _Settings:
        cache_enabled = True

    cache.reset()
    monkeypatch.setattr(cache, "get_settings", lambda: _Settings())
    cache._degrade("boom")
    assert cache.get("knowledge", "k") is None     # 退避窗口内直接跳过
    cache.reset()
    assert cache._retry_after == 0.0


def test_cache_skips_oversized_values(monkeypatch):
    from app.core import cache

    stored: list = []

    class _FakeRedis:
        def set(self, key, value, ex=None):
            stored.append(value)

    class _Settings:
        cache_enabled = True
        cache_max_value_bytes = 16

    cache.reset()
    monkeypatch.setattr(cache, "_get_client", lambda: _FakeRedis())
    monkeypatch.setattr(cache, "get_settings", lambda: _Settings())
    cache.set("knowledge", {"big": "x" * 100}, 60, "k")
    assert stored == []                            # 超过上限，跳过写入
    cache.reset()


def test_search_many_batches_uncached_queries_and_reuses_cache(monkeypatch):
    store: dict = {}
    monkeypatch.setattr(service.cache, "get", lambda ns, *parts: store.get((ns, *parts)))
    monkeypatch.setattr(service.cache, "set",
                        lambda ns, value, ttl, *parts: store.__setitem__((ns, *parts), value))
    monkeypatch.setattr(service, "_index_version", lambda: "base")
    calls: list[list[str]] = []

    def fake_request(method, path, **kwargs):
        assert method == "POST" and path == "/search/batch"
        calls.append(list(kwargs["json"]["queries"]))
        return {"model": "stub", "results": [
            {"query": query, "count": 1,
             "results": [{"rank": 0, "chunk_id": f"c-{query}", "content": query}]}
            for query in kwargs["json"]["queries"]]}

    monkeypatch.setattr(service, "_request", fake_request)

    first = service.search_many(["a", "b", "a"], topk=3)
    assert calls == [["a", "b"]]
    assert [item["query"] for item in first] == ["a", "b"]
    assert all(item["cached"] is False for item in first)

    second = service.search_many(["a", "b"], topk=3)
    assert calls == [["a", "b"]]                   # 全部命中缓存，不再请求
    assert all(item["cached"] is True for item in second)

    service.search_many(["a", "c"], topk=3)
    assert calls == [["a", "b"], ["c"]]            # 只批量请求未命中的 c
