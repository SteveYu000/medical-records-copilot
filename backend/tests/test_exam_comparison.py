# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""S7 神外关键查体前后对照：抽取、状态、趋势与核对问题。"""

from app.modules.reasonableness import exam_comparison as ec
from app.modules.reasonableness import service


def _current(text: str, *, doc_id: str = "doc-current") -> dict:
    return {"id": doc_id, "updated_at": 2000.0}


def _baseline(text: str, *, doc_id: str = "doc-prev", ts: float = 1000.0) -> list[dict]:
    return [{"text": text, "confirmed_at": ts, "document_id": doc_id, "document_label": "日常病程记录"}]


def _build(current: str, previous: str | None = None, *, status: str = "ok", facts=None) -> dict:
    docs = _baseline(previous) if previous else []
    return ec.build(current, facts or [], docs, status, _current(current))


def _item(result: dict, key: str) -> dict:
    return next(item for item in result["items"] if item["key"] == key)


def test_extracts_gcs_pupils_and_limbs():
    text = ("查体：神志清，GCS 12分（E3V3M6），左侧瞳孔3.5mm，对光反射迟钝，"
            "右上肢肌力Ⅲ级，右下肢肌力Ⅳ级。")
    values, _ = ec.extract(text, recorded_at=1.0, ref="doc")
    assert values["consciousness"]["value"] == "清"
    assert values["gcs.total"]["value"] == "12"
    assert values["gcs.e"]["value"] == "3"
    assert values["gcs.v"]["value"] == "3"
    assert values["gcs.m"]["value"] == "6"
    assert values["pupil.left.size"]["numeric"] == 3.5
    assert values["pupil.left.reflex"]["value"] == "迟钝"
    assert values["limb.right.upper"]["numeric"] == 3
    assert values["limb.right.lower"]["numeric"] == 4


def test_comparison_trends_are_directional():
    previous = ("查体：神志清，GCS 14分（E3V4M6），左侧瞳孔3.0mm，右侧瞳孔3.0mm，"
                "对光反射灵敏，右上肢肌力Ⅳ级，右下肢肌力Ⅳ级。")
    current = ("查体：神志清，GCS 12分（E3V3M6），左侧瞳孔3.5mm，对光反射迟钝，"
               "右上肢肌力Ⅲ级。")
    result = _build(current, previous)
    assert _item(result, "gcs.total")["trend"] == "下降"
    assert _item(result, "pupil.left.size")["trend"] == "增大"
    assert _item(result, "pupil.left.reflex")["trend"] == "减弱"
    assert _item(result, "limb.right.upper")["trend"] == "下降"
    assert _item(result, "limb.right.lower")["current"]["status"] == "not_recorded"
    assert _item(result, "limb.right.lower")["current"]["value"] is None
    assert all(item["trend"] != "加重" for item in result["items"])


def test_missing_current_does_not_inherit_history():
    result = _build("查体：神志清，GCS 15分（E4V5M6）。",
                    "查体：双侧瞳孔等大等圆，对光反射灵敏。")
    left = _item(result, "pupil.left.size")
    assert left["current"]["status"] == "not_recorded"
    assert left["current"]["value"] is None
    assert left["previous"]["value"] == "等大等圆"
    assert "等大等圆" not in str(left["current"])


def test_unable_to_assess_is_kept_separate():
    result = _build("查体：镇静状态，双侧瞳孔无法评估。",
                    "查体：双侧瞳孔3.0mm，对光反射灵敏。")
    left = _item(result, "pupil.left.size")
    assert left["current"]["status"] == "unable_to_assess"
    assert left["current"]["value"] == "无法评估"
    assert left["trend"] == "不可比"


def test_keyword_without_fields_is_unrecognized():
    result = _build("查体：瞳孔查体见上。")
    left = _item(result, "pupil.left.size")
    assert left["current"]["status"] == "unrecognized"
    assert left["current"]["value"] is None


def test_qualitative_and_numeric_are_not_comparable():
    result = _build("查体：左侧瞳孔3.5mm。", "查体：双侧瞳孔等大等圆。")
    left = _item(result, "pupil.left.size")
    assert left["previous"]["value"] == "等大等圆"
    assert left["trend"] == "不可比"


def test_group_limb_value_is_not_split_into_four_rows():
    result = _build("查体：四肢肌力Ⅴ级。")
    assert _item(result, "limb.all")["current"]["value"] == "5级"
    keys = {item["key"] for item in result["items"]}
    assert "limb.left.upper" not in keys
    assert "limb.right.upper" not in keys


def test_questions_are_limited_and_prioritized():
    previous = "查体：GCS 15分（E4V5M6），左侧瞳孔3.0mm，右侧瞳孔3.0mm。"
    current = ("查体：GCS 3分，瞳孔3.5mm，瞳孔4.5mm，镇静插管，"
               "右侧瞳孔不等大，对光反射见上。")
    result = _build(current, previous)
    questions = result["questions"]
    assert 0 < len(questions) <= 3
    assert len({item["target"] for item in questions}) == len(questions)
    priorities = [item["priority"] for item in questions]
    assert priorities == sorted(priorities, key=lambda value: 0 if value == "must" else 1)


def test_history_unavailable_is_not_no_baseline():
    result = _build("查体：神志清，GCS 15分（E4V5M6）。", status="unavailable")
    total = _item(result, "gcs.total")
    assert total["previous"]["status"] == "unavailable"


def test_no_exam_and_no_baseline_produces_no_rows():
    result = _build("查体：双肺呼吸音清。")
    assert result["items"] == []


def test_gcs_components_without_total_mark_total_not_recorded():
    result = _build("查体：GCS（E3V3M6）。")
    total = _item(result, "gcs.total")
    assert total["current"]["status"] == "not_recorded"
    assert total["current"]["value"] is None


def test_limb_grade_is_not_parsed_as_pupil_size():
    result = _build("查体：双侧瞳孔等大等圆，对光反射灵敏，四肢肌力5级。")
    left = _item(result, "pupil.left.size")
    assert left["current"]["status"] == "recorded"
    assert left["current"]["value"] == "等大等圆"
    assert result["questions"] == []


def test_carry_question_state_on_same_version():
    comparison = {"questions": [{"target": "pupil.size", "status": "open"}]}
    previous = {"questions": [{"target": "pupil.size", "status": "deferred", "note": "已确认"}]}
    carried = service._carry_question_state(comparison, previous)
    assert carried["questions"][0]["status"] == "deferred"
    assert carried["questions"][0]["note"] == "已确认"
