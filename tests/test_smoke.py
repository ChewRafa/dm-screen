"""Smoke tests for the DMScreen UI shell.

These verify every major route renders under the new app-shell layout and
that HTMX / toast plumbing is present. A throwaway SQLite file is used so the
real campaign database is never touched.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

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


def test_login_page_renders(client):
    r = client.get("/login")
    assert r.status_code == 200
    assert "DM Screen" in r.text


def test_unauthenticated_redirects_to_login(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


def test_home_renders_app_shell(client):
    register(client)
    r = client.get("/")
    assert r.status_code == 200
    for marker in ("app-shell", "nav-item", "toastState", "alpinejs", "htmx.org"):
        assert marker in r.text, marker


def test_section_pages_render(client):
    register(client)
    for url in ("/screen", "/campaigns", "/npcs", "/combat", "/sessions", "/maps", "/reference/search"):
        r = client.get(url)
        assert r.status_code == 200, url


def test_flash_message_becomes_toast_seed(client):
    register(client)
    r = client.post(
        "/campaigns",
        data={"name": "Tomb of Horrors", "world": "Greyhawk"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    r = client.get("/campaigns")
    assert "window.__FLASHES__" in r.text
    assert "Tomb of Horrors" in r.text


def test_reference_detail_renders(client):
    register(client)
    r = client.get("/reference/spell/1")
    assert r.status_code == 200, r.status_code


def test_htmx_detection_helper():
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [(b"hx-request", b"true")],
        "query_string": b"",
        "server": ("test", 80),
        "client": ("test", 123),
        "scheme": "http",
    }
    assert main.is_htmx(Request(scope)) is True
    plain = dict(scope)
    plain["headers"] = []
    assert main.is_htmx(Request(plain)) is False
