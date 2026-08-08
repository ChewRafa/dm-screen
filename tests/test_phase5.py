"""Phase 5 — Home dashboard, auth pages, and error page tests.

Verifies the dashboard renders the stat strip + recent lists on the themed
shell, that login/register use the themed auth card (no inline styles), that
auth redirects behave, and that error pages use the themed standalone template
without inline JS.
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
    username = "ph5_" + uuid.uuid4().hex[:8]
    r = client.post(
        "/register",
        data={"username": username, "password": "pwtest1234"},
        follow_redirects=False,
    )
    assert r.status_code == 303, r.status_code
    return username


def test_home_dashboard_renders(client):
    register(client)
    r = client.get("/")
    assert r.status_code == 200
    for marker in (
        "page-head",
        "dash-stats",
        "dash-stat",
        "Recent Campaigns",
        "Recent NPCs",
        "dash-actions",
        "app-shell",
    ):
        assert marker in r.text, marker


def test_home_requires_auth(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


def test_login_page_themed(client):
    r = client.get("/login")
    assert r.status_code == 200
    for marker in ("auth-page", "auth-card", "auth-brand", 'id="theme-toggle"', "/static/app.js"):
        assert marker in r.text, marker
    assert "max-width: 400px" not in r.text


def test_login_error_shows_alert(client):
    r = client.post(
        "/login",
        data={"username": "ghost", "password": "wrong"},
        follow_redirects=False,
    )
    assert r.status_code == 200
    assert "auth-error" in r.text
    assert "Invalid username or password" in r.text


def test_login_success_redirects_home(client):
    username = register(client)
    client.get("/logout", follow_redirects=False)
    r = client.post(
        "/login",
        data={"username": username, "password": "pwtest1234"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers["location"] == "/"
    r = client.get("/")
    assert r.status_code == 200
    assert username in r.text


def test_authed_user_redirected_away_from_login(client):
    register(client)
    r = client.get("/login", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/"


def test_register_page_themed(client):
    r = client.get("/register")
    assert r.status_code == 200
    for marker in ("auth-page", "auth-card", "auth-brand"):
        assert marker in r.text, marker


def test_register_validation_error(client):
    r = client.post(
        "/register",
        data={"username": "ab", "password": "123"},
        follow_redirects=False,
    )
    assert r.status_code == 200
    assert "auth-error" in r.text


def test_register_duplicate_username(client):
    username = register(client)
    client.get("/logout", follow_redirects=False)
    r = client.post(
        "/register",
        data={"username": username, "password": "pwtest1234"},
        follow_redirects=False,
    )
    assert r.status_code == 200
    assert "auth-error" in r.text
    assert "already exists" in r.text


def test_error_page_uses_themed_template(client):
    r = client.get("/this-route-does-not-exist")
    assert r.status_code == 404
    for marker in ("error-page", "error-card", "error-code", "404", 'id="theme-toggle"', "/static/app.js"):
        assert marker in r.text, marker
    assert "onclick=" not in r.text
    assert "javascript:history" not in r.text
    assert "go-back" in r.text
