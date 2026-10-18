"""二级爬虫检索（移植 HyKGE utils/search_web）：抓取解析、缓存、相似度过滤。"""

import json
from urllib.parse import quote

from app.core.config import Settings
from app.modules.reasonableness import service, web_search


class _FakeResponse:
    def __init__(self, text: str, status_code: int = 200) -> None:
        self.text = text
        self.status_code = status_code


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
    cache_file.write_text(json.dumps({"脑膜瘤": "缓存摘要", "不存在": None}, ensure_ascii=False), encoding="utf-8")

    class _Searcher(web_search.WebSearcher):
        def search_entity_description(self, query):
            raise AssertionError("命中缓存时不应抓取")

    dictionary = web_search.EncyclopediaDictionary(cache_file=cache_file, searcher=_Searcher())
    assert dictionary.lookup_word("脑膜瘤") == "缓存摘要"
    assert dictionary.lookup_word("不存在") is None
    assert dictionary.search_entity_descriptions(["脑膜瘤", "不存在"]) == {"脑膜瘤": "缓存摘要"}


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
