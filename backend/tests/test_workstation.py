from app.modules.documents.service import plain_document


def prepare(client, key="ui"):
    encounter = client.get("/api/encounters").json()["items"][0]
    item = client.post("/api/rounds", json={"encounter_id": encounter["id"], "client_key": key}).json()
    saved = client.put(f"/api/rounds/{item['id']}/input", json={
        "expected_revision": 0, "occurred_at": "2026-10-11T08:30:00+08:00",
        "text": "患者诉头痛减轻。\n本次神志清楚。\n拟明日复查头颅 CT。",
    })
    assert saved.status_code == 200, saved.text
    extracted = client.post(f"/api/rounds/{item['id']}/input-extractions", json={"expected_revision": 1})
    assert extracted.status_code == 200, extracted.text
    return encounter, saved.json(), extracted.json()["items"]


def generate(client):
    encounter, item, facts = prepare(client)
    for fact in facts:
        result = client.post(f"/api/facts/{fact['id']}/decision", json={"status": "confirmed"})
        assert result.status_code == 200, result.text
    snapshot = client.post("/api/fact-snapshots", json={
        "encounter_id": encounter["id"], "expected_version": 0, "fact_ids": [f["id"] for f in facts],
    }).json()
    doc = client.post(f"/api/encounters/{encounter['id']}/documents", json={
        "client_key": "ui-doc", "document_type": "rounds", "round_id": item["id"],
    }).json()
    result = client.post(f"/api/documents/{doc['id']}/generate", json={
        "expected_revision": 0, "snapshot_id": snapshot["id"],
    })
    assert result.status_code == 200, result.text
    return encounter, item, facts, result.json()


def test_round_input_versions_sources_and_pending_edits(client):
    _, item, facts = prepare(client)
    assert client.get(f"/api/rounds/{item['id']}").json()["input_text"] == item["input_text"]
    assert facts[2]["section"] == "plan" and facts[2]["event_state"] == "planned"
    repeated = client.post(f"/api/rounds/{item['id']}/input-extractions", json={"expected_revision": 1}).json()
    assert {f["id"] for f in repeated["items"]} == {f["id"] for f in facts}
    stale = client.put(f"/api/rounds/{item['id']}/input", json={
        "expected_revision": 0, "occurred_at": "2026-10-11T08:30:00+08:00", "text": "覆盖旧输入",
    })
    assert stale.status_code == 409
    fact = facts[1]
    body = {key: fact[key] for key in ("statement", "section", "concept", "subject", "temporal", "polarity", "certainty", "event_state")}
    body.update(round_id=item["id"], event_state="result")
    edited = client.put(f"/api/facts/{fact['id']}", json=body)
    assert edited.status_code == 200, edited.text
    assert edited.json()["source"]["text"] == fact["statement"]
    assert client.post(f"/api/facts/{fact['id']}/decision", json={"status": "confirmed"}).status_code == 200
    assert client.put(f"/api/facts/{fact['id']}", json=body).status_code == 409


def test_confirmed_export_is_immutable_after_new_draft(client):
    encounter, item, _, doc = generate(client)
    confirmation = client.post(f"/api/documents/{doc['id']}/confirm", json={
        "expected_revision": 1, "acknowledged": True,
    })
    assert confirmation.status_code == 200, confirmation.text
    confirmed = confirmation.json()
    assert encounter["id"] in confirmed["text"]
    assert "拟明日复查头颅 CT" in confirmed["text"]
    again = client.post(f"/api/documents/{doc['id']}/confirm", json={"expected_revision": 1, "acknowledged": True})
    assert again.json()["id"] == confirmed["id"]
    parts = [{"id": s["id"], "editor_json": s["editor_json"], "bindings": []} for s in doc["sections"]]
    parts[0]["editor_json"] = plain_document("医生修改后的新草稿")
    saved = client.put(f"/api/documents/{doc['id']}", json={
        "expected_revision": 1, "snapshot_id": doc["snapshot_id"], "sections": parts, "pending_note": "待复查结果",
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["revision"] == 2 and saved.json()["confirmation"] is None
    old = client.get(f"/api/documents/{doc['id']}/confirmations/{confirmed['id']}/export")
    assert old.status_code == 200 and old.text == confirmed["text"]
    assert "医生修改后的新草稿" not in old.text
    assert client.get(f"/api/documents/{doc['id']}/revisions/1").json()["sections"][0]["text"] == "患者诉头痛减轻。"
    assert client.post(f"/api/documents/{doc['id']}/confirm", json={"expected_revision": 1, "acknowledged": True}).status_code == 409
    second = client.post(f"/api/documents/{doc['id']}/confirm", json={"expected_revision": 2, "acknowledged": True})
    assert second.status_code == 200 and "待复查结果" in second.json()["text"]
    assert len(client.get(f"/api/documents/{doc['id']}/confirmations").json()) == 2


def test_changed_input_invalidates_source_confirmation(client):
    _, item, _, doc = generate(client)
    changed = client.put(f"/api/rounds/{item['id']}/input", json={
        "expected_revision": 1, "occurred_at": "2026-10-11T08:30:00+08:00", "text": "新一轮更正后的原文",
    })
    assert changed.status_code == 200
    assert client.post(f"/api/documents/{doc['id']}/confirm", json={"expected_revision": 1, "acknowledged": True}).status_code == 409
    assert client.post(f"/api/documents/{doc['id']}/generate", json={"expected_revision": 1, "snapshot_id": doc["snapshot_id"]}).status_code == 409


def test_round_sources_and_export_access_are_scoped(client):
    encounter, item, facts, doc = generate(client)
    other_round = client.post("/api/rounds", json={"encounter_id": encounter["id"], "client_key": "other-round"}).json()
    wrong_doc = client.post(f"/api/encounters/{encounter['id']}/documents", json={
        "client_key": "wrong-doc", "round_id": other_round["id"],
    }).json()
    assert client.post(f"/api/documents/{wrong_doc['id']}/generate", json={"expected_revision": 0, "snapshot_id": doc["snapshot_id"]}).status_code == 422
    confirmed = client.post(f"/api/documents/{doc['id']}/confirm", json={"expected_revision": 1, "acknowledged": True}).json()
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"username": "other", "password": "demo-change-me"}).status_code == 200
    assert client.get(f"/api/rounds/{item['id']}").status_code == 404
    assert client.get(f"/api/documents/{doc['id']}/confirmations/{confirmed['id']}/export").status_code == 404
    assert client.get(f"/api/documents/{doc['id']}/confirmations").status_code == 404


def test_no_unconfirmed_facts_or_fake_order_results(client):
    encounter, item, facts = prepare(client)
    refused = client.post("/api/fact-snapshots", json={
        "encounter_id": encounter["id"], "expected_version": 0, "fact_ids": [facts[0]["id"]],
    })
    assert refused.status_code == 422
    fake_order = client.post(f"/api/encounters/{encounter['id']}/facts", json={
        "statement": "已开医嘱", "section": "plan", "concept": "医嘱", "event_state": "ordered", "round_id": item["id"],
    })
    assert fake_order.status_code == 422
    naive_time = client.put(f"/api/rounds/{item['id']}/input", json={
        "expected_revision": 1, "text": "输入", "occurred_at": "2026-10-11T08:30:00",
    })
    assert naive_time.status_code == 422
