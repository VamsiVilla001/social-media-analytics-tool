"""Event and session lifecycle, including code generation and start/stop rules."""

from __future__ import annotations

import pytest


async def _create_event(client, headers, name="BGIS 2026", **extra):
    response = await client.post(
        "/api/events", headers=headers, json={"name": name, **extra}
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_event_code_is_derived_from_the_name(client, auth_headers):
    event = await _create_event(client, auth_headers["ANALYST"])
    assert event["event_code"] == "BGIS_2026"


async def test_event_code_can_be_supplied_and_is_normalised(client, auth_headers):
    event = await _create_event(
        client, auth_headers["ANALYST"], name="Skyesports Masters", event_code="sky masters-25"
    )
    assert event["event_code"] == "SKY_MASTERS_25"


async def test_duplicate_event_code_is_rejected(client, auth_headers):
    await _create_event(client, auth_headers["ANALYST"])
    response = await client.post(
        "/api/events", headers=auth_headers["ANALYST"], json={"name": "BGIS 2026"}
    )
    assert response.status_code == 409


async def test_session_code_is_namespaced_under_the_event(client, auth_headers):
    event = await _create_event(client, auth_headers["ANALYST"])
    response = await client.post(
        "/api/sessions",
        headers=auth_headers["ANALYST"],
        json={"event_id": event["id"], "name": "Grand Final D1"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["session_code"] == "BGIS_2026_GRAND_FINAL_D1"


async def test_session_can_be_looked_up_by_code(client, auth_headers):
    event = await _create_event(client, auth_headers["ANALYST"])
    await client.post(
        "/api/sessions",
        headers=auth_headers["ANALYST"],
        json={"event_id": event["event_code"], "name": "Day 1"},
    )
    response = await client.get(
        "/api/sessions/BGIS_2026_DAY_1", headers=auth_headers["VIEWER"]
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Day 1"
    assert response.json()["event_code"] == "BGIS_2026"


async def test_session_starts_as_draft_and_lists_under_its_event(client, auth_headers):
    event = await _create_event(client, auth_headers["ANALYST"])
    for name in ("Day 1", "Day 2", "Grand Finals"):
        await client.post(
            "/api/sessions",
            headers=auth_headers["ANALYST"],
            json={"event_id": event["id"], "name": name},
        )
    response = await client.get(
        f"/api/events/{event['id']}/sessions", headers=auth_headers["VIEWER"]
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body) == 3
    assert {s["status"] for s in body} == {"DRAFT"}


async def test_starting_a_session_without_sources_fails(client, auth_headers):
    event = await _create_event(client, auth_headers["ANALYST"])
    session = (
        await client.post(
            "/api/sessions",
            headers=auth_headers["ANALYST"],
            json={"event_id": event["id"], "name": "Day 1"},
        )
    ).json()

    response = await client.post(
        f"/api/sessions/{session['id']}/start", headers=auth_headers["ANALYST"]
    )
    assert response.status_code == 409
    assert "source" in response.json()["error"]["message"].lower()


async def test_start_then_stop_moves_status_and_flags_sources(client, auth_headers):
    event = await _create_event(client, auth_headers["ANALYST"])
    session = (
        await client.post(
            "/api/sessions",
            headers=auth_headers["ANALYST"],
            json={"event_id": event["id"], "name": "Day 1"},
        )
    ).json()
    added = await client.post(
        f"/api/sessions/{session['id']}/sources",
        headers=auth_headers["ANALYST"],
        json={
            "session_id": session["id"],
            "platform": "YOUTUBE",
            "source_type": "LIVE_CHAT",
            "external_source_id": "dQw4w9WgXcQ",
            "name": "Main stream chat",
        },
    )
    assert added.status_code == 201, added.text

    started = await client.post(
        f"/api/sessions/{session['id']}/start", headers=auth_headers["ANALYST"]
    )
    assert started.status_code == 200
    assert started.json()["session"]["status"] == "LIVE"
    assert len(started.json()["started_sources"]) == 1

    stopped = await client.post(
        f"/api/sessions/{session['id']}/stop", headers=auth_headers["ANALYST"]
    )
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "STOPPED"
    assert stopped.json()["sources"][0]["is_collecting"] is False


async def test_unimplemented_platform_source_is_rejected(client, auth_headers):
    event = await _create_event(client, auth_headers["ANALYST"])
    session = (
        await client.post(
            "/api/sessions",
            headers=auth_headers["ANALYST"],
            json={"event_id": event["id"], "name": "Day 1"},
        )
    ).json()
    response = await client.post(
        f"/api/sessions/{session['id']}/sources",
        headers=auth_headers["ANALYST"],
        json={
            "session_id": session["id"],
            "platform": "TWITCH",
            "source_type": "LIVE_CHAT",
            "external_source_id": "some-channel",
            "name": "Twitch chat",
        },
    )
    assert response.status_code == 422
    assert "does not support" in response.json()["error"]["message"]


async def test_duplicate_source_on_a_session_is_rejected(client, auth_headers):
    event = await _create_event(client, auth_headers["ANALYST"])
    session = (
        await client.post(
            "/api/sessions",
            headers=auth_headers["ANALYST"],
            json={"event_id": event["id"], "name": "Day 1"},
        )
    ).json()
    payload = {
        "session_id": session["id"],
        "platform": "YOUTUBE",
        "source_type": "COMMENTS",
        "external_source_id": "abc12345678",
        "name": "VOD comments",
    }
    first = await client.post(
        f"/api/sessions/{session['id']}/sources",
        headers=auth_headers["ANALYST"],
        json=payload,
    )
    assert first.status_code == 201
    second = await client.post(
        f"/api/sessions/{session['id']}/sources",
        headers=auth_headers["ANALYST"],
        json=payload,
    )
    assert second.status_code == 409


async def test_archiving_an_event_with_a_live_session_is_blocked(client, auth_headers):
    event = await _create_event(client, auth_headers["ANALYST"])
    session = (
        await client.post(
            "/api/sessions",
            headers=auth_headers["ANALYST"],
            json={"event_id": event["id"], "name": "Day 1"},
        )
    ).json()
    await client.post(
        f"/api/sessions/{session['id']}/sources",
        headers=auth_headers["ANALYST"],
        json={
            "session_id": session["id"],
            "platform": "YOUTUBE",
            "source_type": "LIVE_CHAT",
            "external_source_id": "dQw4w9WgXcQ",
            "name": "Chat",
        },
    )
    await client.post(
        f"/api/sessions/{session['id']}/start", headers=auth_headers["ANALYST"]
    )

    response = await client.post(
        f"/api/events/{event['id']}/archive", headers=auth_headers["ANALYST"]
    )
    assert response.status_code == 409


@pytest.mark.parametrize("role", ["VIEWER"])
async def test_viewer_cannot_start_a_session(client, auth_headers, role):
    event = await _create_event(client, auth_headers["ANALYST"])
    session = (
        await client.post(
            "/api/sessions",
            headers=auth_headers["ANALYST"],
            json={"event_id": event["id"], "name": "Day 1"},
        )
    ).json()
    response = await client.post(
        f"/api/sessions/{session['id']}/start", headers=auth_headers[role]
    )
    assert response.status_code == 403


async def test_session_actions_are_audited(client, auth_headers, session_factory):
    from sqlalchemy import select

    from app.models import AuditLog

    event = await _create_event(client, auth_headers["ANALYST"])
    await client.post(
        "/api/sessions",
        headers=auth_headers["ANALYST"],
        json={"event_id": event["id"], "name": "Day 1"},
    )
    async with session_factory() as session:
        actions = set((await session.scalars(select(AuditLog.action))).all())
    assert {"EVENT_CREATE", "SESSION_CREATE"} <= actions
