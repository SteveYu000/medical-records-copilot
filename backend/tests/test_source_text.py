# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import pytest
from app.core.text import clean_punctuation, redundant_colon_commas
from app.modules.clinical_facts.extraction import source_units


@pytest.mark.parametrize("opening,closing", [('“', '”'), ('‘', '’'), ('「', '」'), ('『', '』'), ('"', '"'), ("'", "'"), ('`', '`')])
def test_quoted_sentence_stays_with_its_admission_clause(opening, closing):
    admission = f"入院情况：因{opening}左上肢麻木11天余。{closing}入院。"
    text = "  " + admission + "查体：右侧肢体肌力3级。"
    units = source_units([{"text": text}])
    assert [unit["statement"] for unit in units] == [admission, "查体：右侧肢体肌力3级。"]
    assert all(text[unit["start"]:unit["end"]] == unit["statement"] for unit in units)


def test_nested_quotes_keep_internal_punctuation_and_source_offsets():
    text = "患者诉“他说‘头痛。’但目前无呕吐。”。\n查体：神志清楚。"
    units = source_units([{"text": text}])
    assert [unit["statement"] for unit in units] == ["患者诉“他说‘头痛。’但目前无呕吐。”。", "查体：神志清楚。"]
    assert all(text[unit["start"]:unit["end"]] == unit["statement"] for unit in units)


def test_unmatched_quote_does_not_swallow_following_sentences():
    text = "患者诉“头痛1天。查体：神志清楚。\n拟复查CT。"
    assert len(source_units([{"text": text}])) == 3


def test_english_apostrophe_does_not_join_unrelated_sentences():
    text = "患者自述Parkinson's病史。右侧肢体肌力3级。"
    assert len(source_units([{"text": text}])) == 2


@pytest.mark.parametrize("text,expected", [
    ("入院情况：，因头痛入院。", "入院情况：因头痛入院。"),
    ("入院情况: , 因头痛入院。", "入院情况:因头痛入院。"),
    ("入院情况： ， ,，　因头痛入院。", "入院情况：因头痛入院。"),
    ('因“左上肢麻木11天余。\n”入院。', '因“左上肢麻木11天余。”入院。'),
    ('因`左上肢麻木11天余。\r\n`入院。', '因`左上肢麻木11天余。`入院。'),
    ('记录符号“：，”。入院情况：，头痛。', '记录符号“：，”。入院情况：头痛。'),
    ("血压120/80mmHg，10:30复查。", "血压120/80mmHg，10:30复查。"),
])
def test_punctuation_repairs_only_the_known_layout_and_separator_defects(text, expected):
    assert clean_punctuation(text) == expected


def test_punctuation_detection_ignores_literal_quoted_symbols():
    text = '符号“：，”。入院情况：，头痛。计划: ,复查。'
    matches = redundant_colon_commas(text)
    assert len(matches) == 2
    assert [text[match.start():match.end()] for match in matches] == ['：，', ': ,']
