"""The one-address demo: the page at /, the API under /api (scripts/demo_server.py)."""

import pytest
from fastapi.testclient import TestClient

from app.auth import limits
from app.main import app
from scripts import demo_server

ORIGIN = "https://demo.example.com"
LOGIN = {"email": "admin@noor.example.com", "password": "wrong-pass-123"}


@pytest.fixture
def site(client, tmp_path, monkeypatch):  # client: it empties the database
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<div id=root>")
    monkeypatch.setattr(demo_server, "PAGE", tmp_path)
    monkeypatch.setenv("FRONTEND_ORIGIN", ORIGIN)
    return TestClient(demo_server.Site(app, demo_server.page()), base_url=ORIGIN)


def test_the_page_and_the_api_share_one_address(site):
    for path in ("/", "/orders/7"):  # a screen of the page, although the API has /orders too
        answer = site.get(path)
        assert answer.status_code == 200 and "id=root" in answer.text
        assert answer.headers["x-frame-options"] == "DENY"
        assert "default-src 'self'" in answer.headers["content-security-policy"]
    assert site.get("/assets/gone.js").status_code == 404
    assert site.get("/api/orders").status_code == 401
    assert site.get("/api/docs").text.count("/api/openapi.json")


def test_the_page_signs_in_with_a_cookie_on_the_same_address(site, register):
    register("Noor", LOGIN["email"])
    answer = site.post("/api/auth/login", json={**LOGIN, "password": "test-pass-123"}, headers={"Origin": ORIGIN})
    assert answer.status_code == 200 and "access_token" not in answer.text
    assert "Secure" in answer.headers["set-cookie"] and "HttpOnly" in answer.headers["set-cookie"]
    assert site.get("/api/me").json()["organization"]["name"] == "Noor"


def test_an_upload_keeps_its_larger_limit_under_the_prefix(site):
    body = {"file": ("p.csv", b"x" * (2 * 1024 * 1024))}
    assert site.post("/api/imports", files=body).status_code == 401  # not 413
    assert site.post("/api/orders", content=b"x" * (2 * 1024 * 1024)).status_code == 413


def test_on_render_a_visitor_is_the_address_cloudflare_names(site, monkeypatch):
    monkeypatch.setattr(limits, "LOGINS_PER_CLIENT", 1)
    guess = lambda i, **h: site.post("/api/auth/login", json={**LOGIN, "email": f"a{i}@x.example.com"}, headers=h).status_code  # noqa: E731
    monkeypatch.setenv("RENDER", "true")
    assert guess(1, **{"CF-Connecting-IP": "203.0.113.1"}) == 401
    assert guess(2, **{"CF-Connecting-IP": "203.0.113.1", "X-Forwarded-For": "1.2.3.4"}) == 429
    assert guess(3, **{"CF-Connecting-IP": "203.0.113.2"}) == 401
    monkeypatch.delenv("RENDER")  # elsewhere anyone could send that header
    assert guess(4, **{"CF-Connecting-IP": "203.0.113.3"}) == 401
    assert guess(5, **{"CF-Connecting-IP": "203.0.113.4"}) == 429


NEW = {"organization_name": "Mine", "name": "Me", "email": "me@x.example.com", "password": "test-pass-123"}


def test_without_a_mail_server_only_the_demo_lets_a_new_company_in_at_once(site, monkeypatch):
    monkeypatch.delenv("MAIL_BACKEND")
    monkeypatch.delenv("SMTP_HOST", raising=False)
    assert site.post("/api/auth/register", json=NEW).status_code == 503
    monkeypatch.setenv("DEMO_SKIP_CONFIRMATION", "true")
    answer = site.post("/api/auth/register", json=NEW)
    assert answer.status_code == 202 and answer.json()["confirmed"] is True
    login = {"email": NEW["email"], "password": NEW["password"]}
    assert site.post("/api/auth/login", json=login).status_code == 200
    assert site.post("/api/auth/register", json=NEW).status_code == 409  # nobody can take it over


def test_with_a_mail_server_the_demo_setting_does_nothing(site, monkeypatch):
    monkeypatch.setenv("DEMO_SKIP_CONFIRMATION", "true")
    assert site.post("/api/auth/register", json=NEW).json()["confirmed"] is False
    assert site.post("/api/auth/login", json={"email": NEW["email"], "password": NEW["password"]}).status_code == 403
