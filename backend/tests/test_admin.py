# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import time

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def admin_client(environment):
    from app.main import app
    with TestClient(app) as connection:
        result = connection.post("/api/auth/login", json={"username": "admin", "password": "demo-change-me"})
        assert result.status_code == 200, result.text
        yield connection


def _login(client, username, password):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def _create_user(admin_client, username="newdoctor", password="newdoctor-pass-123"):
    response = admin_client.post("/api/admin/users", json={
        "username": username, "name": "新医生", "department": "神经外科",
        "role": "doctor", "password": password,
    })
    assert response.status_code == 201, response.text
    return response.json()


def test_admin_routes_require_admin(client):
    assert client.get("/api/admin/users").status_code == 403
    assert client.post("/api/admin/users", json={
        "username": "x", "name": "x", "department": "x", "role": "doctor", "password": "123456789012",
    }).status_code == 403
    assert client.patch("/api/admin/users/any", json={"active": False}).status_code == 403
    assert client.post("/api/admin/users/any/password", json={"password": "123456789012"}).status_code == 403
    assert client.get("/api/audit").status_code == 403
    assert client.get("/api/audit/actions").status_code == 403


def test_admin_lists_creates_and_updates_users(admin_client):
    listing = admin_client.get("/api/admin/users")
    assert listing.status_code == 200, listing.text
    assert listing.json()["total"] == 3
    assert {item["username"] for item in listing.json()["items"]} == {"admin", "doctor", "other"}

    user = _create_user(admin_client)
    assert user["role"] == "doctor" and user["active"] is True
    assert admin_client.post("/api/admin/users", json={
        "username": "newdoctor", "name": "重复", "department": "神经外科",
        "role": "doctor", "password": "newdoctor-pass-123",
    }).status_code == 409

    updated = admin_client.patch(f"/api/admin/users/{user['id']}", json={
        "name": "新管理员", "department": "系统管理", "role": "admin",
    })
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == "新管理员"
    assert updated.json()["role"] == "admin"

    filtered = admin_client.get("/api/admin/users?q=新管理员&role=admin&active=true")
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["username"] == "newdoctor"

    from app.main import app
    with TestClient(app) as other:
        assert _login(other, "newdoctor", "newdoctor-pass-123").status_code == 200
        assert other.get("/api/auth/me").status_code == 200


def test_admin_deactivates_user_and_revokes_sessions(admin_client):
    user = _create_user(admin_client, "tempdoctor", "tempdoctor-pass-123")
    from app.main import app
    with TestClient(app) as other:
        assert _login(other, "tempdoctor", "tempdoctor-pass-123").status_code == 200
        assert other.get("/api/auth/me").status_code == 200

        deactivated = admin_client.patch(f"/api/admin/users/{user['id']}", json={"active": False})
        assert deactivated.status_code == 200, deactivated.text
        assert deactivated.json()["active"] is False
        assert other.get("/api/auth/me").status_code == 401

        assert _login(other, "tempdoctor", "tempdoctor-pass-123").status_code == 401

    admin = admin_client.get("/api/auth/me").json()
    assert admin_client.patch(f"/api/admin/users/{admin['id']}", json={"active": False}).status_code == 409
    assert admin_client.patch(f"/api/admin/users/{admin['id']}", json={"role": "doctor"}).status_code == 409


def test_admin_resets_password_and_revokes_other_sessions(admin_client):
    user = _create_user(admin_client, "resetdoctor", "resetdoctor-pass-123")
    from app.main import app
    with TestClient(app) as other:
        assert _login(other, "resetdoctor", "resetdoctor-pass-123").status_code == 200
        assert other.get("/api/auth/me").status_code == 200

        reset = admin_client.post(f"/api/admin/users/{user['id']}/password",
                                  json={"password": "resetdoctor-new-456"})
        assert reset.status_code == 200, reset.text
        assert other.get("/api/auth/me").status_code == 401

        assert _login(other, "resetdoctor", "resetdoctor-pass-123").status_code == 401
        assert _login(other, "resetdoctor", "resetdoctor-new-456").status_code == 200

    admin = admin_client.get("/api/auth/me").json()
    self_reset = admin_client.post(f"/api/admin/users/{admin['id']}/password",
                                   json={"password": "admin-new-pass-789"})
    assert self_reset.status_code == 200, self_reset.text
    assert admin_client.get("/api/auth/me").status_code == 200
    assert _login(admin_client, "admin", "admin-new-pass-789").status_code == 200


def test_audit_query_filters_and_actions(admin_client):
    _create_user(admin_client, "auditdoctor", "auditdoctor-pass-123")
    now = time.time()

    listing = admin_client.get("/api/audit?limit=20")
    assert listing.status_code == 200, listing.text
    body = listing.json()
    assert body["total"] >= 2
    assert len(body["items"]) >= 2
    assert {"id", "actor_username", "action", "target_type", "target_id", "details", "created_at"} <= set(body["items"][0])

    by_user = admin_client.get("/api/audit?q=admin&limit=100")
    assert by_user.status_code == 200
    assert by_user.json()["total"] >= 2
    assert all(item["actor_username"] == "admin" for item in by_user.json()["items"])

    by_action = admin_client.get("/api/audit?action=user_create&limit=20")
    assert by_action.status_code == 200
    assert by_action.json()["total"] == 1
    assert by_action.json()["items"][0]["target_id"]

    by_target = admin_client.get("/api/audit?target_type=user&limit=20")
    assert by_target.status_code == 200
    assert by_target.json()["total"] >= 2

    assert admin_client.get(f"/api/audit?since={now + 3600}").json()["total"] == 0
    assert admin_client.get(f"/api/audit?until={now - 3600}").json()["total"] == 0

    paged = admin_client.get("/api/audit?limit=1&offset=0").json()
    assert len(paged["items"]) == 1
    assert paged["total"] >= 2

    actions = admin_client.get("/api/audit/actions")
    assert actions.status_code == 200
    assert {"login", "user_create"} <= set(actions.json()["items"])

