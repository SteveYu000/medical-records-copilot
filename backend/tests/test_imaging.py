# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from app.core.config import get_settings


def test_imaging_reports_503_when_endpoint_unreachable(client, monkeypatch):
    monkeypatch.setenv("RADAR_BASE_URL", "http://127.0.0.1:9")
    get_settings.cache_clear()
    encounter_id = client.get("/api/encounters").json()["items"][0]["id"]
    response = client.post(f"/api/encounters/{encounter_id}/imaging", params={"kind": "ct", "filename": "scan.png"},
                           content=b"\x89PNG\r\n\x1a\n", headers={"content-type": "image/png"})
    assert response.status_code == 503


def test_imaging_lists_empty_for_encounter(client):
    encounter_id = client.get("/api/encounters").json()["items"][0]["id"]
    assert client.get(f"/api/encounters/{encounter_id}/imaging").json() == []
