# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Character-bigram phrase index: exact matching, ranking and dedupe."""

import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "app" / "modules" / "pdf检索" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from lexical import build, search  # noqa: E402

CHUNKS = [
    {"chunk_id": "c1", "content": "神志清楚，对答切题。"},
    {"chunk_id": "c2", "content": "意识障碍分为嗜睡、昏睡、昏迷。"},
    {"chunk_id": "c3", "content": "查体：神志清楚。神志清楚，四肢活动可。"},
    {"chunk_id": "c4", "content": "GCS 12 分，瞳孔等大。"},
]
INDEX = build(CHUNKS)


def test_exact_phrase_ranks_by_frequency():
    assert search(INDEX, "神志清楚", topk=3) == ["c3", "c1"]


def test_non_matching_phrase_returns_empty():
    assert search(INDEX, "神智清楚") == []


def test_single_character_query_is_not_scanned():
    assert search(INDEX, "神") == []


def test_postings_are_deduped_per_chunk():
    assert INDEX["postings"]["神志"].count(2) == 1


def test_fullwidth_and_case_are_normalized():
    assert search(INDEX, "ｇｃｓ") == ["c4"]
    assert search(INDEX, "gcs") == ["c4"]


def test_empty_index_or_query():
    assert search(None, "神志") == []
    assert search(INDEX, "") == []
