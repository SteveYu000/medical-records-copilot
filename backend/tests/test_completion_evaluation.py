# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from evaluation.evaluate_completion import options


def test_evaluation_counts_whole_edits_and_discards_late_candidates():
    row = {"mode": "candidates", "prefix": "右上肢肌", "cursor": 4, "visible_ms": 1500,
           "result": {"status": "ready", "candidates": [
               {"text": "肌力3级", "replace_tail": "肌"}]}}
    # A matching first character is insufficient: the entire accepted insertion must match.
    assert not options(row, "右上肢肌力4级。")
    correct = options(row, "右上肢肌力3级。")
    assert correct[0]["added"] == 3 and correct[0]["actions"] == 2
    assert not options({**row, "visible_ms": 3000}, "右上肢肌力3级。")
    assert options({**row, "mode": "continuation", "visible_ms": 5000,
                    "result": {"status": "ready", "text": "力3级"}}, "右上肢肌力3级。")
