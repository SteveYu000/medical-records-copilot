# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import pytest

from app.modules.documents.dictation import normalize


@pytest.mark.parametrize('source,expected', [
    ('左上、左上呃呃，下下肢肌力均四加级', '左上、下肢肌力均4+级'),
    ('右右上肢肌力四减级', '右上肢肌力4-级'),
    ('右上肢肌力4加级', '右上肢肌力4+级'),
    ('患者患者诉头痛，头痛三天', '患者诉头痛3天'),
    ('查体左上肢、左上肢肌力四级', '查体左上肢肌力4级'),
    ('查体：神志清楚，神志清楚，无呕吐', '查体：神志清楚，无呕吐'),
    ('静滴零点五克，每次两片，每日三次', '静滴0.5g，每次2片，每日3次'),
    ('剂量二十五毫克，三十七点五摄氏度', '剂量25mg，37.5°C'),
    ('五毫克每公斤每分钟', '5mg/kg/min'),
    ('半片，一片半，一小时半，半小时', '0.5片，1.5片，1.5h，0.5h'),
    ('五至十毫克，零点五到一克', '5至10mg，0.5到1g'),
    ('血压一百二十杠八十毫米汞柱，血糖五点六毫摩尔每升', '血压120/80mmHg，血糖5.6mmol/L'),
    ('十微克，五百毫升，八十万国际单位，百分之九十五', '10μg，500mL，800000IU，95%'),
    ('八月二日上午九点', '8月2日 9:00'),
    ('八月二号下午三点半', '8月2日 15:30'),
    ('二零二六年八月二日上午九点五分三十秒', '2026年8月2日 9:05:30'),
    ('二千零二十六年十一月二日下午三时一刻', '2026年11月2日 15:15'),
    ('上午九点整复查，下午三点三刻复诊', '9:00复查，15:45复诊'),
    ('凌晨零点五分，中午十二点，中午一点', '0:05，12:00，13:00'),
    ('八月二日 上午09：05', '8月2日 9:05'),
    ('拟明日上午九点复查，持续三天', '拟明日9:00复查，持续3天'),
    ('左上肢，不对，是右上肢肌力四级', '右上肢肌力4级'),
    ('给药五毫克，不对，十毫克', '给药10mg'),
    ('左上肢，说错了，右上肢，更正为左下肢', '左下肢'),
])
def test_clear_dictation_is_normalized_without_inference(source, expected):
    text, edits = normalize(source)
    assert text == expected
    assert edits and all(edit['original'] != edit['replacement'] for edit in edits)
    assert normalize(text) == (text, [])


@pytest.mark.parametrize('source', [
    '一百二毫克，两三片，十几毫克',
    '左上肢、右上肢肌力均4级',
    '左上肢肌力3级，右下肢肌力4+级',
    '服药5mg，服药5mg',
    '既往无头痛，今日有头痛',
    '呃逆仍存在',
    '患者言语反应仅能回答 嗯',
    '患者反复说出左上、左上呃呃，下下肢',
    '患者说“给药五毫克，不对，十毫克”',
    '上午二十五点，晚上十二点，下午十三点',
    '9:75复查，25:00复查',
    '不对称，右上肢无力',
    '病情好一点，有一点头痛，三点定位',
    '三分之一片',
    '八点五月二日',
    '三点五时',
    '上午九点五点',
    '二月三十日',
    '需要一克隆抗体',
    '拟取消给药，尚未完成',
])
def test_ambiguous_values_distinct_events_and_speech_findings_are_preserved(source):
    assert normalize(source) == (source, [])


def test_unchanged_clinical_qualifiers_survive_explicit_repairs():
    source = '拟予药零点五克，未给予，无过敏史，昨日右上肢肌力四加级'
    text, _ = normalize(source)
    assert text == '拟予药0.5g，未给予，无过敏史，昨日右上肢肌力4+级'


def test_excluded_identity_is_not_reformatted_as_a_measurement():
    text, edits = normalize('患者王一升，体温三十七摄氏度', excluded=['王一升'])
    assert text == '患者王一升，体温37°C'
    assert len(edits) == 1
