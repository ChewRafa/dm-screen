"""HTMX fragment tests for the Phase 1 CRUD rework.

Verifies the new partials render (campaigns/npcs/sessions/maps), that HTMX
responses return bare fragments plus an HX-Trigger header with the toast, and
that the sidebar filter for NPCs works server-side.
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


HX = {"HX-Request": "true"}


def test_campaigns_page_renders_new_layout(client):
    register(client)
    r = client.get("/campaigns")
    assert r.status_code == 200
    for marker in ("campaign-sidebar", "campaign-detail", "New Campaign"):
        assert marker in r.text, marker


def test_campaign_panel_fragment_htmx(client):
    register(client)
    r = client.post("/campaigns", data={"name": "Curse of Strahd"}, follow_redirects=False)
    assert r.status_code == 303
    r = client.get("/campaigns")
    # find the created campaign id via the sidebar link
    import re
    m = re.search(r"/campaigns/panel/(\d+)", r.text)
    assert m, "campaign panel link not found"
    cid = int(m.group(1))

    fr = client.get(f"/campaigns/panel/{cid}", headers=HX)
    assert fr.status_code == 200
    assert "Curse of Strahd" in fr.text
    assert "app-shell" not in fr.text  # fragment, not full page
    assert fr.headers.get("HX-Trigger") is None  # no flash queued on GET


def test_campaign_create_htmx_returns_fragment_and_trigger(client):
    register(client)
    fr = client.post(
        "/campaigns",
        data={"name": "Eberron Rising"},
        headers=HX,
        follow_redirects=False,
    )
    assert fr.status_code == 200
    assert "Eberron Rising" in fr.text
    assert "data-active-id" in fr.text
    import json
    trigger = json.loads(fr.headers["HX-Trigger"])
    assert "refreshCampaigns" in trigger
    assert "dm:toast" in trigger


def test_campaign_delete_htmx_shows_deleted_fragment(client):
    register(client)
    client.post("/campaigns", data={"name": "Doomed One"}, follow_redirects=False)
    r = client.get("/campaigns")
    import re
    cid = int(re.search(r"/campaigns/panel/(\d+)", r.text).group(1))
    fr = client.post(f"/campaigns/{cid}/delete", headers=HX)
    assert fr.status_code == 200
    assert "Campaign deleted" in fr.text
    assert "All Campaigns" in fr.text


def test_npc_page_renders_new_layout(client):
    register(client)
    r = client.get("/npcs")
    assert r.status_code == 200
    for marker in ("npc-sidebar", "npc-detail", "Filter by Campaign"):
        assert marker in r.text, marker


def test_npc_sidebar_filter_by_campaign(client):
    register(client)
    client.post("/campaigns", data={"name": "Theros"}, follow_redirects=False)
    client.post("/npcs", data={"name": "Vedalken Sage", "campaign_id": "0"}, follow_redirects=False)
    r = client.get("/campaigns")
    import re
    cid = int(re.search(r"/campaigns/panel/(\d+)", r.text).group(1))

    # attach npc to campaign
    client.post("/npcs", data={"name": "Unbound One", "campaign_id": "0"}, follow_redirects=False)
    # find npc id
    nr = client.get("/npcs")
    npc_id = int(re.search(r"/npcs/panel/(\d+)", nr.text).group(1))
    client.post(f"/npcs/{npc_id}/update", data={"name": "Unbound One", "campaign_id": str(cid)}, follow_redirects=False)

    fr = client.get(f"/npcs/sidebar?campaign={cid}", headers=HX)
    assert fr.status_code == 200
    assert "Unbound One" in fr.text
    assert "Vedalken Sage" not in fr.text

    fr0 = client.get("/npcs/sidebar?campaign=0", headers=HX)
    assert "Vedalken Sage" in fr0.text
    assert "Unbound One" not in fr0.text


def test_npc_create_htmx_returns_panel(client):
    register(client)
    fr = client.post("/npcs", data={"name": "Mercy", "campaign_id": "0"}, headers=HX)
    assert fr.status_code == 200
    assert "Mercy" in fr.text
    assert "data-active-id" in fr.text


def test_sessions_page_and_create(client):
    register(client)
    client.post("/campaigns", data={"name": "Descent"}, follow_redirects=False)
    r = client.get("/campaigns")
    import re
    cid = int(re.search(r"/campaigns/panel/(\d+)", r.text).group(1))

    r = client.get("/sessions")
    assert r.status_code == 200
    assert "session-list" in r.text
    assert "New Session" in r.text

    fr = client.post(
        "/sessions",
        data={"campaign_id": str(cid), "title": "Arrival", "date": "2026-08-01", "notes": "shipwreck"},
        headers=HX,
    )
    assert fr.status_code == 200
    assert "Arrival" in fr.text
    import json
    trigger = json.loads(fr.headers["HX-Trigger"])
    assert "refreshSessions" in trigger
    assert "dm:toast" in trigger


def test_maps_page_renders_upload_form(client):
    register(client)
    client.post("/campaigns", data={"name": "Waterdeep"}, follow_redirects=False)
    r = client.get("/maps")
    assert r.status_code == 200
    for marker in ("maps-content", "Upload Map", "mapEdit"):
        assert marker in r.text, marker


def test_maps_content_fragment_htmx(client):
    register(client)
    client.post("/campaigns", data={"name": "Waterdeep"}, follow_redirects=False)
    r = client.get("/campaigns")
    import re
    cid = int(re.search(r"/campaigns/panel/(\d+)", r.text).group(1))

    fr = client.get(f"/maps?campaign_id={cid}", headers=HX)
    assert fr.status_code == 200
    assert "maps-content" in fr.text
    assert "Upload Map" in fr.text


def test_confirm_dialog_and_toast_markup_in_base(client):
    register(client)
    r = client.get("/campaigns")
    assert "confirmDialog" in r.text
    assert "modal-overlay" in r.text
    assert "toast-region" in r.text
