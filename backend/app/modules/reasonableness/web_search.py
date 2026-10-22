# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Fixed-source medical entity abstracts with bounded negative caching.

HTML is treated as source material. Callers remain responsible for validating
the retrieved evidence before including it in a clinical document.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx

from app.core.config import get_settings

BASE_URL = "http://www.a-hospital.com/w/"
NOT_FOUND_TITLE = "页面没找到"
DISAMBIGUATION_TEXT = "消歧义"
NEGATIVE_CACHE_SECONDS = 60.0
logger = logging.getLogger(__name__)


def _entity_names(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value.strip() for value in values if isinstance(value, str) and value.strip()))


class _FirstParagraph(HTMLParser):
    """Collect the title and first visible, nonempty paragraph of a page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self._summary = ""
        self._paragraph: list[str] | None = None
        self._title_depth = 0
        self._hidden: list[str] = []

    @property
    def text(self) -> str:
        return self._summary or "".join(self._paragraph or []).strip()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript"}:
            self._hidden.append(tag)
        if self._hidden:
            return
        if tag == "title":
            self._title_depth += 1
        if tag == "p" and not self._summary:
            self._finish_paragraph()
            if not self._summary:
                self._paragraph = []
        elif tag == "br" and self._paragraph is not None:
            self._paragraph.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self._hidden:
            if tag == self._hidden[-1]:
                self._hidden.pop()
            return
        if tag == "title":
            self._title_depth = max(0, self._title_depth - 1)
        elif tag == "p":
            self._finish_paragraph()

    def handle_data(self, data: str) -> None:
        if self._hidden:
            return
        if self._title_depth:
            self.title += data
        elif self._paragraph is not None and not self._summary:
            self._paragraph.append(data)

    def _finish_paragraph(self) -> None:
        if self._paragraph is not None:
            self._summary = "".join(self._paragraph).strip()
            self._paragraph = None


class WebSearcher:
    """Fetch entity pages from one fixed encyclopedia; failures yield no result."""

    def __init__(self, *, timeout: float | None = None, proxy: str | None = None) -> None:
        settings = get_settings()
        self.timeout = settings.reasonableness_web_timeout_seconds if timeout is None else timeout
        self.proxy = (settings.reasonableness_web_proxy or None) if proxy is None else proxy

    def fetch(self, url: str) -> httpx.Response:
        address = urlsplit(url)
        if address.scheme not in {"http", "https"} or address.netloc != "www.a-hospital.com" or not address.path.startswith("/w/"):
            raise ValueError("Only A+ medical encyclopedia entity URLs are supported")
        return httpx.get(
            url, timeout=self.timeout, proxy=self.proxy or None, follow_redirects=True,
            headers={"User-Agent": "MedicalRecordsCopilot/0.1 (+entity-reference-lookup)",
                     "Accept": "text/html,application/xhtml+xml", "Accept-Language": "zh-CN,zh;q=0.8"},
        )

    def search_entity_description(self, query: str) -> str | None:
        names = _entity_names([query])
        if not names:
            return None
        try:
            response = self.fetch(BASE_URL + quote(names[0], safe=""))
            if response.status_code != 200:
                return None
            page = _FirstParagraph()
            page.feed(response.text)
            page.close()
            if NOT_FOUND_TITLE in page.title or DISAMBIGUATION_TEXT in page.title or DISAMBIGUATION_TEXT in page.text:
                return None
            return page.text or None
        except Exception as exc:  # noqa: BLE001 - Retrieval is optional evidence; callers can continue without it.
            logger.warning("Medical entity lookup unavailable: %s", type(exc).__name__)
            return None

    def search_entity_descriptions(self, entity_names: list[str]) -> dict[str, str]:
        names = _entity_names(entity_names)
        if not names:
            return {}
        with ThreadPoolExecutor(max_workers=min(8, len(names)), thread_name_prefix="entity-lookup") as executor:
            descriptions = executor.map(self.search_entity_description, names)
            return {name: text for name, text in zip(names, descriptions, strict=True) if text}


class EncyclopediaDictionary:
    """Thread-safe positive cache, short-lived misses, and atomic JSON snapshots.

    Only successful abstracts are persisted. Historical null entries are ignored
    on load, so an old network outage never prevents a later successful lookup.
    Concurrent requests for the same term share one in-flight fetch.
    """

    def __init__(self, *, cache_file: str | Path | None = None, searcher: WebSearcher | None = None) -> None:
        configured_path = cache_file or get_settings().reasonableness_web_cache_file
        self.cache_file = Path(configured_path or "data/web_description_cache.json")
        self.searcher = searcher if searcher is not None else WebSearcher()
        self._condition = threading.Condition(threading.RLock())
        self._pending: set[str] = set()
        self._retry_after: dict[str, float] = {}
        self.cache: dict[str, str | None] = self._load()

    def _load(self) -> dict[str, str | None]:
        try:
            content = json.loads(self.cache_file.read_text(encoding="utf-8"))
            if isinstance(content, dict):
                return {name.strip(): text for name, text in content.items()
                        if isinstance(name, str) and name.strip() and isinstance(text, str) and text.strip()}
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            logger.warning("Medical entity cache could not be read: %s", type(exc).__name__)
        return {}

    def _save(self) -> None:
        temporary: Path | None = None
        try:
            with self._condition:
                self.cache_file.parent.mkdir(parents=True, exist_ok=True)
                snapshot = {name: text for name, text in self.cache.items() if text}
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.cache_file.parent,
                                                 prefix=f".{self.cache_file.name}.", suffix=".tmp", delete=False) as handle:
                    temporary = Path(handle.name)
                    json.dump(snapshot, handle, ensure_ascii=False, sort_keys=True)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, self.cache_file)
        except OSError as exc:
            logger.warning("Medical entity cache could not be saved: %s", type(exc).__name__)
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    logger.warning("Medical entity temporary cache could not be removed")

    def lookup_word(self, word: str) -> str | None:
        names = _entity_names([word])
        return self.search_entity_descriptions(names).get(names[0]) if names else None

    def search_entity_descriptions(self, words: list[str]) -> dict[str, str]:
        names = _entity_names(words)
        if not names:
            return {}
        with self._condition:
            now = time.monotonic()
            claimed = [name for name in names if not self.cache.get(name) and name not in self._pending
                       and self._retry_after.get(name, float("-inf")) <= now]
            self._pending.update(claimed)
        if claimed:
            fetched: dict[str, str] = {}
            try:
                response = self.searcher.search_entity_descriptions(claimed)
                if isinstance(response, dict):
                    fetched = response
            except Exception as exc:  # noqa: BLE001 - A failing injected provider must also release waiting requests.
                logger.warning("Medical entity batch lookup unavailable: %s", type(exc).__name__)
            finally:
                with self._condition:
                    retry_at = time.monotonic() + NEGATIVE_CACHE_SECONDS
                    for name in claimed:
                        text = fetched.get(name)
                        if isinstance(text, str) and text.strip():
                            self.cache[name] = text
                            self._retry_after.pop(name, None)
                        else:
                            self.cache[name] = None
                            self._retry_after[name] = retry_at
                    self._pending.difference_update(claimed)
                    self._condition.notify_all()
            self._save()
        with self._condition:
            self._condition.wait_for(lambda: not any(name in self._pending for name in names))
            return {name: text for name in names if isinstance(text := self.cache.get(name), str) and text}


_dictionary: EncyclopediaDictionary | None = None
_dictionary_lock = threading.Lock()


def dictionary() -> EncyclopediaDictionary:
    global _dictionary
    with _dictionary_lock:
        if _dictionary is None:
            _dictionary = EncyclopediaDictionary()
        return _dictionary
