"""二级爬虫检索（移植 HyKGE utils/search_web）：抓取解析、缓存、相似度过滤。"""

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
