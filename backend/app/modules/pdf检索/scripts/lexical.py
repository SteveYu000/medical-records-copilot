# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Character-bigram inverted index for exact phrase recall.

Search is "dynamic queries × static chunks": for each query we intersect the
postings of its character bigrams, then verify candidates with an exact substring
count. This is the cheap equivalent of Aho-Corasick for a small, per-request
query set; a fixed large term dictionary would instead build AC once at index
time.
"""

from __future__ import annotations

import unicodedata


def fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").casefold()


def _bigrams(text: str) -> dict[str, None]:
    return dict.fromkeys(text[index:index + 2] for index in range(len(text) - 1))


def build(chunks: list[dict]) -> dict:
    """Build `{ids, texts, lengths, postings}` for the given child chunks."""
    ids: list[str] = []
    texts: list[str] = []
    lengths: list[int] = []
    postings: dict[str, list[int]] = {}
    for index, chunk in enumerate(chunks):
        text = fold(chunk.get("content"))
        ids.append(str(chunk.get("chunk_id") or index))
        texts.append(text)
        lengths.append(len(text))
        for gram in _bigrams(text):
            postings.setdefault(gram, []).append(index)
    return {"ids": ids, "texts": texts, "lengths": lengths, "postings": postings}


def search(index: dict | None, query: str, topk: int = 30) -> list[str]:
    """Return child chunk ids containing `query` literally, ranked by frequency."""
    if not index:
        return []
    needle = fold(query)
    if len(needle) < 2:
        return []
    postings = index.get("postings") or {}
    lists = []
    for gram in _bigrams(needle):
        posting = postings.get(gram)
        if posting is None:
            return []
        lists.append(posting)
    if not lists:
        return []
    lists.sort(key=len)
    candidates = set(lists[0])
    for posting in lists[1:]:
        candidates.intersection_update(posting)
        if not candidates:
            return []
    texts = index.get("texts") or []
    lengths = index.get("lengths") or []
    ids = index.get("ids") or []
    scored = []
    for position in candidates:
        text = texts[position]
        count = text.count(needle)
        if count:
            scored.append((count, lengths[position], ids[position]))
    scored.sort(key=lambda item: (-item[0], item[1], item[2]))
    return [item[2] for item in scored[:topk]]
