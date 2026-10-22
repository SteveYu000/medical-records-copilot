# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""S7 神经外科关键查体前后对照（R1/R2/R3）。

只做确定性抽取与对照：
- 数据来自本次病历原文、已确认事实、同住院前一次已确认记录、既往已确认病历；
- 不调用模型、不写回病历、不推断病因；
- 本次状态区分 recorded / not_recorded / unable_to_assess / unrecognized；
- 上次状态区分 recorded / no_baseline / unavailable。
"""

from __future__ import annotations

import re
import time
from typing import Any

from sqlalchemy import select

from app.modules.documents.models import ClinicalDocument, DocumentConfirmation, DocumentRevision
from app.modules.history import service as history_service

MAX_QUESTIONS = 3
MAX_BASELINE_DOCS = 5
MAX_TEXT_CHARS = 20000

_SPECS: tuple[dict[str, Any], ...] = (
    {"key": "consciousness", "label": "意识水平", "family": "consciousness", "priority": "must"},
    {"key": "gcs.total", "label": "GCS 总分", "family": "gcs", "priority": "must"},
    {"key": "gcs.e", "label": "GCS 睁眼(E)", "family": "gcs", "priority": "must"},
    {"key": "gcs.v", "label": "GCS 语言(V)", "family": "gcs", "priority": "must"},
    {"key": "gcs.m", "label": "GCS 运动(M)", "family": "gcs", "priority": "must"},
    {"key": "pupil.left.size", "label": "左侧瞳孔大小", "family": "pupil", "priority": "must"},
    {"key": "pupil.left.reflex", "label": "左侧对光反射", "family": "pupil", "priority": "must"},
    {"key": "pupil.right.size", "label": "右侧瞳孔大小", "family": "pupil", "priority": "must"},
    {"key": "pupil.right.reflex", "label": "右侧对光反射", "family": "pupil", "priority": "must"},
    {"key": "limb.left.upper", "label": "左上肢肌力", "family": "limb", "priority": "must"},
    {"key": "limb.left.lower", "label": "左下肢肌力", "family": "limb", "priority": "must"},
    {"key": "limb.right.upper", "label": "右上肢肌力", "family": "limb", "priority": "must"},
    {"key": "limb.right.lower", "label": "右下肢肌力", "family": "limb", "priority": "must"},
    {"key": "limb.left", "label": "左侧肢体肌力", "family": "limb", "priority": "must"},
    {"key": "limb.right", "label": "右侧肢体肌力", "family": "limb", "priority": "must"},
    {"key": "limb.both", "label": "双侧肢体肌力", "family": "limb", "priority": "must"},
    {"key": "limb.all", "label": "四肢肌力", "family": "limb", "priority": "must"},
)
_SPEC_BY_KEY = {item["key"]: item for item in _SPECS}

_FAMILY_KEYWORDS = {
    "consciousness": r"神志|意识",
    "gcs": r"GCS|格拉斯哥",
    "pupil": r"瞳孔|对光反射",
    "limb": r"肌力",
}

_SIDE_ALIASES = {"左": "left", "左侧": "left", "右": "right", "右侧": "right",
                 "双侧": "both", "两侧": "both", "双": "both", "四肢": "all"}
_GRADE_ALIASES = {
    "0": 0, "1": 1, "2": 2, "3": 3, "4": 4, "5": 5,
    "Ⅰ": 1, "Ⅱ": 2, "Ⅲ": 3, "Ⅳ": 4, "Ⅴ": 5,
    "I": 1, "II": 2, "III": 3, "IV": 4, "V": 5,
}
_CONSCIOUSNESS_RANK = {
    "清醒": 0, "清楚": 0, "清": 0, "嗜睡": 1, "昏睡": 2, "模糊": 2,
    "恍惚": 2, "昏迷": 3, "不清": 3, "障碍": 3,
}
_REFLEX_RANK = {"灵敏": 2, "存在": 2, "正常": 2, "迟钝": 1, "减弱": 1, "消失": 0}


def _source(kind: str, ref: str | None, quote: str, label: str) -> dict[str, str]:
    return {"kind": kind, "ref": ref or "", "quote": (quote or "").strip(), "label": label}


def _value(value: str | None, *, quote: str, source: dict[str, str], recorded_at: float | None,
           numeric: float | None = None, detail: str | None = None,
           qualitative: bool = False, unable: bool = False, absent: bool = False,
           ambiguous: bool = False) -> dict[str, Any]:
    return {"value": value, "numeric": numeric, "detail": detail, "quote": quote,
            "source": source, "recorded_at": recorded_at, "qualitative": qualitative,
            "unable": unable, "absent": absent, "ambiguous": ambiguous}


def _sentences(text: str) -> list[str]:
    return [part for part in re.split(r"[。；;！？!?\n]+", text or "") if part.strip()]


def _clauses(sentence: str) -> list[str]:
    return [part for part in re.split(r"[，,、/]+", sentence) if part.strip()]


def _sides(clause: str) -> list[str]:
    found: list[str] = []
    for match in re.finditer(r"左侧|右侧|双侧|两侧|左|右|双", clause):
        side = _SIDE_ALIASES.get(match.group(0))
        if side and side not in found:
            found.append(side)
    return found


def _family_mentions(text: str, family: str) -> bool:
    return bool(re.search(_FAMILY_KEYWORDS[family], text or ""))


def _family_quote(text: str, family: str) -> str:
    match = re.search(_FAMILY_KEYWORDS[family], text or "")
    return _sentence_at(text, match.start()) if match else ""


def _unable_near(text: str, start: int, end: int, window: int = 24) -> bool:
    fragment = text[max(0, start - window): min(len(text), end + window)]
    return bool(re.search(r"无法评估|无法配合|不能配合|不合作|镇静|插管|气管插管|失语", fragment))


def _extract_consciousness(text: str) -> dict[str, dict[str, Any]]:
    match = re.search(r"(?:神志|意识)\s*(?:状态)?\s*[:：]?\s*(清醒|清楚|清|嗜睡|昏睡|昏迷|模糊|恍惚|不清|障碍)", text)
    if not match:
        return {}
    word = match.group(1)
    rank = _CONSCIOUSNESS_RANK.get(word)
    return {"consciousness": _value(word, quote=_sentence_at(text, match.start()),
                                    source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                    recorded_at=None, numeric=rank, qualitative=rank is None)}


def _sentence_at(text: str, index: int) -> str:
    start = max(text.rfind("。", 0, index), text.rfind("\n", 0, index))
    end = len(text)
    for mark in ("。", "\n", "；", ";", "！", "？", "!", "?"):
        found = text.find(mark, index)
        if found != -1:
            end = min(end, found)
    return text[start + 1:end].strip()


def _extract_gcs(text: str) -> dict[str, dict[str, Any]]:
    values: dict[str, dict[str, Any]] = {}
    total = re.search(r"(?:GCS|格拉斯哥[^。；\n]{0,12}?)\s*(?:评分|总分)?\s*[:：]?\s*(\d{1,2})\s*分?(?!\s*[-~至到]\s*\d)",
                      text, re.I)
    if total and 3 <= int(total.group(1)) <= 15:
        values["gcs.total"] = _value(total.group(1), quote=_sentence_at(text, total.start()),
                                     source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                     recorded_at=None, numeric=float(total.group(1)))
    components = re.search(
        r"[（(]?\s*E\s*([1-4])\s*[,，/、\s]*V\s*([1-5])\s*[,，/、\s]*M\s*([1-6])", text, re.I)
    if components:
        quote = _sentence_at(text, components.start())
        e, v, m = (int(components.group(index)) for index in (1, 2, 3))
        detail = f"E{e}V{v}M{m}"
        if "gcs.total" in values:
            values["gcs.total"]["detail"] = detail
        for key, number, limit in (("gcs.e", e, 4), ("gcs.v", v, 5), ("gcs.m", m, 6)):
            if 1 <= number <= limit:
                values[key] = _value(str(number), quote=quote,
                                     source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                     recorded_at=None, numeric=float(number), detail=detail)
        return values
    # 分项可能分开书写：GCS 12分，E3，V3，M6。
    if re.search(r"GCS|格拉斯哥", text, re.I):
        for key, letter, limit in (("gcs.e", "E", 4), ("gcs.v", "V", 5), ("gcs.m", "M", 6)):
            match = re.search(rf"{letter}\s*([1-{limit}])\b", text)
            if match:
                values[key] = _value(match.group(1), quote=_sentence_at(text, match.start()),
                                     source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                     recorded_at=None, numeric=float(match.group(1)))
    return values


def _pupil_numbers(clause: str) -> list[float]:
    numbers = []
    for match in re.finditer(r"(\d+(?:\.\d+)?)\s*(?:mm|毫米)?", clause):
        number = float(match.group(1))
        if 0.5 <= number <= 10:
            numbers.append(number)
    return numbers


def _pupil_qualitative(clause: str) -> str | None:
    if re.search(r"等大等圆|等大|等圆", clause):
        return "等大等圆"
    if re.search(r"不等大|不等圆|大小不等", clause):
        return "不等大"
    if re.search(r"未见异常|正常", clause):
        return "未见异常"
    return None


def _put(values: dict[str, dict[str, Any]], key: str, item: dict[str, Any]) -> None:
    existing = values.get(key)
    if existing and existing.get("value") != item.get("value"):
        existing["conflict"] = True
        existing["ambiguous"] = True
        return
    values[key] = item


def _extract_pupils(text: str) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    values: dict[str, dict[str, Any]] = {}
    issues: list[dict[str, Any]] = []
    for sentence in _sentences(text):
        if "瞳孔" not in sentence and "对光反射" not in sentence:
            continue
        pupil_sides: list[str] = []
        seen_pupil = False
        for clause in _clauses(sentence):
            if "瞳孔" in clause:
                seen_pupil = True
            continuation = (seen_pupil and "对光反射" not in clause and _pupil_numbers(clause)
                            and (bool(_sides(clause)) or bool(re.search(r"毫米|mm(?!Hg)", clause, re.I))))
            if "瞳孔" in clause or continuation:
                sides = _sides(clause)
                numbers = _pupil_numbers(clause)
                qualitative = _pupil_qualitative(clause)
                quote = clause.strip()
                if numbers:
                    if not sides:
                        if "both" in pupil_sides or set(pupil_sides) == {"left", "right"}:
                            sides = ["both"]
                        elif len(pupil_sides) == 1:
                            sides = pupil_sides[:]
                    if len(numbers) == 1 and not sides:
                        issues.append(_issue("laterality", "pupil.size", quote,
                                             "本次瞳孔大小未注明左右侧，请补充左侧和右侧数值。"))
                        for key in ("pupil.left.size", "pupil.right.size"):
                            _put(values, key, _value(None, quote=quote,
                                                     source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                                     recorded_at=None, ambiguous=True))
                    elif len(numbers) == 1 and sides == ["both"]:
                        for side in ("left", "right"):
                            _put(values, f"pupil.{side}.size",
                                 _value(f"{numbers[0]:g}mm", quote=quote,
                                        source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                        recorded_at=None, numeric=numbers[0]))
                    elif len(numbers) == 1 and sides in (["left"], ["right"]):
                        _put(values, f"pupil.{sides[0]}.size",
                             _value(f"{numbers[0]:g}mm", quote=quote,
                                    source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                    recorded_at=None, numeric=numbers[0]))
                    elif len(numbers) >= 2 and len(sides) >= 2:
                        for side, number in zip(sides, numbers):
                            if side in ("left", "right"):
                                _put(values, f"pupil.{side}.size",
                                     _value(f"{number:g}mm", quote=quote,
                                            source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                            recorded_at=None, numeric=number))
                    else:
                        issues.append(_issue("conflict", "pupil.size", quote,
                                             "瞳孔大小与左右侧的对应关系不明确，请核对后补充。"))
                        for key in ("pupil.left.size", "pupil.right.size"):
                            _put(values, key, _value(None, quote=quote,
                                                     source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                                     recorded_at=None, ambiguous=True))
                elif qualitative:
                    targets = ("pupil.left.size", "pupil.right.size")
                    if qualitative == "不等大":
                        issues.append(_issue("conflict", "pupil.size", quote,
                                             "本次瞳孔大小不等，请分别补充左侧和右侧数值。"))
                    for key in targets:
                        _put(values, key, _value(qualitative, quote=quote,
                                                 source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                                 recorded_at=None, qualitative=True))
                elif re.search(r"未查|未检查", clause):
                    for key in ("pupil.left.size", "pupil.right.size"):
                        _put(values, key, _value(None, quote=quote,
                                                 source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                                 recorded_at=None, absent=True))
                elif re.search(r"无法评估|无法配合|不合作|镇静|插管", clause):
                    for key in ("pupil.left.size", "pupil.right.size"):
                        _put(values, key, _value("无法评估", quote=quote,
                                                 source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                                 recorded_at=None, unable=True))
                pupil_sides = pupil_sides or sides
                for side in sides:
                    if side not in pupil_sides:
                        pupil_sides.append(side)
            if "对光反射" in clause:
                explicit_sides = _sides(clause)
                if explicit_sides:
                    sides = explicit_sides
                elif set(pupil_sides) == {"left", "right"}:
                    sides = ["both"]
                else:
                    sides = pupil_sides
                quote = clause.strip()
                if not sides:
                    issues.append(_issue("laterality", "pupil.reflex", quote,
                                         "本次对光反射未注明左右侧，请补充左侧和右侧结果。"))
                    for side in ("left", "right"):
                        _put(values, f"pupil.{side}.reflex",
                             _value(None, quote=quote,
                                    source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                    recorded_at=None, ambiguous=True))
                    continue
                if "both" in sides:
                    sides = ["left", "right"]
                match = re.search(r"对光反射\s*(?:检查)?\s*[:：]?\s*(灵敏|存在|正常|迟钝|减弱|消失|无法评估|未查|未检查)", clause)
                if match:
                    word = match.group(1)
                    for side in sides:
                        if side not in ("left", "right"):
                            continue
                        key = f"pupil.{side}.reflex"
                        if word in ("未查", "未检查"):
                            _put(values, key, _value(None, quote=quote,
                                                     source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                                     recorded_at=None, absent=True))
                        elif word == "无法评估" or _unable_near(text, match.start(), match.end()):
                            _put(values, key, _value("无法评估", quote=quote,
                                                     source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                                     recorded_at=None, unable=True))
                        else:
                            _put(values, key, _value(word, quote=quote,
                                                     source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                                     recorded_at=None, numeric=_REFLEX_RANK.get(word),
                                                     qualitative=_REFLEX_RANK.get(word) is None))
                else:
                    issues.append(_issue("laterality", "pupil.reflex", quote,
                                         "本次对光反射描述不完整，请补充左侧和右侧结果。"))
                    for side in sides:
                        if side in ("left", "right"):
                            _put(values, f"pupil.{side}.reflex",
                                 _value(None, quote=quote,
                                        source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                        recorded_at=None, ambiguous=True))
    return values, issues


def _extract_limbs(text: str) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    values: dict[str, dict[str, Any]] = {}
    issues: list[dict[str, Any]] = []
    pattern = re.compile(
        r"(?P<side>左侧|右侧|双侧|两侧|四肢|左|右|双)?\s*(?P<part>上|下)?\s*(?<!四)肢(?:体)?肌力\s*(?:约)?\s*"
        r"(?P<grade>[0-5]|[ⅠⅡⅢⅣⅤ]|[IVX]{1,4})\s*级?")
    for match in pattern.finditer(text):
        side_word = match.group("side")
        part = match.group("part")
        grade_word = match.group("grade")
        grade = _GRADE_ALIASES.get(grade_word.upper() if grade_word.isascii() else grade_word)
        if grade is None:
            continue
        side = _SIDE_ALIASES.get(side_word) if side_word else None
        quote = _sentence_at(text, match.start())
        if not side:
            issues.append(_issue("laterality", "limb.side", quote,
                                 "本次肌力未注明左右侧，请补充具体肢体。"))
            for key in ("limb.left.upper", "limb.left.lower", "limb.right.upper", "limb.right.lower"):
                _put(values, key, _value(None, quote=quote,
                                         source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                         recorded_at=None))
            continue
        targets: list[str] = []
        if side == "both":
            if part in ("上", "下"):
                targets = [f"limb.left.{'upper' if part == '上' else 'lower'}",
                           f"limb.right.{'upper' if part == '上' else 'lower'}"]
            else:
                targets = ["limb.both"]
        elif side == "all":
            targets = ["limb.all"]
        elif side in ("left", "right"):
            targets = [f"limb.{side}.{'upper' if part == '上' else 'lower'}"] if part else [f"limb.{side}"]
        for key in targets:
            _put(values, key, _value(f"{grade}级", quote=quote,
                                     source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                     recorded_at=None, numeric=float(grade)))
    # 仅写“四肢肌力”，上面的 pattern 已覆盖；单独处理“四肢肌力”。
    for match in re.finditer(r"四肢肌力\s*(?:约)?\s*([0-5]|[ⅠⅡⅢⅣⅤ])\s*级?", text):
        grade = _GRADE_ALIASES.get(match.group(1))
        if grade is None:
            continue
        _put(values, "limb.all", _value(f"{grade}级", quote=_sentence_at(text, match.start()),
                                        source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                        recorded_at=None, numeric=float(grade)))
    # 同一句里省略“肌力”的续写：右侧肢体肌力Ⅳ级，左侧Ⅴ级。
    for sentence in _sentences(text):
        if "肌力" not in sentence:
            continue
        for clause in _clauses(sentence):
            if "肌力" in clause:
                continue
            match = re.search(
                r"^\s*(左侧|右侧|双侧|两侧|左|右|双)\s*侧?\s*(?:约)?\s*([0-5]|[ⅠⅡⅢⅣⅤ])\s*级?\s*$", clause)
            if not match:
                continue
            side = _SIDE_ALIASES.get(match.group(1))
            grade = _GRADE_ALIASES.get(match.group(2))
            if side not in ("left", "right") or grade is None:
                continue
            _put(values, f"limb.{side}", _value(f"{grade}级", quote=clause.strip(),
                                                source={"kind": "current", "ref": "", "quote": "", "label": ""},
                                                recorded_at=None, numeric=float(grade)))
    return values, issues


def _issue(kind: str, target: str, quote: str, question: str) -> dict[str, Any]:
    return {"kind": kind, "target": target, "quote": (quote or "").strip(), "question": question}


def extract(text: str, *, recorded_at: float | None = None, ref: str = "", label: str = "本次病历",
            source_kind: str = "current") -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """从一段文本抽取查体值；返回 (values, issues)。"""
    text = (text or "")[:MAX_TEXT_CHARS]
    values: dict[str, dict[str, Any]] = {}
    issues: list[dict[str, Any]] = []
    for extractor in (_extract_consciousness,):
        for key, item in extractor(text).items():
            item["source"] = _source(source_kind, ref, item["quote"], label)
            item["recorded_at"] = recorded_at
            values[key] = item
    for key, item in _extract_gcs(text).items():
        item["source"] = _source(source_kind, ref, item["quote"], label)
        item["recorded_at"] = recorded_at
        values[key] = item
    pupil_values, pupil_issues = _extract_pupils(text)
    for key, item in pupil_values.items():
        item["source"] = _source(source_kind, ref, item["quote"], label)
        item["recorded_at"] = recorded_at
        values[key] = item
    limb_values, limb_issues = _extract_limbs(text)
    for key, item in limb_values.items():
        item["source"] = _source(source_kind, ref, item["quote"], label)
        item["recorded_at"] = recorded_at
        values[key] = item
    issues.extend(pupil_issues)
    issues.extend(limb_issues)
    for key, item in values.items():
        if item.get("conflict"):
            label = _SPEC_BY_KEY.get(key, {}).get("label", key)
            issues.append(_issue("conflict", key, item.get("quote", ""),
                                 f"{label}前后描述不一致，请核对后补充。"))
    return values, issues


def _comparable(key: str, current: dict[str, Any], previous: dict[str, Any]) -> bool:
    if current.get("unable") or previous.get("unable") or current.get("absent") or previous.get("absent"):
        return False
    if current.get("numeric") is None or previous.get("numeric") is None:
        return False
    if current.get("qualitative") or previous.get("qualitative"):
        return False
    return True


def _trend(key: str, current: dict[str, Any], previous: dict[str, Any]) -> str:
    if current.get("unable") or previous.get("unable") or current.get("absent") or previous.get("absent"):
        return "不可比"
    if (not current.get("qualitative") and not previous.get("qualitative")
            and current.get("numeric") is not None and previous.get("numeric") is not None
            and float(current["numeric"]) == float(previous["numeric"])):
        return "无变化"
    if current.get("qualitative") or previous.get("qualitative"):
        return "无变化" if current.get("value") == previous.get("value") else "不可比"
    if not _comparable(key, current, previous):
        return "不可比"
    left, right = float(current["numeric"]), float(previous["numeric"])
    if left == right:
        return "无变化"
    if key == "consciousness":
        return "恶化" if left > right else "好转"
    if key.endswith(".size"):
        return "增大" if left > right else "缩小"
    if key.endswith(".reflex"):
        return "恢复" if left > right else "减弱"
    return "上升" if left > right else "下降"


def _state(values: dict[str, dict[str, Any]], text: str, family: str, key: str) -> str:
    value = values.get(key)
    if value:
        if value.get("unable"):
            return "unable_to_assess"
        if value.get("ambiguous"):
            return "unrecognized"
        if value.get("absent") or value.get("value") is None:
            return "not_recorded"
        return "recorded"
    if any(spec["family"] == family and spec["key"] in values for spec in _SPECS):
        return "not_recorded"
    if _family_mentions(text, family):
        return "unrecognized"
    return "not_recorded"


def _public_value(value: dict[str, Any] | None) -> dict[str, Any] | None:
    if not value:
        return None
    return {
        "status": "recorded",
        "value": value.get("value"),
        "detail": value.get("detail"),
        "recorded_at": value.get("recorded_at"),
        "source": value.get("source"),
        "unable": bool(value.get("unable")),
    }


def _question(issue: dict[str, Any], priority: str = "must") -> dict[str, Any]:
    target = issue.get("target") or "exam"
    code = "exam.laterality.missing" if issue.get("kind") == "laterality" else "exam.conflict"
    return {
        "id": f"{code}:{target}",
        "code": code,
        "priority": priority,
        "target": target,
        "question": issue.get("question") or "请核对本次查体记录。",
        "options": ["补充", "暂不处理"],
        "source_refs": [{"kind": "current", "ref": "", "quote": issue.get("quote", "")}],
        "status": "open",
    }


def _condition_question(text: str, previous: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    if not re.search(r"镇静|插管|气管插管|不合作|失语", text):
        return None
    if "gcs.total" not in previous:
        return None
    return {
        "id": "exam.condition.changed:gcs.total",
        "code": "exam.condition.changed",
        "priority": "p1",
        "target": "gcs.total",
        "question": "本次存在镇静/插管等评估条件变化，GCS 与上次不可直接比较，请确认记录条件。",
        "options": ["补充", "暂不处理"],
        "source_refs": [{"kind": "current", "ref": "", "quote": "镇静/插管"}],
        "status": "open",
    }


def build(current_text: str, current_facts: list[Any], baseline_docs: list[dict[str, Any]],
          baseline_status: str, current_document: Any) -> dict[str, Any]:
    """构建对照结果；不访问数据库，便于单测。"""
    if isinstance(current_document, dict):
        document_id = current_document.get("id", "")
        recorded_at = (current_document.get("updated_at") or current_document.get("created_at")
                       or time.time())
    else:
        document_id = getattr(current_document, "id", "") or ""
        recorded_at = (getattr(current_document, "updated_at", None)
                       or getattr(current_document, "created_at", None) or time.time())
    current_values, issues = extract(current_text, recorded_at=recorded_at, ref=document_id)
    # 事实兜底：补齐原文未解析出的项目，不覆盖原文值。
    for fact in current_facts or []:
        statement = getattr(fact, "statement", None) or (fact or {}).get("statement", "")
        section = getattr(fact, "section", None) or (fact or {}).get("section")
        if not statement or section not in (None, "objective"):
            continue
        fact_values, fact_issues = extract(statement, recorded_at=recorded_at,
                                           ref=getattr(fact, "id", "") or (fact or {}).get("id", ""),
                                           label="事实核对", source_kind="fact")
        for key, item in fact_values.items():
            current_values.setdefault(key, item)
        issues.extend(fact_issues)
    previous_values: dict[str, dict[str, Any]] = {}
    for doc in baseline_docs or []:
        values, _ = extract(doc.get("text", ""), recorded_at=doc.get("confirmed_at"),
                            ref=doc.get("document_id", ""),
                            label=doc.get("document_label") or doc.get("label") or "既往病历",
                            source_kind="baseline")
        for key, value in values.items():
            if value.get("value") is not None and not value.get("absent"):
                previous_values.setdefault(key, value)
    condition = _condition_question(current_text, previous_values)

    items: list[dict[str, Any]] = []
    unrecognized = 0
    for spec in _SPECS:
        key, family = spec["key"], spec["family"]
        cur = current_values.get(key)
        prev = previous_values.get(key)
        state = _state(current_values, current_text, family, key)
        if state == "unrecognized":
            unrecognized += 1
        if not cur and not prev:
            if state == "not_recorded":
                # 仅保留“原文有分项但缺总分”的 GCS 总分；其余无基线项不铺满表格。
                has_components = any(k in current_values for k in ("gcs.e", "gcs.v", "gcs.m"))
                if key != "gcs.total" or not has_components:
                    continue
        previous_state = "recorded" if prev else ("unavailable" if baseline_status == "unavailable" else "no_baseline")
        current_item = _public_value(cur) if cur else None
        if current_item:
            current_item["status"] = state
        fallback_quote = _family_quote(current_text, family) if not cur else ""
        trend = _trend(key, cur, prev) if cur and prev else "不可比"
        if key == "gcs.total" and condition:
            trend = "不可比"
        items.append({
            "key": key,
            "label": spec["label"],
            "priority": spec["priority"],
            "current": current_item or {
                "status": state, "value": None, "detail": None, "recorded_at": recorded_at,
                "source": _source("current", document_id, fallback_quote, "本次病历") if fallback_quote else None,
                "unable": False,
            },
            "previous": _public_value(prev) or {"status": previous_state, "value": None, "detail": None,
                                                "recorded_at": None, "source": None, "unable": False},
            "trend": trend,
        })

    questions: list[dict[str, Any]] = []
    for issue in issues:
        question = _question(issue)
        if all(item["target"] != question["target"] for item in questions):
            questions.append(question)
    if condition and all(item["target"] != condition["target"] for item in questions):
        questions.append(condition)
    questions.sort(key=lambda item: (0 if item["priority"] == "must" else 1, item["target"]))
    questions = questions[:MAX_QUESTIONS]
    status = "degraded" if (unrecognized or baseline_status == "unavailable") else "ready"
    return {"status": status, "items": items, "questions": questions}


def same_encounter_baseline(db, document, *, limit: int = 3) -> list[dict[str, Any]]:
    """同一住院内、早于当前文档的已确认病历（按确认时间倒序）。"""
    current_updated = getattr(document, "updated_at", None) or time.time()
    documents = db.scalars(
        select(ClinicalDocument).where(
            ClinicalDocument.encounter_id == document.encounter_id,
            ClinicalDocument.id != document.id,
            ClinicalDocument.updated_at <= current_updated,
        ).order_by(ClinicalDocument.updated_at.desc()).limit(limit * 4)
    ).all()
    result: list[dict[str, Any]] = []
    for item in documents:
        confirmation = db.scalar(
            select(DocumentConfirmation).where(DocumentConfirmation.document_id == item.id)
            .order_by(DocumentConfirmation.revision.desc()).limit(1)
        )
        if not confirmation:
            continue
        revision = db.get(DocumentRevision, confirmation.revision_id)
        if not revision:
            continue
        text, _ = history_service._document_text(revision, item.document_type, 4000)
        if not text:
            continue
        result.append({
            "encounter_id": item.encounter_id,
            "document_id": item.id,
            "document_type": item.document_type,
            "document_label": history_service.DOCUMENT_LABELS.get(item.document_type, item.document_type),
            "confirmed_at": confirmation.created_at,
            "text": text,
        })
        if len(result) >= limit:
            break
    return result
