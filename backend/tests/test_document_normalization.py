# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import json
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.modules.clinical_facts.extraction import source_units
from app.modules.documents import normalization as wording
from app.modules.documents import normalization_evidence as retrieval


@pytest.fixture
def settings(monkeypatch):
    value = Settings(_env_file=None, text_model_provider="disabled", document_normalization_web_enabled=False)
    monkeypatch.setattr(wording, "get_settings", lambda: value)
    monkeypatch.setattr(retrieval, "get_settings", lambda: value)
    monkeypatch.setattr(retrieval.local_terms, "get_settings", lambda: value)
    monkeypatch.setattr(wording.text_ai, "available", lambda: value.text_model_provider == "http")
    return value


def units(text):
    return source_units([{"id": "round:r:1", "kind": "round_input", "round_id": "r", "input_revision": 1,
                          "text": text, "is_demo": False}])


def proposal(original="神智清楚", replacement="神志清楚", kind="terminology"):
    return {"unit_id": "0", "original": original, "replacement": replacement, "kind": kind, "reason": "疑似同音误词"}


def evidence(source="knowledge_base"):
    return {"id": "e0", "term": "神志清楚", "text": "规范表述为神志清楚，需结合患者实际情况。",
            "title": "术语资料", "source": source, "url": "", "reference": "chunk-1"}


def install_model(monkeypatch, settings, edits=None, *, quote="规范表述为神志清楚", accepted=True):
    settings.text_model_provider = "http"
    settings.text_model_name = "fixture"
    calls = []

    def model(system, user, schema, **kwargs):
        calls.append((kwargs["name"], json.loads(user)))
        if kwargs["name"] == "document_wording_proposals":
            return {"edits": edits if edits is not None else [proposal()]}
        return {"decisions": [{"id": edit["id"], "supported": accepted, "reason": "只核对术语拼写",
            "evidence": [{"evidence_id": "e0", "quote": quote}]} for edit in json.loads(user)["edits"]]}

    monkeypatch.setattr(wording.text_ai, "structured", model)
    return calls


def test_rules_remove_clear_fillers_without_changing_clinical_qualifiers(settings):
    original = "嗯，病人说，右侧额叶术后3天，无恶心，考虑感染，拟明日复查CT啊。"
    result = wording.normalize(units(original))
    text = result["texts"]["0"]
    assert text == "患者诉右侧额叶术后3天，无恶心，考虑感染，拟明日复查CT。"
    assert wording.anchors(text) == wording.anchors(original)
    change = result["report"]["changes"][0]
    assert change["original"] == original and change["requires_review"]
    assert change["source"]["input_revision"] == 1


def test_rule_cleanup_keeps_questions_and_meaningful_demonstratives(settings):
    text = "患者问这个肿物还疼吗？额叶病灶要复查吧？"
    result = wording.normalize(units(text))
    assert "".join(result["texts"].values()) == text


def test_patient_speech_observations_are_not_deleted_as_fillers(settings):
    text = "患者言语反应仅能回答 嗯。呃逆仍存在。"
    result = wording.normalize(units(text))
    assert "".join(result["texts"].values()) == text


def test_quote_layout_and_redundant_comma_are_cleaned_with_an_audit_record(settings):
    text = '入院情况（含查体）： ，因“左上肢麻木11天余。\n”入院。'
    raw = units(text)
    result = wording.normalize(raw)
    assert result["texts"]["0"] == '入院情况（含查体）：因“左上肢麻木11天余。”入院。'
    assert wording.anchors(result["texts"]["0"]) == wording.anchors(text)
    assert raw[0]["statement"] == text
    change = result["report"]["changes"][0]
    assert change["original"] == text and change["requires_review"] is True
    assert text[change["source"]["start"]:change["source"]["end"]] == text


def test_terminology_change_requires_exact_evidence_and_keeps_original_source(settings, monkeypatch):
    calls = install_model(monkeypatch, settings)
    monkeypatch.setattr(retrieval, "retrieve", lambda *args: ([evidence()], []))
    raw = units("神智清楚，右上肢肌力3级。")
    result = wording.normalize(raw)
    assert result["texts"]["0"] == "神志清楚，右上肢肌力3级。"
    assert raw[0]["statement"] == "神智清楚，右上肢肌力3级。"
    change = result["report"]["changes"][0]
    assert change["edits"][0]["evidence"] == [{"evidence_id": "e0", "quote": "规范表述为神志清楚"}]
    assert [item[0] for item in calls] == ["document_wording_proposals", "document_wording_review"]


