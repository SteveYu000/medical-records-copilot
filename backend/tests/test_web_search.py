# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""固定医学百科来源检索：抓取解析、缓存、相似度过滤。

实时检索自己的关键词（会真实访问 A+医学百科）：

    python tests/test_web_search.py 脑膜瘤 肺炎
    # 或
    $env:WEB_SEARCH_KEYWORD="脑膜瘤"; python -m pytest tests/test_web_search.py -s -k live
"""

import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import Settings  # noqa: E402
from app.modules.reasonableness import service, web_search  # noqa: E402


class _FakeResponse:
    def __init__(self, text: str, status_code: int = 200) -> None:
        self.text = text
        self.status_code = status_code


def _live_lookup(keyword: str) -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001 - pytest 捕获流可能不支持 reconfigure
        pass
    searcher = web_search.WebSearcher()
    url = web_search.BASE_URL + quote(keyword)
    print(f"\n关键词: {keyword}")
    print(f"请求地址: {url}")
    started = time.perf_counter()
    try:
        response = searcher.fetch(url)
    except Exception as exc:  # noqa: BLE001 - 手动排查时打印真实异常
        print(f"请求失败: {exc!r}")
        return
    print(f"HTTP 状态: {response.status_code}  耗时: {time.perf_counter() - started:.2f}s")
    if response.status_code != 200:
        print("检索结果: None")
        return
    parser = web_search._FirstParagraph()
    parser.feed(response.text)
    accepted = (bool(parser.text)
                and web_search.NOT_FOUND_TITLE not in parser.title
                and web_search.DISAMBIGUATION_TEXT not in parser.text)
    print(f"页面标题: {parser.title or '(空)'}")
    print(f"首段摘要: {parser.text or '(未解析到)'}")
    print(f"过滤后结果: {(parser.text if accepted else None)!r}")


def test_first_paragraph_extracts_title_and_abstract():
    html = ("<html><head><title>脑膜瘤</title></head><body>"
            "<div>导航</div><p>脑膜瘤是起源于脑膜及脑膜间隙的衍生物。</p><p>第二段</p></body></html>")
    parser = web_search._FirstParagraph()
    parser.feed(html)
    assert parser.title == "脑膜瘤"
    assert parser.text.startswith("脑膜瘤是起源于")


def test_web_searcher_returns_abstract(monkeypatch):
    searcher = web_search.WebSearcher()
    monkeypatch.setattr(searcher, "fetch",
                        lambda url: _FakeResponse("<title>脑膜瘤</title><p>脑膜瘤是颅内常见良性肿瘤。</p>"))
    assert searcher.search_entity_description("脑膜瘤") == "脑膜瘤是颅内常见良性肿瘤。"


def test_web_searcher_handles_missing_disambiguation_and_error(monkeypatch):
    searcher = web_search.WebSearcher()
    monkeypatch.setattr(searcher, "fetch", lambda url: _FakeResponse("<title>页面没找到！</title><p>x</p>"))
    assert searcher.search_entity_description("不存在") is None

    monkeypatch.setattr(searcher, "fetch", lambda url: _FakeResponse("<title>消歧义</title><p>这是一个消歧义页</p>"))
    assert searcher.search_entity_description("歧义") is None

    monkeypatch.setattr(searcher, "fetch", lambda url: _FakeResponse("", status_code=404))
    assert searcher.search_entity_description("错") is None


def test_web_searcher_swallows_network_errors(monkeypatch):
    searcher = web_search.WebSearcher()

    def _boom(url):
        raise RuntimeError("network down")

    monkeypatch.setattr(searcher, "fetch", _boom)
    assert searcher.search_entity_description("脑膜瘤") is None


def test_dictionary_caches_lookups(tmp_path):
    calls = {"n": 0}

    class _Searcher(web_search.WebSearcher):
        def search_entity_description(self, query):
            calls["n"] += 1
            return f"{query} 的摘要"

    cache_file = tmp_path / "cache.json"
    dictionary = web_search.EncyclopediaDictionary(cache_file=cache_file, searcher=_Searcher())
    assert dictionary.lookup_word("脑膜瘤") == "脑膜瘤 的摘要"
    assert dictionary.lookup_word("脑膜瘤") == "脑膜瘤 的摘要"  # 命中缓存
    assert calls["n"] == 1
    assert cache_file.is_file()


def test_dictionary_caches_negative_result(tmp_path):
    class _Searcher(web_search.WebSearcher):
        def search_entity_description(self, query):
            return None

    dictionary = web_search.EncyclopediaDictionary(cache_file=tmp_path / "c.json", searcher=_Searcher())
    assert dictionary.search_entity_descriptions(["不存在"]) == {}


def test_historical_negative_cache_does_not_hide_reachable_terms(tmp_path):
    path = tmp_path / "cached.json"
    path.write_text(json.dumps({"药物术语": None}), encoding="utf-8")

    class Searcher:
        def search_entity_descriptions(self, names):
            return {name: name + "的公开摘要" for name in names}

    dictionary = web_search.EncyclopediaDictionary(cache_file=path, searcher=Searcher())
    assert dictionary.lookup_word("药物术语") == "药物术语的公开摘要"


def test_negative_cache_retries_after_bounded_backoff(tmp_path, monkeypatch):
    clock = [100.0]
    calls = []
    monkeypatch.setattr(web_search.time, "monotonic", lambda: clock[0])

    class Searcher:
        def search_entity_descriptions(self, names):
            calls.extend(names)
            return {} if len(calls) == 1 else {names[0]: "术语摘要"}

    dictionary = web_search.EncyclopediaDictionary(cache_file=tmp_path / "cached.json", searcher=Searcher())
    assert dictionary.lookup_word("术语") is None
    assert dictionary.lookup_word("术语") is None and len(calls) == 1
    clock[0] += 61
    assert dictionary.lookup_word("术语") == "术语摘要" and len(calls) == 2


def test_web_guidelines_filters_by_similarity(monkeypatch):
    monkeypatch.setattr(service, "get_settings",
                        lambda: Settings(reasonableness_web_sim_threshold=0.5))

    class _Dict:
        def search_entity_descriptions(self, names):
            return {"脑膜瘤": "脑膜瘤摘要", "肺炎": "肺炎摘要"}

    monkeypatch.setattr(service.web_search, "dictionary", lambda: _Dict())
    # 查询≈[1,0]；脑膜瘤≈[0.9,0.1]（相似度高，保留）；肺炎≈[0,1]（相似度 0，丢弃）
    monkeypatch.setattr(service.knowledge, "embed", lambda texts: [[1.0, 0.0], [0.9, 0.1], [0.0, 1.0]])

    items = service._web_guidelines(["脑膜瘤", "肺炎"], "脑膜瘤")
    assert [item["parent_chunk_id"] for item in items] == ["web:脑膜瘤"]
    assert items[0]["doc_id"] == "web:a-hospital.com"
    assert items[0]["relevance_label"] == "高度相关"
    assert items[0]["relevance"] > 0.9


def test_web_guidelines_without_embedder_keeps_all(monkeypatch):
    monkeypatch.setattr(service, "get_settings", lambda: Settings())

    class _Dict:
        def search_entity_descriptions(self, names):
            return {"脑膜瘤": "摘要A", "肺炎": "摘要B"}

    def _boom(texts):
        raise RuntimeError("no embedder")

    monkeypatch.setattr(service.web_search, "dictionary", lambda: _Dict())
    monkeypatch.setattr(service.knowledge, "embed", _boom)
    items = service._web_guidelines(["脑膜瘤", "肺炎"], "脑膜瘤")
    assert {item["parent_chunk_id"] for item in items} == {"web:脑膜瘤", "web:肺炎"}
    assert all(item["low_confidence"] for item in items)

def test_first_paragraph_skips_empty_paragraphs():
    parser = web_search._FirstParagraph()
    parser.feed("<title>脑膜瘤</title><p> </p><p>第一段有效文本</p><p>第二段</p>")
    assert parser.title == "脑膜瘤"
    assert parser.text == "第一段有效文本"


def test_web_searcher_encodes_entity_url_and_skips_blank(monkeypatch):
    searcher = web_search.WebSearcher()
    urls = []
    monkeypatch.setattr(searcher, "fetch",
                        lambda url: (urls.append(url) or _FakeResponse("<p>摘要</p>")))
    assert searcher.search_entity_description("脑 膜瘤") == "摘要"
    assert urls == [web_search.BASE_URL + quote("脑 膜瘤")]
    assert searcher.search_entity_description("   ") is None
    assert len(urls) == 1


def test_web_searcher_deduplicates_and_skips_blank_entities(monkeypatch):
    searcher = web_search.WebSearcher()
    seen = []
    monkeypatch.setattr(searcher, "search_entity_description",
                        lambda name: (seen.append(name) or name + "摘要"))
    result = searcher.search_entity_descriptions(["脑膜瘤", " ", "脑膜瘤", "肺炎"])
    assert seen == ["脑膜瘤", "肺炎"]
    assert result == {"脑膜瘤": "脑膜瘤摘要", "肺炎": "肺炎摘要"}


def test_dictionary_reads_persisted_cache_without_fetching(tmp_path):
    cache_file = tmp_path / "cache.json"
    cache_file.write_text(json.dumps({"脑膜瘤": "缓存摘要"}, ensure_ascii=False), encoding="utf-8")

    class _Searcher(web_search.WebSearcher):
        def search_entity_description(self, query):
            raise AssertionError("命中缓存时不应抓取")

    dictionary = web_search.EncyclopediaDictionary(cache_file=cache_file, searcher=_Searcher())
    assert dictionary.lookup_word("脑膜瘤") == "缓存摘要"
    assert dictionary.search_entity_descriptions(["脑膜瘤"]) == {"脑膜瘤": "缓存摘要"}


def test_dictionary_fetches_only_missing_entries(tmp_path):
    cache_file = tmp_path / "cache.json"
    cache_file.write_text(json.dumps({"已有": "旧摘要"}, ensure_ascii=False), encoding="utf-8")
    calls = []

    class _Searcher(web_search.WebSearcher):
        def search_entity_descriptions(self, names):
            calls.extend(names)
            return {name: name + "摘要" for name in names}

    dictionary = web_search.EncyclopediaDictionary(cache_file=cache_file, searcher=_Searcher())
    result = dictionary.search_entity_descriptions(["已有", "新增", "新增"])
    assert calls == ["新增"]
    assert result == {"已有": "旧摘要", "新增": "新增摘要"}
    assert json.loads(cache_file.read_text(encoding="utf-8"))["新增"] == "新增摘要"


def test_first_paragraph_ignores_script_and_style_contents():
    parser = web_search._FirstParagraph()
    parser.feed("<title>术语</title><p><style>.hidden{}</style>术语<b>介绍</b>"
                "<script>untrusted()</script>&amp;说明</p><p>不读取第二段</p>")
    assert parser.text == "术语介绍&说明"


def test_dictionary_coalesces_concurrent_requests_for_same_term(tmp_path):
    entered = threading.Event()
    release = threading.Event()
    start = threading.Barrier(6)
    calls = []

    class Searcher:
        def search_entity_descriptions(self, names):
            calls.append(tuple(names))
            entered.set()
            assert release.wait(timeout=5)
            return {name: name + "摘要" for name in names}

    dictionary = web_search.EncyclopediaDictionary(cache_file=tmp_path / "cache.json", searcher=Searcher())

    def lookup():
        start.wait(timeout=5)
        return dictionary.lookup_word("术语")

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(lookup) for _ in range(6)]
        try:
            assert entered.wait(timeout=5)
        finally:
            release.set()
        assert [future.result(timeout=5) for future in futures] == ["术语摘要"] * 6
    assert calls == [("术语",)]
    assert json.loads((tmp_path / "cache.json").read_text(encoding="utf-8")) == {"术语": "术语摘要"}


def test_cache_write_failure_preserves_previous_snapshot_and_memory(tmp_path, monkeypatch):
    cache_file = tmp_path / "cache.json"
    cache_file.write_text(json.dumps({"已有": "旧摘要"}), encoding="utf-8")

    class Searcher:
        def search_entity_descriptions(self, names):
            return {name: name + "摘要" for name in names}

    dictionary = web_search.EncyclopediaDictionary(cache_file=cache_file, searcher=Searcher())

    def deny_replace(source, target):
        raise PermissionError("Read-only cache destination")

    monkeypatch.setattr(web_search.os, "replace", deny_replace)
    assert dictionary.lookup_word("新增") == "新增摘要"
    assert dictionary.lookup_word("已有") == "旧摘要"
    assert json.loads(cache_file.read_text(encoding="utf-8")) == {"已有": "旧摘要"}
    assert list(tmp_path.glob("*.tmp")) == []


def test_dictionary_rejects_invalid_cache_shape_and_recovers(tmp_path):
    cache_file = tmp_path / "cache.json"
    cache_file.write_text('["invalid old cache"]', encoding="utf-8")

    class Searcher:
        def search_entity_descriptions(self, names):
            return {name: name + "摘要" for name in names}

    dictionary = web_search.EncyclopediaDictionary(cache_file=cache_file, searcher=Searcher())
    assert dictionary.lookup_word("术语") == "术语摘要"
    assert json.loads(cache_file.read_text(encoding="utf-8")) == {"术语": "术语摘要"}


def test_dictionary_provider_failure_is_a_short_lived_miss(tmp_path, monkeypatch):
    clock = [0.0]
    calls = []
    monkeypatch.setattr(web_search.time, "monotonic", lambda: clock[0])

    class Searcher:
        def search_entity_descriptions(self, names):
            calls.extend(names)
            raise RuntimeError("Unavailable provider")

    dictionary = web_search.EncyclopediaDictionary(cache_file=tmp_path / "cache.json", searcher=Searcher())
    assert dictionary.lookup_word("术语") is None
    assert dictionary.lookup_word("术语") is None
    assert calls == ["术语"]
    clock[0] += 61
    assert dictionary.lookup_word("术语") is None
    assert calls == ["术语", "术语"]


def test_web_guidelines_limits_entities_and_results(monkeypatch):
    monkeypatch.setattr(service, "get_settings", lambda: Settings(
        reasonableness_web_enable=True, reasonableness_web_max_entities=2, review_top_parents=1))
    names = []

    class _Dict:
        def search_entity_descriptions(self, values):
            names.extend(values)
            return {"A": "摘要A", "B": "摘要B", "C": "摘要C"}

    def _no_embed(texts):
        raise RuntimeError("no embedder")

    monkeypatch.setattr(service.web_search, "dictionary", lambda: _Dict())
    monkeypatch.setattr(service.knowledge, "embed", _no_embed)
    items = service._web_guidelines(["A", "A", "B", "C"], "A")
    assert names == ["A", "B"]
    assert len(items) == 1
    assert items[0]["parent_chunk_id"] == "web:A"
    assert items[0]["low_confidence"] is True


def test_live_keyword_lookup():
    """设置 WEB_SEARCH_KEYWORD 后执行真实网络检索；用 pytest -s 查看输出。"""
    keyword = (os.environ.get("WEB_SEARCH_KEYWORD") or "").strip()
    if not keyword:
        import pytest
        pytest.skip("设置 WEB_SEARCH_KEYWORD 后执行实时检索")
    _live_lookup(keyword)


if __name__ == "__main__":
    keywords = [arg.strip() for arg in sys.argv[1:] if arg.strip()]
    if not keywords:
        fallback = (os.environ.get("WEB_SEARCH_KEYWORD") or "").strip()
        keywords = [fallback] if fallback else []
    if not keywords:
        print("用法: python tests/test_web_search.py 关键词 [关键词...]")
        raise SystemExit(2)
    for keyword in keywords:
        _live_lookup(keyword)
