# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Local accepted-continuation memory backed by a bounded trie.

The trie only recalls phrases this doctor previously accepted for the same
encounter, department and section. It never generates new text and never
crosses patient boundaries. API completion remains the fallback.
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select

from app.core.config import get_settings
from app.modules.completion.models import CompletionMemory

SEP = "\x1f"
TOKEN_SPLIT = re.compile(r"[，。；！？：,;!?\s\n]")
FORBIDDEN = re.compile(r"[，。；！？：,;!?\n\r]")


@dataclass(slots=True)
class _Entry:
    text: str
    replace_tail: str
    accept_count: int
    reject_count: int
    last_used_at: float
    source: str = "memory"


@dataclass(slots=True)
class LocalResult:
    items: list[dict]
    confident: bool


class _Trie:
    def __init__(self) -> None:
        self.root: dict = {}

    def insert(self, key: str, entry: _Entry) -> None:
        node = self.root
        for char in key:
            node = node.setdefault(char, {})
        node["$"] = entry

    def complete(self, prefix: str, *, limit: int, max_nodes: int = 5000) -> list[_Entry]:
        node = self.root
        for char in prefix:
            node = node.get(char)
            if node is None:
                return []
        found: list[_Entry] = []
        stack = [(node, 0)]
        visited = 0
        while stack and visited < max_nodes and len(found) < limit:
            node, depth = stack.pop()
            visited += 1
            entry = node.get("$")
            if entry is not None:
                found.append(entry)
            if depth >= 80:
                continue
            for char, child in node.items():
                if char != "$":
                    stack.append((child, depth + 1))
        return found


def _wilson_lower(accepts: int, total: int, z: float = 1.96) -> float:
    if total <= 0:
        return 0.0
    p = accepts / total
    denominator = 1 + z * z / total
    centre = p + z * z / (2 * total)
    margin = z * math.sqrt((p * (1 - p) + z * z / (4 * total)) / total)
    return max(0.0, (centre - margin) / denominator)


def _token(prefix: str) -> str:
    return TOKEN_SPLIT.split(prefix)[-1][-8:]


def _valid_text(text: str) -> bool:
    return (isinstance(text, str) and 0 < len(text) <= 64
            and not FORBIDDEN.search(text)
            and not any(ord(char) < 32 for char in text))


class _Cache:
    def __init__(self) -> None:
        self._items: dict[tuple, tuple[float, _Trie]] = {}
        self._lock = threading.RLock()

    def get(self, db, key: tuple, ttl: int) -> _Trie:
        now = time.time()
        with self._lock:
            cached = self._items.get(key)
            if cached and now - cached[0] < ttl:
                return cached[1]
        trie = self._build(db, key)
        with self._lock:
            self._items[key] = (now, trie)
        return trie

    def invalidate(self, key: tuple) -> None:
        with self._lock:
            self._items.pop(key, None)

    @staticmethod
    def _build(db, key: tuple) -> _Trie:
        actor_id, department, section, patient_scope = key
        rows = db.scalars(select(CompletionMemory).where(
            CompletionMemory.actor_id == actor_id,
            CompletionMemory.department == department,
            CompletionMemory.section == section,
            CompletionMemory.patient_scope == patient_scope,
        )).all()
        trie = _Trie()
        for row in rows:
            trie.insert(row.context_key + SEP + row.text, _Entry(
                text=row.text, replace_tail=row.replace_tail,
                accept_count=row.accept_count, reject_count=row.reject_count,
                last_used_at=row.last_used_at,
            ))
        return trie


class _GlobalIndex:
    """Static phrase index built from de-identified guideline chunks."""

    def __init__(self) -> None:
        self._trie = _Trie()
        self._vocab: set[str] = set()
        self._loaded = False
        self._lock = threading.RLock()

    def get(self) -> _Trie:
        settings = get_settings()
        with self._lock:
            if self._loaded:
                return self._trie
            self._loaded = True
            path = Path(settings.completion_corpus_path)
            if not path.is_absolute():
                path = Path.cwd() / path
            if not path.is_file():
                return self._trie
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return self._trie
            self._vocab = {str(item.get("text", "")) for item in payload.get("vocab", [])
                           if item.get("text")}
            for item in payload.get("phrases", []):
                tokens = item.get("tokens") or []
                count = int(item.get("count") or 0)
                if count < settings.completion_corpus_min_count:
                    continue
                for start in range(len(tokens)):
                    text = "".join(tokens[start:])
                    if not _valid_text(text) or len(text) > 64:
                        continue
                    self._trie.insert(text, _Entry(
                        text=text, replace_tail="", accept_count=count, reject_count=0,
                        last_used_at=0.0, source="corpus",
                    ))
            return self._trie

    @property
    def vocab(self) -> set[str]:
        return self._vocab


_cache = _Cache()
_global = _GlobalIndex()


