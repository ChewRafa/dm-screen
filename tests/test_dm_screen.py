"""Tests for the configurable DM's Screen page.

The DM screen stores one JSON configuration per user. These tests cover the
default layout, validation/normalisation, persistence, per-user isolation,
fragment rendering, campaign ownership, and the missing-reference fallback.
"""

import json
import uuid

import pytest
from fastapi.testclient import TestClient

import main

HX = {"HX-Request": "true"}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setattr(main, "DB_PATH", str(db_file))
    main.init_db()
    with TestClient(main.app) as c:
        yield c


def register(client) -> str:
    username = "ui_" + uuid.uuid4().hex[:8]
    r = client.post(
        "/register",
        data={"username": username, "password": "pwtest1234"},
        follow_redirects=False,
    )
    assert r.status_code == 303, r.status_code
    return username


def save_config(client, widgets):
    return client.post("/screen/config", json={"config": {"version": 1, "widgets": widgets}})


def screen_row(username):
    conn = main.get_db()
    try:
        return conn.execute(
            """SELECT s.* FROM dm_screens s
               JOIN users u ON u.id = s.user_id
               WHERE u.username = ?""",
            (username,),
        ).fetchone()
    finally:
        conn.close()


def test_screen_requires_auth(client):
    for method, url in (
        ("get", "/screen"),
        ("get", "/screen/board"),
        ("post", "/screen/config"),
        ("post", "/screen/reset"),
    ):
        r = getattr(client, method)(url, follow_redirects=False)
        assert r.status_code == 303, (method, url, r.status_code)
        assert r.headers["location"] == "/login"


def test_screen_default_layout_renders(client):
    register(client)
    r = client.get("/screen")
    assert r.status_code == 200
    for marker in (
        "screen-grid",
        "screen-widget",
        "Quick Reference",
        "Conditions",
        "Initiative",
        "Session Notes",
        "screenBoard",
        "add-widget-title",
        "x-data='initiativeTracker(",
    ):
        assert marker in r.text, marker

    conn = main.get_db()
    try:
        assert conn.execute("SELECT COUNT(*) FROM dm_screens").fetchone()[0] == 1
    finally:
        conn.close()


def test_screen_saves_and_reloads_config(client):
    username = register(client)
    widgets = [
        {
            "id": "notes-1",
            "type": "notes",
            "title": "Table Notes",
            "span": 2,
            "settings": {"text": "Remember the lantern."},
        },
        {
            "id": "dice-1",
            "type": "dice",
            "title": "Dice",
            "span": 1,
            "settings": {},
        },
    ]
    r = save_config(client, widgets)
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is True
    assert [w["id"] for w in data["config"]["widgets"]] == ["notes-1", "dice-1"]
    assert data["config"]["widgets"][0]["span"] == 2

    r = client.get("/screen")
    assert r.status_code == 200
    assert "Table Notes" in r.text
    assert "Remember the lantern." in r.text
    assert "Default" not in r.text or "default-notes" not in r.text

    row = screen_row(username)
    assert row is not None
    saved = json.loads(row["config"])
    assert saved["widgets"][0]["title"] == "Table Notes"


def test_screen_normalizes_invalid_config(client):
    register(client)
    r = save_config(
        client,
        [
            {"type": "not_a_widget"},
            {
                "type": "notes",
                "title": "   ",
                "span": 9,
                "settings": {"text": "x" * 25000},
            },
            {
                "type": "pinned_reference",
                "span": 2,
                "settings": {
                    "items": [
                        {"entity_type": "not_a_table", "entity_id": 1},
                        {"entity_type": "spell", "entity_id": "3"},
                        {"entity_type": "spell", "entity_id": 3},
                        {"entity_type": "monster", "entity_id": -5},
                    ]
                },
            },
        ],
    )
    assert r.status_code == 200
    widgets = r.json()["config"]["widgets"]
    assert [w["type"] for w in widgets] == ["notes", "pinned_reference"]
    assert widgets[0]["title"] == "Session Notes"
    assert widgets[0]["span"] == 1
    assert len(widgets[0]["settings"]["text"]) == 20000
    assert widgets[1]["settings"]["items"] == [{"entity_type": "spell", "entity_id": 3}]


