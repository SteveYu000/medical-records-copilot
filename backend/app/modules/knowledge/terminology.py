# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Small read-only term lookup over the existing local guideline chunks.

The HTTP hybrid retriever stays the preferred provider. This exact-phrase
fallback needs no embedding model, GPU or separately built vector index.
"""

import json
from functools import lru_cache
from pathlib import Path
from threading import Lock

from app.core.config import get_settings

_load_lock = Lock()


def source_path():
    setting = get_settings().document_local_knowledge_path.strip()
    if setting:
        return Path(setting).resolve()
    config_path = Path(__file__).resolve().parents[1] / "pdf检索" / "config.json"
    try:
        config = json.loads(config_path.read_text(encoding="utf-8-sig"))
        return (config_path.parent / config["chunk_source"]).resolve()
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _fingerprint():
    root = source_path()
    if not root or not root.exists():
        return ()
    paths = [root] if root.is_file() else sorted(root.rglob("*.jsonl"))
    files, total = [], 0
    for path in paths[:64]:
        stat = path.stat()
        if stat.st_size > 64 * 1024 * 1024 or total + stat.st_size > 64 * 1024 * 1024:
            continue
        total += stat.st_size
        files.append((str(path), stat.st_mtime_ns, stat.st_size))
    return tuple(files)


@lru_cache(maxsize=2)
def _load(fingerprint):
    rows, seen, text_count = [], set(), 0
    for filename, _mtime, _size in fingerprint:
        path = Path(filename)
        with path.open(encoding="utf-8-sig") as handle:
            for line in handle:
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(item, dict):
                    continue
                text = item.get("content") or item.get("text")
                if not isinstance(text, str) or not text.strip():
                    continue
                text = text[:20000]
                if text in seen:
                    continue
                seen.add(text)
                text_count += len(text)
                if len(rows) >= 50000 or text_count > 16000000:
                    return rows
                rows.append({"chunk_id": str(item.get("chunk_id") or item.get("id") or len(rows)),
                    "doc_id": path.stem, "heading_path": str(item.get("heading_path") or path.stem),
                    "content": text, "folded": text.casefold()})
    return rows


def search(term, topk=3):
    if not isinstance(term, str) or not term.strip():
        return {"results": [], "retrieval_mode": "local_chunks", "available": False}
    query = term.casefold()
    with _load_lock:
        rows = _load(_fingerprint())
    hits = [row for row in rows if query in row["folded"]]
    hits.sort(key=lambda row: (-row["folded"].count(query), len(row["content"]), row["chunk_id"]))
    results = []
    for row in hits[:topk]:
        # Keep full source spelling and a small contiguous context around the match.
        position = row["folded"].find(query)
        start = max(0, position - 180)
        results.append({key: value for key, value in row.items() if key != "folded"})
        results[-1]["content"] = row["content"][start:start + 1000]
        results[-1]["parent_content"] = ""
    return {"results": results, "retrieval_mode": "local_chunks", "available": bool(rows)}