@pytest.mark.parametrize("original,replacement", [
    ("右上肢", "左上肢"), ("3级", "5级"), ("无头痛", "有头痛"), ("考虑感染", "确诊感染"),
    ("拟复查", "已复查"), ("昨日", "今日"), ("0.5g", "5mg"), ("37℃", "37°F"),
])
def test_protected_changes_are_rejected_before_retrieval(settings, monkeypatch, original, replacement):
    baseline, _ = wording.dictation.normalize(original)
    install_model(monkeypatch, settings, [proposal(baseline, replacement)])

    def retrieve(terms, excluded):
        assert terms == []
        return [], []

    monkeypatch.setattr(retrieval, "retrieve", retrieve)
    result = wording.normalize(units(original + "。"))
    assert result["texts"]["0"] == baseline + "。"
    assert result["report"]["suggestions"]
    assert not any(edit["kind"] == "terminology" for change in result["report"]["changes"] for edit in change["edits"])


@pytest.mark.parametrize("quote", ["不存在的引用", "规范表述", ""])
def test_forged_or_irrelevant_quotes_cannot_change_terms(settings, monkeypatch, quote):
    install_model(monkeypatch, settings, quote=quote)
    monkeypatch.setattr(retrieval, "retrieve", lambda *args: ([evidence()], []))
    result = wording.normalize(units("神智清楚。"))
    assert result["texts"]["0"] == "神智清楚。" and result["report"]["suggestions"]


def test_unavailable_retrieval_keeps_term_but_still_cleans_speech(settings, monkeypatch):
    install_model(monkeypatch, settings)
    monkeypatch.setattr(retrieval, "retrieve", lambda *args: ([], ["检索不可用"]))
    result = wording.normalize(units("嗯，病人说，神智清楚啊。"))
    assert result["texts"]["0"] == "患者诉神智清楚。"
    assert result["report"]["suggestions"] and "检索不可用" in result["warnings"]


def test_model_cannot_add_new_findings_as_a_wording_edit(settings, monkeypatch):
    install_model(monkeypatch, settings, [proposal("神智清楚", "神志清楚，瞳孔等大等圆", "wording")])
    monkeypatch.setattr(retrieval, "retrieve", lambda *args: ([], []))
    result = wording.normalize(units("神智清楚。"))
    assert result["texts"]["0"] == "神智清楚。" and not result["report"]["changes"]


def test_ambiguous_or_malformed_review_keeps_raw_terms(settings, monkeypatch):
    install_model(monkeypatch, settings, accepted=False)
    monkeypatch.setattr(retrieval, "retrieve", lambda *args: ([evidence()], []))
    assert wording.normalize(units("神智清楚。"))["report"]["suggestions"]
    monkeypatch.setattr(wording.text_ai, "structured", lambda *args, **kwargs: {"untrusted": "改成正常查体"})
    result = wording.normalize(units("神智清楚。"))
    assert result["texts"]["0"] == "神智清楚。" and result["warnings"]


def test_local_and_web_are_both_queried_with_terms_only(settings, monkeypatch):
    settings.document_normalization_web_enabled = True
    queries = []
    monkeypatch.setattr(retrieval.knowledge, "configured", lambda: True)

    def local(term, **kwargs):
        queries.append(("local", term))
        return {"results": [{"chunk_id": "c1", "heading_path": "词语", "content": "神志清楚是该词条的规范写法。"}]}

    def web(terms):
        queries.append(("web", terms))
        return {"神志清楚": "神志清楚是术语条目。"}

    monkeypatch.setattr(retrieval.knowledge, "search", local)
    monkeypatch.setattr(retrieval.web_search, "dictionary", lambda: SimpleNamespace(search_entity_descriptions=web))
    found, _ = retrieval.retrieve(["神志清楚", "患者张三右侧肌力3级", "张三", "TEST-0001"], ["张三"])
    assert {item["source"] for item in found} == {"knowledge_base", "web_search"}
    assert queries == [("local", "神志清楚"), ("web", ["神志清楚"])]
    assert found[1]["url"].startswith(retrieval.web_search.BASE_URL)


def test_repeated_phrase_is_not_replaced_ambiguously(settings, monkeypatch):
    install_model(monkeypatch, settings)
    monkeypatch.setattr(retrieval, "retrieve", lambda *args: ([], []))
    result = wording.normalize(units("神智清楚，重复神智清楚。"))
    assert result["texts"]["0"] == "神智清楚，重复神智清楚。"
    assert "唯一定位" in result["report"]["suggestions"][0]["review_reason"]


def test_patient_name_cannot_be_sent_as_a_corrected_search_term(settings, monkeypatch):
    install_model(monkeypatch, settings, [proposal("王明", "王鸣")])

    def retrieve(terms, excluded):
        assert terms == []
        return [], []

    monkeypatch.setattr(retrieval, "retrieve", retrieve)
    result = wording.normalize(units("患者王明神志清楚。"), excluded=["王明"])
    assert result["texts"]["0"] == "患者王明神志清楚。" and not result["report"]["changes"]


