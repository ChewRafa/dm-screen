"""Phase 3 — Reference data page tests.

Verifies the reference search + detail pages render on the themed shell with
the tokens/ref-* classes, that the breadcrumbs no longer use inline JS, and
that the campaigns/NPC search results page is themed.
"""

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
    username = "ui_" + uuid.uuid4().hex[:8]
    r = client.post(
        "/register",
        data={"username": username, "password": "pwtest1234"},
        follow_redirects=False,
    )
    assert r.status_code == 303, r.status_code
    return username


def test_reference_search_page_markers(client):
    register(client)
    r = client.get("/reference/search")
    assert r.status_code == 200
    for marker in ("page-head", "ref-search-form", "ref-search-chips", "chip-active"):
        assert marker in r.text, marker
    assert "app-shell" in r.text


def test_reference_search_returns_results(client):
    register(client)
    r = client.get("/reference/search?q=mage&type=spell")
    assert r.status_code == 200
    assert "ref-search-list" in r.text
    assert "result" in r.text.lower()


@pytest.mark.parametrize("entity_type,template", [
    ("spell", "ref-spellcard"),
    ("monster", "ref-statblock"),
    ("item", "ref-itemcard"),
    ("class_entry", "ref-card"),
    ("race", "ref-card"),
    ("feat", "ref-card"),
    ("background", "ref-card"),
    ("object_entry", "ref-statblock"),
])
def test_reference_detail_pages_render(client, entity_type, template):
    register(client)
    r = client.get(f"/reference/{entity_type}/1")
    assert r.status_code == 200, r.status_code
    for marker in ("ref-backnav", "ref-source-badge", template):
        assert marker in r.text, (marker, entity_type)
    assert "history.back()" not in r.text
    assert "app-shell" in r.text


def test_object_entry_renders_statblock_and_actions(client):
    register(client)
    r = client.get("/reference/object_entry/2")
    assert r.status_code == 200, r.status_code
    for marker in ("ref-statblock", "ref-abilities", "Actions"):
        assert marker in r.text, marker
    assert "actionEntries" in r.text
    assert "<pre class=\"ref-raw\">" in r.text


def test_search_page_themed(client):
    register(client)
    client.post("/campaigns", data={"name": "Ravenloft", "world": "Domains of Dread"}, follow_redirects=False)
    client.post("/npcs", data={"name": "Strahd", "campaign_id": "0"}, follow_redirects=False)

    r = client.get("/search?q=Strahd")
    assert r.status_code == 200
    for marker in ("page-head", "ref-search-list", "search-dropdown-badge"):
        assert marker in r.text, marker

    r = client.get("/search?q=zzzzz-nonexistent")
    assert r.status_code == 200
    assert "ref-search-empty" in r.text
