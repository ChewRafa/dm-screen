"""Phase 4 — Map view + VTT page tests.

Verifies the map view and player VTT render on the themed shell (body.no-sidebar,
map-page/vtt-page classes), that the token sidebar is present, and that the map
tooling no longer relies on inline JS handlers. The map pages carry no inline
styles for the map container/grid/token layers (those moved to CSS).
"""

import os
import uuid

import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setattr(main, "DB_PATH", str(db_file))
    main.init_db()
    with TestClient(main.app) as c:
        yield c


def register(client) -> str:
    username = "map_" + uuid.uuid4().hex[:8]
    r = client.post(
        "/register",
        data={"username": username, "password": "pwtest1234"},
        follow_redirects=False,
    )
    assert r.status_code == 303, r.status_code
    return username


def make_map(client) -> int:
    register(client)
    client.post(
        "/campaigns",
        data={"name": "Ravenloft", "world": "Domains of Dread"},
        follow_redirects=False,
    )
    conn = main.get_db()
    camp = conn.execute("SELECT id FROM campaigns ORDER BY id DESC LIMIT 1").fetchone()
    conn.execute(
        "INSERT INTO maps (campaign_id, name, image_path, grid_size, width, height) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (camp["id"], "Castle Cellars", "static/uploads/none.png", 50, 800, 600),
    )
    conn.commit()
    row = conn.execute("SELECT id FROM maps ORDER BY id DESC LIMIT 1").fetchone()
    conn.close()
    return row["id"]


def test_map_view_renders(client):
    register(client)
    map_id = make_map(client)

    r = client.get(f"/maps/{map_id}")
    assert r.status_code == 200
    for marker in (
        "map-page",
        "map-main",
        "map-toolbar",
        "map-container",
        "map-image",
        "map-grid",
        "tokens-layer",
        "map-sidebar",
        "npc-list",
        "map-token-list",
        "token-edit-modal",
        "/static/map.js",
        'id="theme-toggle"',
    ):
        assert marker in r.text, marker
    assert "app-shell" in r.text
    assert "history.back()" not in r.text


def test_map_view_no_inline_js_or_container_styles(client):
    register(client)
    map_id = make_map(client)

    r = client.get(f"/maps/{map_id}")
    assert r.status_code == 200
    assert "onclick=" not in r.text
    assert "onload=" not in r.text
    assert 'style="position:relative' not in r.text
    assert 'style="display:block;max-width:100%' not in r.text


def test_map_view_requires_auth(client):
    map_id = make_map(client)
    client.get("/logout", follow_redirects=False)

    r = client.get(f"/maps/{map_id}", follow_redirects=False)
    assert r.status_code == 303


def test_vtt_view_renders_public(client):
    map_id = make_map(client)

    r = client.get(f"/maps/{map_id}/vtt")
    assert r.status_code == 200
    for marker in ("vtt-page", "map-toolbar", "map-container", "tokens-layer", "/static/map.js", 'id="theme-toggle"'):
        assert marker in r.text, marker
    assert "Player View" in r.text
    assert "onclick=" not in r.text


def test_map_js_is_theme_aware():
    path = os.path.join(os.path.dirname(main.__file__), "static", "map.js")
    with open(path, encoding="utf-8") as f:
        src = f.read()
    assert "cssVar('--c-grid')" in src
    assert "cssVar('--c-gold')" in src
    assert "dm:themechange" in src


def test_map_grid_token_is_theme_scoped():
    path = os.path.join(os.path.dirname(main.__file__), "static", "css", "tokens.css")
    with open(path, encoding="utf-8") as f:
        src = f.read()
    assert src.count("--c-grid:") == 3
    assert ":root[data-theme=\"dark\"]" in src
    assert ":root[data-theme=\"light\"]" in src
    for theme in ("dark", "light"):
        block = src.split(f':root[data-theme="{theme}"]')[1].split("}")[0]
        assert "--c-grid:" in block


def test_light_theme_remaps_app_palette():
    path = os.path.join(os.path.dirname(main.__file__), "static", "css", "tokens.css")
    with open(path, encoding="utf-8") as f:
        src = f.read()
    light = src.split(':root[data-theme="light"]')[1].split("}")[0]
    for token in (
        "--c-bg-surface:",
        "--c-bg-raised:",
        "--c-border:",
        "--c-border-strong:",
        "--c-text:",
        "--c-text-muted:",
        "--c-gold:",
        "--c-gold-hover:",
        "--c-blood:",
        "--c-green:",
    ):
        assert token in light, token
    assert "var(--c-l-" in light
