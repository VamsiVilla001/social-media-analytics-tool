"""Authentication and role-based authorisation."""

from __future__ import annotations

import pytest


async def test_login_returns_token_and_sets_refresh_cookie(client, users):
    response = await client.post(
        "/api/auth/login",
        json={"email": "admin@tesseract.gg", "password": "correct-horse-battery-staple"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["role"] == "ADMIN"
    assert "tsi_refresh" in response.cookies


async def test_login_rejects_wrong_password(client, users):
    response = await client.post(
        "/api/auth/login",
        json={"email": "admin@tesseract.gg", "password": "wrong-password"},
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_error"


async def test_login_rejects_unknown_account_without_leaking_existence(client, users):
    unknown = await client.post(
        "/api/auth/login",
        json={"email": "nobody@tesseract.gg", "password": "whatever-password"},
    )
    wrong = await client.post(
        "/api/auth/login",
        json={"email": "admin@tesseract.gg", "password": "whatever-password"},
    )
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json()["error"]["message"] == wrong.json()["error"]["message"]


async def test_inactive_account_cannot_log_in(client, users, session_factory):
    from app.models import User

    async with session_factory() as session:
        user = await session.get(User, users["VIEWER"].id)
        user.is_active = False
        await session.commit()

    response = await client.post(
        "/api/auth/login",
        json={"email": "viewer@tesseract.gg", "password": "correct-horse-battery-staple"},
    )
    assert response.status_code == 401
    assert "deactivated" in response.json()["error"]["message"].lower()


async def test_me_requires_a_token(client):
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_me_rejects_a_garbage_token(client):
    response = await client.get(
        "/api/auth/me", headers={"Authorization": "Bearer not-a-real-token"}
    )
    assert response.status_code == 401


async def test_refresh_rotates_the_session(client, users):
    login = await client.post(
        "/api/auth/login",
        json={"email": "analyst@tesseract.gg", "password": "correct-horse-battery-staple"},
    )
    first_token = login.json()["access_token"]

    refreshed = await client.post("/api/auth/refresh")
    assert refreshed.status_code == 200
    assert refreshed.json()["access_token"] != first_token

    me = await client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {refreshed.json()['access_token']}"},
    )
    assert me.status_code == 200
    assert me.json()["email"] == "analyst@tesseract.gg"


async def test_reused_refresh_token_revokes_the_family(client, users):
    await client.post(
        "/api/auth/login",
        json={"email": "analyst@tesseract.gg", "password": "correct-horse-battery-staple"},
    )
    stale = client.cookies.get("tsi_refresh")

    assert (await client.post("/api/auth/refresh")).status_code == 200

    client.cookies.set("tsi_refresh", stale)
    replay = await client.post("/api/auth/refresh")
    assert replay.status_code == 401


@pytest.mark.parametrize(
    ("role", "expected"),
    [("ADMIN", 200), ("ANALYST", 403), ("VIEWER", 403)],
)
async def test_only_admins_can_list_users(client, auth_headers, role, expected):
    response = await client.get("/api/users", headers=auth_headers[role])
    assert response.status_code == expected


@pytest.mark.parametrize(
    ("role", "expected"),
    [("ADMIN", 201), ("ANALYST", 201), ("VIEWER", 403)],
)
async def test_viewers_cannot_create_events(client, auth_headers, role, expected):
    response = await client.post(
        "/api/events",
        headers=auth_headers[role],
        json={"name": f"Permission Check {role}"},
    )
    assert response.status_code == expected


async def test_viewer_can_read_events(client, auth_headers):
    assert (await client.get("/api/events", headers=auth_headers["VIEWER"])).status_code == 200


async def test_admin_cannot_deactivate_themselves(client, auth_headers, users):
    response = await client.patch(
        f"/api/users/{users['ADMIN'].id}",
        headers=auth_headers["ADMIN"],
        json={"is_active": False},
    )
    assert response.status_code == 422


async def test_password_change_requires_the_current_password(client, auth_headers):
    response = await client.post(
        "/api/auth/password",
        headers=auth_headers["VIEWER"],
        json={"current_password": "nope", "new_password": "a-brand-new-password-1"},
    )
    assert response.status_code == 401


async def test_login_is_audited(client, users, session_factory):
    from sqlalchemy import select

    from app.models import AuditLog

    await client.post(
        "/api/auth/login",
        json={"email": "admin@tesseract.gg", "password": "correct-horse-battery-staple"},
    )
    async with session_factory() as session:
        actions = (await session.scalars(select(AuditLog.action))).all()
    assert "LOGIN" in actions
