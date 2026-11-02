# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Deterministic notation and explicit speech repairs, separate from model edits.

Do not infer doses, missing dates, laterality, or the intended value of a
conflicting statement. Every replacement is returned for source-linked review.
"""

import calendar
import re
from decimal import Decimal, localcontext

from app.core.text import balanced_quote_spans

DIGITS = dict(zip("零一二三四五六七八九", "0123456789", strict=True))
NUMBER = r"[0-9零〇一二两三四五六七八九十百千万亿]+(?:[.点][0-9零〇一二两三四五六七八九]+)?"
NUMBER_CHARS = "0-9零〇一二两三四五六七八九十百千万亿点."
# Durations keep their calendar unit; physical units are abbreviations, with no
# scaling (0.5 g is not silently converted to 500 mg).
UNITS = {"毫克": "mg", "微克": "μg", "纳克": "ng", "千克": "kg", "公斤": "kg", "克": "g",
    "毫升": "mL", "微升": "μL", "升": "L", "毫米汞柱": "mmHg", "毫米": "mm", "厘米": "cm",
    "米": "m", "毫摩尔": "mmol", "微摩尔": "μmol", "国际单位": "IU", "单位": "U",
    "摄氏度": "°C", "毫秒": "ms", "小时": "h", "分钟": "min", "秒": "s",
    "mg": "mg", "μg": "μg", "ug": "μg", "mcg": "μg", "ng": "ng", "kg": "kg", "g": "g",
    "ml": "mL", "mL": "mL", "μL": "μL", "L": "L", "mmHg": "mmHg", "mm": "mm", "cm": "cm",
    "mmol": "mmol", "μmol": "μmol", "IU": "IU", "U": "U", "℃": "°C", "°C": "°C",
    "h": "h", "min": "min", "s": "s", "ms": "ms", "片": "片", "粒": "粒", "支": "支",
    "袋": "袋", "滴": "滴", "次": "次", "天": "天", "周": "周", "月": "月", "年": "年", "岁": "岁"}
UNIT = "(?:" + "|".join(re.escape(key) for key in sorted(UNITS, key=len, reverse=True)) + ")"
UNIT_EXPR = UNIT + rf"(?:\s*(?:每|[/／])\s*{UNIT}){{0,2}}"
QUANTITY = re.compile(rf"(?<![{NUMBER_CHARS}A-Za-z])(?<!分之)(?P<number>{NUMBER}|半)\s*"
    rf"(?P<unit>{UNIT_EXPR})(?P<half>半)?(?![A-Za-z])")
PAIRED_QUANTITY = re.compile(rf"(?<![{NUMBER_CHARS}A-Za-z])(?P<first>{NUMBER})\s*"
    rf"(?P<separator>至|到|[~～\-/／]|斜杠|杠)\s*(?P<second>{NUMBER})\s*(?P<unit>{UNIT_EXPR})(?![A-Za-z])")
DATE = re.compile(rf"(?<![{NUMBER_CHARS}])(?:(?P<year>{NUMBER})年)?(?P<month>{NUMBER})月"
    rf"(?P<day>{NUMBER})(?:日|号)")
PERIODS = "凌晨|早晨|早上|上午|中午|下午|傍晚|晚上|夜间|夜里"
CLOCK = re.compile(rf"(?<![{NUMBER_CHARS}A-Za-z])(?:(?P<period>{PERIODS})\s*)?(?P<hour>{NUMBER})[点时]"
    rf"(?:(?P<minute>{NUMBER})分(?:(?P<second>{NUMBER})秒)?|(?P<fraction>半|一刻|三刻))?"
    rf"(?P<whole>整)?(?![{NUMBER_CHARS}分秒钟])")
COLON_CLOCK = re.compile(rf"(?:(?P<period>{PERIODS})\s*)?(?<![\d:：])(?P<hour>\d{{1,2}})[：:]"
    r"(?P<minute>\d{2})(?:[：:](?P<second>\d{2}))?(?![\d:：])")
ANATOMY = r"(?:左|右)(?:侧)?(?:上下肢|上肢|下肢|上|下)|(?:左|右|双)侧|双侧|上肢|下肢"
CORRECTION_CUE = r"[，,、\s]*(?:不对|说错了|口误|更正为)[，,、\s]*(?:应为|应该是|是)?\s*"
SITE_CORRECTION = re.compile(rf"(?P<before>{ANATOMY}){CORRECTION_CUE}(?P<after>{ANATOMY})")
DOSE_CORRECTION = re.compile(r"(?<![\d.])(?P<before>\d+(?:\.\d+)?)(?P<unit>mg|μg|ng|kg|g|mL|μL|L|IU|U|片|粒|支)"
    + CORRECTION_CUE + r"(?P<after>\d+(?:\.\d+)?)(?P=unit)(?![A-Za-z/])")
REPEATED_SITE = re.compile(rf"(?P<term>{ANATOMY})(?P<separator>[、，,\s]*)(?P=term)")
REPEATED_WORD = re.compile(r"(?P<term>患者诉|患者|病人|肌力|神志|意识|瞳孔|头痛|头晕|恶心|呕吐)"
    r"[，,、\s]*(?P=term)")
REPEATED_CLAUSE = re.compile(r"(?P<boundary>^|[：:，,])(?P<term>[\u4e00-\u9fff]{2,24})[，,]\s*(?P=term)")
# Patient speech/voice observations are clinical findings, not dictation noise.
SPEECH_OBSERVATION = re.compile(r"发音|发声|言语|语言|仅能|说出|回答|回应|呻吟|[“”‘’\"'`「」『』]")


def _small_chinese(value):
    if value == 0:
        return "零"
    result, zero = "", False
    for scale, label in [(1000, "千"), (100, "百"), (10, "十"), (1, "")]:
        digit, value = divmod(value, scale)
        if digit:
            if zero:
                result += "零"
            result += list(DIGITS)[digit] + label
            zero = False
        elif result and value:
            zero = True
    return result[1:] if result.startswith("一十") else result


def _chinese_integer(value):
    if value < 10000:
        return _small_chinese(value)
    high, low = divmod(value, 10000)
    return _small_chinese(high) + "万" + ("零" if 0 < low < 1000 else "") + (_small_chinese(low) if low else "")


def number(text, *, digit_sequence=False):
    """Accept explicit numbers; reject ambiguous shorthand such as 一百二/两三."""
    text = text.replace("〇", "零").replace("两", "二")
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return text
    if "点" in text:
        integer, fraction = text.split("点", 1)
        value = number(integer)
        if value is None or not fraction or not re.fullmatch(r"[零一二三四五六七八九\d]+", fraction):
            return None
        return value + "." + "".join(DIGITS.get(char, char) for char in fraction)
    if re.fullmatch(r"[零一二三四五六七八九]+", text):
        if len(text) == 1 or digit_sequence:
            return "".join(DIGITS[char] for char in text)
        return None
    if re.fullmatch(r"\d+万", text):
        return str(int(text[:-1]) * 10000)
    if not re.fullmatch(r"[零一二三四五六七八九十百千万]+", text):
        return None
    total, section, digit = 0, 0, 0
    for char in text:
        if char in DIGITS:
            digit = int(DIGITS[char])
        elif char == "万":
            total += (section + digit) * 10000
            section, digit = 0, 0
        else:
            section += (digit or 1) * {"十": 10, "百": 100, "千": 1000}[char]
            digit = 0
    value = total + section + digit
    if value >= 100000000 or _chinese_integer(value) != text:
        return None
    return str(value)


def _unit(text):
    return "/".join(UNITS[item.strip()] for item in re.split(r"每|[/／]", text))


def _quantity(match):
    value = number(match['number']) if match['number'] != "半" else "0.5"
    if value is None:
        return match[0]
    # These are parts of words/clinical terms, not quantities with units.
    lexical_suffix = {"克": r"隆|罗恩|氏", "米": r"氏", "月": r"经|牙", "年": r"级|度"}.get(match['unit'])
    if lexical_suffix and re.match(lexical_suffix, match.string[match.end():]):
        return match[0]
    if match['half']:
        if match['number'] == "半":
            return match[0]
        with localcontext() as context:
            context.prec = max(28, len(value) + 2)
            value = str(Decimal(value) + Decimal("0.5"))
    return value + _unit(match['unit'])


def _paired_quantity(match):
    first, second = number(match['first']), number(match['second'])
    if first is None or second is None:
        return match[0]
    separator = "/" if match['separator'] in {"/", "／", "斜杠", "杠"} else match['separator']
    return first + separator + second + _unit(match['unit'])


def _date(match):
    year = number(match['year'], digit_sequence=True) if match['year'] else None
    month, day = number(match['month']), number(match['day'])
    if (month is None or day is None or not month.isdigit() or not day.isdigit()
            or match['year'] and (year is None or not year.isdigit() or len(year) != 4 or int(year) == 0)):
        return match[0]
    month, day = int(month), int(day)
    if not 1 <= month <= 12 or not 1 <= day <= calendar.monthrange(int(year) if year else 2000, month)[1]:
        return match[0]
    return (year + "年" if year else "") + f"{month}月{day}日"


def _clock(match):
    hour = number(match['hour'])
    minute = number(match['minute']) if match['minute'] else "0"
    second = number(match['second']) if match['second'] else None
    if (hour is None or minute is None or not hour.isdigit() or not minute.isdigit()
            or match['second'] and (second is None or not second.isdigit())):
        return match[0]
    hour, minute = int(hour), int(minute)
    if 'fraction' in match.re.groupindex and match['fraction']:
        minute = {"半": 30, "一刻": 15, "三刻": 45}[match['fraction']]
    period = match['period']
    if not period and match.re is CLOCK:
        prefix, suffix = match.string[:match.start()].rstrip(), match.string[match.end():]
        time_context = (re.search(r"(?:时间|钟点|于|在|自|从|至|到|约|日|号)$", prefix)
                        or re.match(r"复查|复诊|开始|结束|入院|就诊|手术|发病|出现|发现|给予|予|行|检查|左右|许", suffix))
        if not time_context and not (match['minute'] or match['fraction'] or match['whole']):
            if prefix or suffix.strip("。；，, "):
                return match[0]
    if not 0 <= hour <= 23 or not 0 <= minute <= 59 or second is not None and not 0 <= int(second) <= 59:
        return match[0]
    if period:
        if hour > 12:
            return match[0]
        if period in {"下午", "傍晚", "晚上", "夜间", "夜里"}:
            if not 1 <= hour <= 12:
                return match[0]
            # 晚上十二点 can mean either day; keep the original rather than change its date.
            if hour == 12 and period in {"晚上", "夜间", "夜里"}:
                return match[0]
            hour += 12 if hour < 12 else 0
        elif period == "中午":
            if hour not in {11, 12, 1, 2}:
                return match[0]
            hour += 12 if hour < 3 else 0
        elif hour == 12 and period in {"凌晨", "上午", "早上", "早晨"}:
            if period != "凌晨":
                return match[0]
            hour = 0
    return f"{hour}:{minute:02}" + (f":{int(second):02}" if second is not None else "")


def normalize(text, *, excluded=()):
    """Return normalized text plus auditable, local replacements. No source mutation."""
    edits = []

    def replace(pattern, replacement, kind, reason, *, repeat=False, protect_temporal=False):
        nonlocal text
        while True:
            quotes = balanced_quote_spans(text)
            for value in excluded:
                if value:
                    quotes.extend((match.start(), match.end()) for match in re.finditer(re.escape(value), text))
            if protect_temporal:
                # Invalid/ambiguous dates or clock phrases must not be partially
                # rewritten as stand-alone quantities in a later pass.
                quotes.extend((match.start(), match.end()) for regex in [DATE, CLOCK] for match in regex.finditer(text))

            def apply(match, quotes=quotes):
                if any(start < match.end() and match.start() < end for start, end in quotes):
                    return match[0]
                value = replacement(match) if callable(replacement) else match.expand(replacement)
                if value != match[0]:
                    edits.append({"original": match[0], "replacement": value, "kind": kind,
                                  "reason": reason, "evidence": []})
                return value

            cleaned = re.sub(pattern, apply, text)
            if cleaned == text:
                break
            text = cleaned
            if not repeat:
                break

    if not SPEECH_OBSERVATION.search(text):
        replace(r"呃+(?![呃逆])|嗯+", "", "disfluency", "去除口述停顿语气词。")
        replace(r"(?P<side>左|右)(?P=side)+(?=(?:侧)?(?:上肢|下肢|上下肢))|"
                r"(?P<limb>上|下)(?P=limb)+(?=肢)",
                lambda m: m['side'] or m['limb'], "disfluency", "合并肢体名称中的重复音节。")
        replace(REPEATED_SITE, r"\g<term>", "disfluency", "合并连续重复的同一部位。", repeat=True)
        replace(REPEATED_WORD, r"\g<term>", "disfluency", "合并连续重复的口述词语。", repeat=True)

        def repeated_clause(match):
            # Never deduplicate quantitative events, relative times, negations or plans.
            if re.search(rf"[{NUMBER_CHARS}]|无|不|未|否认|拟|既往|今|昨|明|曾|每日|反复", match['term']):
                return match[0]
            return match['boundary'] + match['term']

        replace(REPEATED_CLAUSE, repeated_clause, "disfluency", "合并相邻且内容相同的重复短语。", repeat=True)
        replace(r"((?:左|右)(?:上|下))[，,](?=(?:上|下)肢)", r"\1、", "disfluency", "整理同侧上下肢的并列表达。")

    replace(DATE, _date, "formatting", "按原文规范日期，不补写年份。")
    replace(CLOCK, _clock, "formatting", "将明确钟点规范为24小时制，保留原有时间精度。")
    replace(COLON_CLOCK, _clock, "formatting", "统一钟点分隔符和明确时段。")
    replace(r"(?P<date>(?:\d{4}年)?\d{1,2}月\d{1,2}日)\s*(?=\d{1,2}:\d{2})",
            r"\g<date> ", "formatting", "日期与钟点之间留空格。")
    replace(rf"百分之(?P<number>{NUMBER})", lambda m: (number(m['number']) + "%")
            if number(m['number']) is not None else m[0], "formatting", "将明确百分数改为数字与百分号。")
    replace(PAIRED_QUANTITY, _paired_quantity, "formatting", "规范数值范围或比值及单位，保留数值含义。", protect_temporal=True)
    replace(QUANTITY, _quantity, "formatting", "将明确数量改为阿拉伯数字、单位缩写，不换算剂量。", protect_temporal=True)
    replace(r"(?P<context>肌力(?:为|均为|均|约)?\s*)(?P<grade>[零〇一二两三四五0-5])"
            r"(?P<sign>加|减|[+＋\-－])?级",
            lambda m: m['context'] + number(m['grade']) + {"加": "+", "减": "-", "＋": "+", "－": "-"}.get(m['sign'], m['sign'] or "") + "级",
            "formatting", "规范肌力等级写法，保留加减级。")
    if not SPEECH_OBSERVATION.search(text):
        replace(SITE_CORRECTION, r"\g<after>", "correction", "原文明确口误更正，采用随后明确说出的部位。", repeat=True)
        replace(DOSE_CORRECTION, lambda m: m['after'] + m['unit'], "correction",
                "原文明确口误更正，采用随后同单位的数值；请核对录音。", repeat=True)
    return text, edits
