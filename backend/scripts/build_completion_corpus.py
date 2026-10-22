# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Build the local completion phrase corpus from RAG chunk tokens.

The RAG index already contains child-chunk tokens aligned with the guideline
corpus. This script turns frequent token n-grams into a compact JSON file that
the completion Trie loads at runtime. It never reads patient records.

Usage (from backend):
    python -m scripts.build_completion_corpus
"""

from __future__ import annotations

import argparse
import json
import pickle
import re
import time
from collections import Counter
from pathlib import Path

TOKEN = re.compile(r"^[\u4e00-\u9fffA-Za-z][\u4e00-\u9fffA-Za-z0-9]*$")
DIGIT = re.compile(r"[0-9]")
STOP = {
    "的", "了", "是", "在", "和", "与", "或", "及", "为", "有", "无", "不", "本", "该", "此",
    "其", "等", "可", "应", "需", "后", "前", "中", "上", "下", "者", "并", "而", "也", "都",
    "以", "对", "从", "到", "由", "按", "见", "如", "若", "但", "则", "所", "之", "一", "二",
    "三", "四", "五", "六", "七", "八", "九", "十", "年", "月", "日", "时", "分", "秒",
}
BOILERPLATE = ("指南", "分册", "丛书", "出版", "编辑", "主编", "中华医学会", "ISBN",
               "定价", "版权", "印刷", "开本", "字数", "版次", "图书", "CIP")


def load_tokens(path: Path) -> tuple[list[str], list[list[str]]]:
    payload = pickle.loads(path.read_bytes())
    return payload["ids"], payload["tokens"]


def load_headings(path: Path) -> dict[str, str]:
    parents = pickle.loads(path.read_bytes())
    return {chunk_id: str(item.get("heading_path") or "") for chunk_id, item in parents.items()}


def build(ids: list[str], tokens: list[list[str]], headings: dict[str, str],
          min_count: int, limit: int, max_tokens: int) -> tuple[list[dict], list[dict]]:
    counts: Counter[tuple[str, ...]] = Counter()
    vocabulary: Counter[str] = Counter()
    for chunk_id, row in zip(ids, tokens, strict=False):
        heading = headings.get(chunk_id.split("#", 1)[0], "")
        clean = [value.strip() for value in row if value and TOKEN.search(value) and not DIGIT.search(value)]
        for value in clean:
            if value not in STOP:
                vocabulary[value] += 1
        for start in range(len(clean)):
            for size in range(1, max_tokens + 1):
                phrase = tuple(clean[start:start + size])
                if len(phrase) != size:
                    break
                if phrase[0] in STOP or phrase[-1] in STOP:
                    continue
                text = "".join(phrase)
                if not 2 <= len(text) <= 24:
                    continue
                if size == 1 and len(phrase[0]) < 2:
                    continue
                if any(value in text for value in BOILERPLATE):
                    continue
                if len(text) >= 6 and (text in heading or heading in text):
                    continue
                counts[phrase] += 1
    rows = [{"tokens": list(phrase), "count": count}
            for phrase, count in counts.items() if count >= min_count]
    rows.sort(key=lambda item: (item["count"], len("".join(item["tokens"]))), reverse=True)
    vocabulary_rows = [{"text": text, "count": count} for text, count in vocabulary.most_common(50000)]
    return rows[:limit], vocabulary_rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", type=Path,
                        default=Path("app/modules/pdf检索/index/bm25_corpus.pkl"))
    parser.add_argument("--parents", type=Path,
                        default=Path("app/modules/pdf检索/index/parents.pkl"))
    parser.add_argument("--output", type=Path, default=Path("data/completion_corpus.json"))
    parser.add_argument("--min-count", type=int, default=2)
    parser.add_argument("--limit", type=int, default=30000)
    parser.add_argument("--max-tokens", type=int, default=4)
    args = parser.parse_args()

    started = time.monotonic()
    ids, tokens = load_tokens(args.corpus)
    headings = load_headings(args.parents)
    phrases, vocabulary = build(ids, tokens, headings, args.min_count, args.limit, args.max_tokens)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({
        "version": 1,
        "source": str(args.corpus),
        "min_count": args.min_count,
        "phrases": phrases,
        "vocab": vocabulary,
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    total = sum(item["count"] for item in phrases)
    print(f"chunks={len(tokens)} phrases={len(phrases)} occurrences={total} "
          f"bytes={args.output.stat().st_size} elapsed={time.monotonic() - started:.1f}s")


if __name__ == "__main__":
    main()
