def test_imaging_reports_503_when_service_not_configured(client):
    encounter_id = client.get("/api/encounters").json()["items"][0]["id"]
    response = client.post(f"/api/encounters/{encounter_id}/imaging", params={"kind": "ct", "filename": "scan.png"},
                           content=b"\x89PNG\r\n\x1a\n", headers={"content-type": "image/png"})
    assert response.status_code == 503


def test_imaging_lists_empty_for_encounter(client):
    encounter_id = client.get("/api/encounters").json()["items"][0]["id"]
    assert client.get(f"/api/encounters/{encounter_id}/imaging").json() == []