def test_screen_sanitizes_widget_ids(client):
    register(client)
    r = save_config(
        client,
        [{"id": '"><script>alert(1)</script>', "type": "dice", "title": "Dice"}],
    )
    assert r.status_code == 200
    widget_id = r.json()["config"]["widgets"][0]["id"]
    assert widget_id
    assert all(char.isalnum() or char in "_-" for char in widget_id)
    assert "<" not in widget_id


def test_screen_caps_widget_count_and_ids(client):
    register(client)
    widgets = [
        {"id": "duplicate", "type": "notes", "title": f"Note {i}", "settings": {"text": ""}}
        for i in range(70)
    ]
    r = save_config(client, widgets)
    assert r.status_code == 200
    result = r.json()["config"]["widgets"]
    assert len(result) == 60
    assert len({w["id"] for w in result}) == 60


def test_screen_rejects_malformed_payloads(client):
    register(client)
    r = client.post(
        "/screen/config",
        content="not json",
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 400

    r = client.post("/screen/config", json=[1, 2, 3])
    assert r.status_code == 400


def test_screen_notes_are_escaped_for_alpine(client):
    register(client)
    payload = '<script>alert("x")</script> & <b>bold</b>'
    r = save_config(
        client,
        [{"id": "n", "type": "notes", "title": "Notes", "settings": {"text": payload}}],
    )
    assert r.status_code == 200

    r = client.get("/screen")
    assert r.status_code == 200
    assert '<script>alert("x")</script>' not in r.text
    assert r"\u003cscript\u003e" in r.text
    assert r"\u0026 \u003cb\u003e" in r.text


def test_screen_board_fragment(client):
    register(client)
    r = client.get("/screen/board", headers=HX)
    assert r.status_code == 200
    assert "screen-grid" in r.text
    assert "app-shell" not in r.text
    assert "screen-widget" in r.text


def test_screen_is_isolated_per_user(client):
    user_a = register(client)
    save_config(
        client,
        [
            {
                "id": "a-notes",
                "type": "notes",
                "title": "A Secret Notes",
                "settings": {"text": "secret-a"},
            }
        ],
    )

    with TestClient(main.app) as second:
        user_b = register(second)
        assert user_b != user_a
        r = second.get("/screen")
        assert r.status_code == 200
        assert "A Secret Notes" not in r.text
        assert "secret-a" not in r.text
        assert "Session Notes" in r.text

    conn = main.get_db()
    try:
        assert conn.execute("SELECT COUNT(*) FROM dm_screens").fetchone()[0] == 2
    finally:
        conn.close()


def test_screen_reset_restores_defaults(client):
    username = register(client)
    save_config(
        client,
        [{"id": "custom", "type": "notes", "title": "Custom", "settings": {"text": "bye"}}],
    )
    r = client.post("/screen/reset")
    assert r.status_code == 200
    assert r.json()["ok"] is True

    row = screen_row(username)
    assert row is not None
    config = json.loads(row["config"])
    ids = [w["id"] for w in config["widgets"]]
    assert "custom" not in ids
    assert "default-notes" in ids


def test_screen_campaign_must_belong_to_user(client):
    user_a = register(client)
    r = client.post(
        "/campaigns",
        data={"name": "A Campaign", "world": "Greyhawk"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    conn = main.get_db()
    try:
        campaign_id = conn.execute(
            "SELECT id FROM campaigns WHERE name = 'A Campaign'"
        ).fetchone()["id"]
    finally:
        conn.close()

    with TestClient(main.app) as second:
        register(second)
        r = save_config(
            second,
            [
                {"type": "campaign", "settings": {"campaign_id": campaign_id}},
                {"type": "initiative", "settings": {"campaign_id": campaign_id}},
            ],
        )
        assert r.status_code == 200
        for widget in r.json()["config"]["widgets"]:
            assert widget["settings"]["campaign_id"] is None

    r = save_config(
        client,
        [
            {"type": "campaign", "settings": {"campaign_id": campaign_id}},
            {"type": "initiative", "settings": {"campaign_id": campaign_id}},
        ],
    )
    assert r.status_code == 200
    assert [w["settings"]["campaign_id"] for w in r.json()["config"]["widgets"]] == [
        campaign_id,
        campaign_id,
    ]


def test_screen_campaign_widget_renders_details(client):
    register(client)
    r = client.post(
        "/campaigns",
        data={
            "name": "Curse of Strahd",
            "world": "Barovia",
            "plot_threads": "Find the Sunsword",
        },
        follow_redirects=False,
    )
    assert r.status_code == 303
    conn = main.get_db()
    try:
        campaign_id = conn.execute(
            "SELECT id FROM campaigns WHERE name = 'Curse of Strahd'"
        ).fetchone()["id"]
    finally:
        conn.close()

    r = client.post(
        "/npcs",
        data={"name": "Ireena Kolyana", "campaign_id": campaign_id},
        follow_redirects=False,
    )
    assert r.status_code == 303
    r = client.post(
        "/sessions",
        data={
            "campaign_id": campaign_id,
            "title": "Into the Mists",
            "date": "2026-01-02",
        },
        follow_redirects=False,
    )
    assert r.status_code == 303

    r = save_config(
        client,
        [
            {
                "id": "camp",
                "type": "campaign",
                "title": "Campaign",
                "span": 1,
                "settings": {"campaign_id": campaign_id},
            }
        ],
    )
    assert r.status_code == 200

    r = client.get("/screen")
    assert r.status_code == 200
    for marker in (
        "Curse of Strahd",
        "Barovia",
        "Find the Sunsword",
        "Ireena Kolyana",
        "Into the Mists",
        f"/campaigns#campaign-{campaign_id}",
        f"/combat?campaign_id={campaign_id}",
    ):
        assert marker in r.text, marker


def test_screen_missing_reference_database(client, monkeypatch, tmp_path):
    register(client)
    monkeypatch.setattr(main, "REF_DB_PATH", tmp_path / "missing-5etools.db")

    r = client.get("/screen")
    assert r.status_code == 200
    assert "Reference data is not installed" in r.text

    r = client.get("/screen/board", headers=HX)
    assert r.status_code == 200
    assert "Reference data is not installed" in r.text


@pytest.mark.skipif(not main.REF_DB_PATH.exists(), reason="reference database not built")
def test_dm_ref_section_has_reference_page(client):
    conn = main.get_ref_db()
    try:
        row = conn.execute(
            """SELECT id FROM dm_ref_section
               WHERE source = 'DM Screen' AND name = 'Cover'"""
        ).fetchone()
    finally:
        conn.close()
    assert row is not None, "DM screen rules were not imported by the ETL"

    register(client)
    r = client.get(f"/reference/dm_ref_section/{row['id']}")
    assert r.status_code == 200
    assert "Cover" in r.text


@pytest.mark.skipif(not main.REF_DB_PATH.exists(), reason="reference database not built")
def test_screen_pinned_reference_metadata(client):
    register(client)
    r = save_config(
        client,
        [
            {
                "id": "pins",
                "type": "pinned_reference",
                "title": "Pinned",
                "span": 2,
                "settings": {
                    "items": [
                        {"entity_type": "monster", "entity_id": 1},
                        {"entity_type": "spell", "entity_id": 1},
                    ]
                },
            }
        ],
    )
    assert r.status_code == 200

    r = client.get("/screen")
    assert r.status_code == 200
    assert "screen-pin-list" in r.text
    assert "/reference/monster/1" in r.text
    assert "/reference/spell/1" in r.text
    assert "Monster" in r.text
    assert "Spell" in r.text