def test_existing_local_chunks_work_without_a_running_retrieval_service(settings, monkeypatch, tmp_path):
    settings.document_local_knowledge_path = str(tmp_path)
    path = tmp_path / "guideline.jsonl"
    path.write_text(json.dumps({"chunk_id": "c1", "heading_path": "术语", "content": "神志清楚为规范表述。"},
                               ensure_ascii=False) + "\n", encoding="utf-8")
    monkeypatch.setattr(retrieval.knowledge, "configured", lambda: False)
    found, notes = retrieval.retrieve(["神志清楚"])
    assert len(found) == 1 and found[0]["source"] == "knowledge_base"
    assert found[0]["retrieval_mode"] == "local_chunks" and found[0]["reference"] == "c1"
    assert "未检索" not in "".join(notes)


def test_local_chunks_are_used_when_hybrid_service_is_unavailable(settings, monkeypatch, tmp_path):
    settings.document_local_knowledge_path = str(tmp_path)
    (tmp_path / "terms.jsonl").write_text(json.dumps({"chunk_id": "c1", "content": "神志清楚为规范表述。"}), encoding="utf-8")
    monkeypatch.setattr(retrieval.knowledge, "configured", lambda: True)

    def unavailable(*args, **kwargs):
        raise RuntimeError("offline")

    monkeypatch.setattr(retrieval.knowledge, "search", unavailable)
    found, notes = retrieval.retrieve(["神志清楚"])
    assert found and any("暂不可用" in note for note in notes)


def test_local_chunk_cache_tracks_source_file_changes(settings, tmp_path):
    import os

    settings.document_local_knowledge_path = str(tmp_path)
    path = tmp_path / "terms.jsonl"
    path.write_text(json.dumps({"content": "尚无目标词条。"}), encoding="utf-8")
    assert not retrieval.local_terms.search("神志清楚")["results"]
    timestamp = path.stat().st_mtime_ns + 1000000000
    path.write_text(json.dumps({"content": "新增词条神志清楚。"}), encoding="utf-8")
    os.utime(path, ns=(timestamp, timestamp))
    assert retrieval.local_terms.search("神志清楚")["results"]


def test_normalization_can_be_disabled(settings):
    settings.document_normalization_enabled = False
    result = wording.normalize(units("嗯，病人说，头疼啊。"))
    assert result["texts"]["0"] == "嗯，病人说，头疼啊。"
    assert result["report"]["mode"] == "disabled"


def test_dictation_rules_work_offline_and_keep_original_source_spans(settings):
    original = "左上、左上呃呃，下下肢肌力均四加级。八月二日上午九点予药零点五克。"
    raw = units(original)
    result = wording.normalize(raw)
    assert list(result["texts"].values()) == ["左上、下肢肌力均4+级。", "8月2日 9:00予药0.5g。"]
    assert [item["statement"] for item in raw] == ["左上、左上呃呃，下下肢肌力均四加级。", "八月二日上午九点予药零点五克。"]
    for change in result["report"]["changes"]:
        source = change["source"]
        assert original[source["start"]:source["end"]] == change["original"]
        assert change["requires_review"]
        assert all(edit["id"] for edit in change["edits"])
    assert {edit["kind"] for change in result["report"]["changes"] for edit in change["edits"]} >= {"formatting", "disfluency"}


@pytest.mark.parametrize("original,replacement", [
    ("零点五克", "5g"), ("四加级", "4-级"), ("五毫克每公斤", "5mg/h"),
])
def test_model_cannot_change_rules_normalized_quantity_grade_or_unit(settings, monkeypatch, original, replacement):
    source = "右上肢肌力" + original if original == "四加级" else "拟予药" + original
    baseline, _ = wording.dictation.normalize(source)
    formatted = "4+级" if original == "四加级" else "0.5g" if original == "零点五克" else "5mg/kg"
    calls = install_model(monkeypatch, settings, [proposal(formatted, replacement, "wording")])
    monkeypatch.setattr(retrieval, "retrieve", lambda *args: ([], []))
    result = wording.normalize(units(source + "。"))
    assert result["texts"]["0"] == baseline + "。"
    assert result["report"]["suggestions"]
    assert calls[0][1]["clauses"][0]["text"] == baseline + "。"


def test_explicit_correction_is_recorded_and_uncued_conflict_is_not_deleted(settings):
    text = "给药五毫克，不对，十毫克。左上肢肌力3级，右上肢肌力4级。"
    result = wording.normalize(units(text))
    assert list(result["texts"].values()) == ["给药10mg。", "左上肢肌力3级，右上肢肌力4级。"]
    assert any(edit["kind"] == "correction" for edit in result["report"]["changes"][0]["edits"])
    assert any("录音" in warning for warning in result["warnings"])
