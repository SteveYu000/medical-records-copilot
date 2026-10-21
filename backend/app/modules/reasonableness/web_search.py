"""S3 二级检索 · 网络爬虫（移植自 HyKGE `utils/search_web`，即“北大项目”的二级爬虫检索）。

本地指南 RAG 无命中时，抓取 **A+医学百科**（`http://www.a-hospital.com/w/{实体}`）的实体
（病名）**首段摘要**作为二级证据，再按“查询—摘要”相似度阈值过滤后使用。

与上游差异：
- 不依赖 `requests`/`bs4`/`fake_useragent`/`kdlapi` 付费代理：使用 `httpx` + 标准库 `html.parser`，
  User-Agent 轮换用内置列表，代理可选（`REASONABLENESS_WEB_PROXY`）。
- 带磁盘缓存（JSON）与并发抓取，失败静默降级（返回 None），不影响主流程。
"""

from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote

import httpx

from app.core.config import get_settings

log = logging.getLogger(__name__)

BASE_URL = "http://www.a-hospital.com/w/"
NOT_FOUND_TITLE = "页面没找到"
DISAMBIGUATION_TEXT = "消歧义"
_USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:124.0) Gecko/20100101 Firefox/124.0",
]


class _FirstParagraph(HTMLParser):
    """提取 HTML 的 `<title>` 与第一个非空 `<p>` 文本（即百科摘要）。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self._buf: list[str] = []
        self._in_title = False
        self._in_p = False
        self._done = False

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "title":
            self._in_title = True
        elif tag == "p" and not self._done:
            self._in_p = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag == "p" and self._in_p:
            self._in_p = False
            if "".join(self._buf).strip():
                self._done = True

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        elif self._in_p and not self._done:
            self._buf.append(data)

    @property
    def text(self) -> str:
        return "".join(self._buf).strip()


class WebSearcher:
    """抓取 A+医学百科实体摘要；`fetch` 可注入以便测试。"""

    def __init__(self, *, timeout: float | None = None, proxy: str | None = None) -> None:
        settings = get_settings()
        self.timeout = timeout if timeout is not None else settings.reasonableness_web_timeout_seconds
        self.proxy = proxy if proxy is not None else (settings.reasonableness_web_proxy or None)
        self._ua_index = 0
        self._lock = threading.Lock()

    def _next_ua(self) -> str:
        with self._lock:
            ua = _USER_AGENTS[self._ua_index % len(_USER_AGENTS)]
            self._ua_index += 1
        return ua

    def fetch(self, url: str) -> httpx.Response:
        headers = {
            "User-Agent": self._next_ua(),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.8",
            "Connection": "close",
        }
        if self.proxy:
            try:
                return httpx.get(url, headers=headers, timeout=self.timeout, proxy=self.proxy, follow_redirects=True)
            except TypeError:  # 旧版 httpx 使用 proxies=
                return httpx.get(url, headers=headers, timeout=self.timeout, proxies=self.proxy, follow_redirects=True)
        return httpx.get(url, headers=headers, timeout=self.timeout, follow_redirects=True)

    def search_entity_description(self, query: str) -> str | None:
        name = (query or "").strip()
        if not name:
            return None
        try:
            response = self.fetch(BASE_URL + quote(name))
            if response.status_code != 200:
                return None
            parser = _FirstParagraph()
            parser.feed(response.text)
            text = parser.text
            if not text or NOT_FOUND_TITLE in (parser.title or "") or DISAMBIGUATION_TEXT in text:
                return None
            return text
        except Exception as exc:  # noqa: BLE001 - 网络失败静默降级
            log.warning("网络二级检索失败（%s）：%s", name, exc)
            return None

    def search_entity_descriptions(self, entity_names: list[str]) -> dict[str, str]:
        names = list(dict.fromkeys(n for n in entity_names if n and n.strip()))
        if not names:
            return {}
        with ThreadPoolExecutor(max_workers=min(8, len(names))) as pool:
            results = list(pool.map(self.search_entity_description, names))
        return {name: text for name, text in zip(names, results, strict=True) if text}


class EncyclopediaDictionary:
    """带 JSON 磁盘缓存的实体摘要字典（命中缓存则不再抓取）。"""

    def __init__(self, *, cache_file: str | Path | None = None, searcher: WebSearcher | None = None) -> None:
        path = cache_file or get_settings().reasonableness_web_cache_file or "data/web_description_cache.json"
        self.cache_file = Path(path)
        self.searcher = searcher or WebSearcher()
        self._lock = threading.RLock()
        self.cache: dict[str, str | None] = self._load()
        self._miss_at: dict[str, float] = {}

    def _load(self) -> dict[str, str | None]:
        try:
            if self.cache_file.is_file():
                loaded = json.loads(self.cache_file.read_text(encoding="utf-8"))
                # A failed historical request must not permanently hide a term that is reachable now.
                return {key: value for key, value in loaded.items() if isinstance(value, str) and value}
        except Exception as exc:  # noqa: BLE001
            log.warning("读取网络检索缓存失败：%s", exc)
        return {}

    def _save(self) -> None:
        try:
            with self._lock:
                self.cache_file.parent.mkdir(parents=True, exist_ok=True)
                self.cache_file.write_text(json.dumps(self.cache, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            log.warning("写入网络检索缓存失败：%s", exc)

    def lookup_word(self, word: str) -> str | None:
        name = (word or "").strip()
        if not name:
            return None
        return self.search_entity_descriptions([name]).get(name)

    def search_entity_descriptions(self, words: list[str]) -> dict[str, str]:
        names = list(dict.fromkeys(w for w in words if w and w.strip()))
        if not names:
            return {}
        now = time.monotonic()
        with self._lock:
            missing = [w for w in names if not self.cache.get(w)
                       and now - self._miss_at.get(w, float("-inf")) >= 60]
        if missing:
            fetched = self.searcher.search_entity_descriptions(missing)
            with self._lock:
                for name in missing:
                    self.cache[name] = fetched.get(name)
                    if not self.cache[name]:
                        self._miss_at[name] = time.monotonic()
                    else:
                        self._miss_at.pop(name, None)
            self._save()
        with self._lock:
            return {name: self.cache[name] for name in names if self.cache.get(name)}


_dictionary: EncyclopediaDictionary | None = None
_dictionary_lock = threading.Lock()


def dictionary() -> EncyclopediaDictionary:
    global _dictionary
    if _dictionary is None:
        with _dictionary_lock:
            if _dictionary is None:
                _dictionary = EncyclopediaDictionary()
    return _dictionary