def _global_candidates(token: str, limit: int) -> LocalResult:
    settings = get_settings()
    if not settings.completion_corpus_enabled:
        return LocalResult([], False)
    trie = _global.get()
    if not trie.root:
        return LocalResult([], False)

    def collect(head: str) -> dict[str, tuple[float, float, dict, int]]:
        best: dict[str, tuple[float, float, dict, int]] = {}
        for entry in trie.complete(head, limit=limit * 16):
            text = entry.text
            if entry.source != "corpus" or not text.startswith(head) or text == head:
                continue
            if entry.accept_count < settings.completion_corpus_min_count:
                continue
            confidence = min(1.0, entry.accept_count / 20.0)
            score = (confidence
                     + 0.05 * ((len(text) - len(head)) / 24)
                     + 0.4 * (len(head) / max(1, len(token))))
            item = {"text": text, "replace_tail": head, "source_ids": []}
            previous = best.get(text)
            if previous is None or score > previous[0]:
                best[text] = (score, confidence, item, entry.accept_count)
        return best

    def result(best: dict[str, tuple[float, float, dict, int]]) -> LocalResult:
        ranked = sorted(best.values(), key=lambda item: item[0], reverse=True)[:limit]
        if not ranked:
            return LocalResult([], False)
        margin = ranked[0][0] - ranked[1][0] if len(ranked) > 1 else 1.0
        required_margin = 0.0 if len(token) >= 2 else 0.05
        confident = (ranked[0][3] >= settings.completion_corpus_min_count
                     and ranked[0][1] >= settings.completion_corpus_confidence
                     and margin >= required_margin)
        return LocalResult([item[2] for item in ranked], confident)

    full = collect(token)
    if full:
        return result(full)
    if token in _global.vocab:
        return LocalResult([], False)
    for length in range(min(len(token) - 1, 8), 0, -1):
        head = token[-length:]
        if head in _global.vocab:
            return result(collect(head))
    return LocalResult([], False)


def _scope(actor_id: str, department: str, section: str, encounter_id: str) -> tuple:
    return actor_id, department or "", section, encounter_id


def candidates(db, *, actor_id: str, department: str, section: str, encounter_id: str,
               prefix: str, limit: int = 3) -> LocalResult:
    settings = get_settings()
    token = _token(prefix or "")
    if not token:
        return LocalResult([], False)
    trie = _cache.get(db, _scope(actor_id, department, section, encounter_id),
                      settings.completion_memory_cache_seconds)
    max_context = settings.completion_memory_context_chars
    min_accepts = settings.completion_memory_min_accepts
    now = time.time()
    best: dict[str, tuple[float, float, dict, int, int]] = {}

    def collect(head: str, head_len: int) -> None:
        context = prefix[:-head_len] if head_len else prefix
        for context_len in range(min(len(context), max_context), -1, -1):
            query = (context[-context_len:] if context_len else "") + SEP + head
            for entry in trie.complete(query, limit=limit * 16):
                text = entry.text
                if not _valid_text(text) or text == head or not text.startswith(head):
                    continue
                total = entry.accept_count + entry.reject_count
                confidence = _wilson_lower(entry.accept_count, total)
                if entry.accept_count < min_accepts or confidence <= 0:
                    continue
                recency = math.exp(-max(0.0, now - entry.last_used_at) / (90 * 86400))
                score = (confidence
                         + 0.02 * (context_len / max_context if max_context else 0)
                         + 0.01 * (head_len / 8)
                         + 0.05 * recency)
                item = {"text": text, "replace_tail": head, "source_ids": []}
                previous = best.get(text)
                if previous is None or score > previous[0]:
                    best[text] = (score, confidence, item, entry.accept_count, entry.reject_count)

    for head_len in range(min(len(token), 8), 0, -1):
        collect(token[-head_len:], head_len)
    if not best:
        collect("", 0)

    ranked = sorted(best.values(), key=lambda item: item[0], reverse=True)[:limit]
    items = [item[2] for item in ranked]
    if items:
        top = ranked[0]
        margin = top[0] - ranked[1][0] if len(ranked) > 1 else 1.0
        confident = (top[3] >= min_accepts
                     and top[1] >= settings.completion_memory_confidence
                     and margin >= 0.08)
        if confident:
            return LocalResult(items, True)

    corpus = _global_candidates(token, limit)
    if corpus.confident:
        return corpus
    return LocalResult(items, False) if items else corpus


def remember(db, *, actor_id: str, department: str, section: str, encounter_id: str,
             prefix: str, candidate: dict, action: str) -> None:
    settings = get_settings()
    text = str(candidate.get("text") or "").strip()
    if not _valid_text(text):
        return
    tail = str(candidate.get("replace_tail") or "")
    if tail and prefix.endswith(tail):
        context = prefix[:-len(tail)]
    else:
        context = prefix
    context_key = context[-settings.completion_memory_context_chars:]
    key = _scope(actor_id, department, section, encounter_id)
    row = db.scalar(select(CompletionMemory).where(
        CompletionMemory.actor_id == actor_id,
        CompletionMemory.department == key[1],
        CompletionMemory.section == section,
        CompletionMemory.patient_scope == encounter_id,
        CompletionMemory.context_key == context_key,
        CompletionMemory.text == text,
        CompletionMemory.replace_tail == tail,
    ))
    now = time.time()
    if row is None:
        if action == "undone":
            return
        row = CompletionMemory(actor_id=actor_id, department=key[1], section=section,
                               patient_scope=encounter_id, context_key=context_key,
                               text=text, replace_tail=tail, accept_count=0, reject_count=0,
                               last_used_at=now)
        db.add(row)
    if action == "accepted":
        row.accept_count += 1
        row.last_used_at = now
    elif action == "rejected":
        row.reject_count += 1
    elif action in {"undone", "modified"}:
        row.accept_count = max(0, row.accept_count - 1)
    else:
        return
    db.flush()
    _cache.invalidate(key)
