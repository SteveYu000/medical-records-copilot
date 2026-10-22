# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

def test_create_local_patient_and_access(client):
    response = client.post("/api/encounters", json={
        "name": "新建测试患者", "sex": "男", "birth_date": "1980-02-03",
        "hospital_no": "LOCAL-TEST-001", "department": "神经外科",
        "ward": "神外一病区", "bed": "18",
    })
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["name"] == "新建测试患者"
    assert created["hospital_no"] == "LOCAL-TEST-001"
    assert created["bed"] == "18"

    listing = client.get("/api/encounters?q=新建测试患者").json()
    assert any(item["id"] == created["id"] for item in listing["items"])
    rounds = client.get(f"/api/encounters/{created['id']}/rounds")
    assert rounds.status_code == 200 and rounds.json() == []

    duplicate = client.post("/api/encounters", json={
        "name": "重复住院号", "hospital_no": "LOCAL-TEST-001", "department": "神经外科",
    })
    assert duplicate.status_code == 409
