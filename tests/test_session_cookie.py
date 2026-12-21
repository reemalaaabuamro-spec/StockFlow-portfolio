"""The browser's session: an HttpOnly cookie, guarded against other pages and other tabs (ADR 0019).
Programs keep the Bearer token. Every browser here is its own TestClient: its cookie jar is that browser's."""

from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient
from helpers import setup_shop, with_key

from app.auth.security import SECRET_KEY, SESSION_COOKIE
from app.main import app

ORIGIN = "http://127.0.0.1:5173"
PASSWORD = "test-pass-123"  # the register fixture's


@pytest.fixture
def browser(client):
    """A browser on our page: it sends our Origin with every request, as a real one does with a POST."""
    with TestClient(app, headers={"Origin": ORIGIN}) as browser:
        yield browser


def sign_in(browser, email):
    response = browser.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return response


def as_user(browser):
    """The header our page sends with every request: the account it shows."""
    return {"X-Expected-User": str(browser.get("/me").json()["id"])}


def set_cookie_header(response) -> str:
    [header] = [v for k, v in response.headers.multi_items() if k == "set-cookie"]
    return header.lower()


def test_our_page_gets_an_httponly_cookie_and_no_token(client, register, browser):
    register("Noor", "admin@noor.example.com")
    response = sign_in(browser, "admin@noor.example.com")

    assert response.json() == {"token_type": "cookie"}  # nothing a script could carry away
    header = set_cookie_header(response)
    assert header.startswith(f"{SESSION_COOKIE}=")
    for part in ("httponly", "samesite=strict", "path=/", "max-age=3600"):
        assert part in header, part
    assert "secure" not in header  # the page is on http here; see the https test
    assert "domain=" not in header  # for this host only


def test_a_program_still_gets_a_token_and_no_cookie(client, register):
    register("Noor", "admin@noor.example.com")
    response = client.post("/auth/login", json={"email": "admin@noor.example.com", "password": PASSWORD})
    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer" and response.json()["access_token"]
    assert "set-cookie" not in response.headers


@pytest.mark.parametrize("origin", ["http://evil.example.com", "http://127.0.0.1:9999", "http://localhost:5173", "null"])
def test_a_sign_in_from_another_page_is_refused(client, register, origin):
    """Also on the same host and another port: same site, so SameSite would let it through. Login CSRF."""
    register("Noor", "admin@noor.example.com")
    response = client.post("/auth/login", json={"email": "admin@noor.example.com", "password": PASSWORD},
                           headers={"Origin": origin})
    assert response.status_code == 403
    assert "set-cookie" not in response.headers


def test_the_apis_own_docs_page_gets_a_token_to_paste_into_authorize(client, register):
    """/docs is served by the API: its requests are same-origin (here the test client's host)."""
    register("Noor", "admin@noor.example.com")
    response = client.post("/auth/login", json={"email": "admin@noor.example.com", "password": PASSWORD},
                           headers={"Origin": "http://testserver"})
    assert response.status_code == 200 and response.json()["token_type"] == "bearer"
    assert "set-cookie" not in response.headers


def test_the_cookie_is_secure_when_the_page_is_on_https(client, register, monkeypatch):
    monkeypatch.setenv("FRONTEND_ORIGIN", "https://stockflow.example.com")
    register("Noor", "admin@noor.example.com")
    response = client.post("/auth/login", json={"email": "admin@noor.example.com", "password": PASSWORD},
                           headers={"Origin": "https://stockflow.example.com"})
    assert response.status_code == 200
    assert "; secure" in set_cookie_header(response)


def test_the_cookie_signs_the_page_in_and_me_says_whose_it_is(client, register, browser):
    admin = register("Noor", "admin@noor.example.com")
    sign_in(browser, "admin@noor.example.com")
    me = browser.get("/me")  # no X-Expected-User: this is how the page learns whose the cookie is
    assert me.status_code == 200
    assert me.json()["id"] == client.get("/me", headers=admin).json()["id"]
    assert browser.get("/dashboard", headers=as_user(browser)).status_code == 200


def test_without_a_cookie_or_token_nothing_is_open(browser):
    assert browser.get("/me").status_code == 401
    assert browser.get("/dashboard", headers={"X-Expected-User": "1"}).status_code == 401


def test_a_tab_showing_another_account_is_stopped(client, register, browser):
    """One cookie for every tab. A tab that still shows Noor after another tab signed in as Quds must not act as
    Quds: creating something has no id that tenant isolation could refuse, so it would land in Quds."""
    register("Noor", "admin@noor.example.com")
    register("Quds", "admin@quds.example.com")
    sign_in(browser, "admin@noor.example.com")
    noor_tab = as_user(browser)
    sign_in(browser, "admin@quds.example.com")  # another tab, same browser

    created = browser.post("/warehouses", json={"name": "Meant for Noor"}, headers=noor_tab)
    assert created.status_code == 409
    assert browser.get("/warehouses", headers=noor_tab).status_code == 409  # nor read Quds under Noor's name
    assert browser.get("/warehouses", headers=as_user(browser)).json() == []  # nothing was made in Quds


def test_a_cookie_request_must_say_which_account_it_expects(client, register, browser):
    register("Noor", "admin@noor.example.com")
    sign_in(browser, "admin@noor.example.com")
    assert browser.get("/dashboard").status_code == 400
    assert browser.get("/dashboard", headers={"X-Expected-User": "not-a-number"}).status_code == 409


@pytest.mark.parametrize("origin", [None, "http://evil.example.com", "http://127.0.0.1:8000"])
def test_a_change_with_the_cookie_from_another_page_is_refused_and_changes_nothing(client, register, browser, origin):
    """CSRF: the browser would send the cookie with a form another page posts to us."""
    register("Noor", "admin@noor.example.com")
    sign_in(browser, "admin@noor.example.com")
    expected = as_user(browser)
    headers = {**expected, "Origin": origin} if origin else expected
    if origin is None:
        browser.headers.pop("Origin")
    response = browser.post("/warehouses", json={"name": "Forged"}, headers=headers)
    assert response.status_code == 403
    browser.headers["Origin"] = ORIGIN
    assert browser.get("/warehouses", headers=expected).json() == []


def test_a_change_from_our_page_works(client, register, browser):
    register("Noor", "admin@noor.example.com")
    sign_in(browser, "admin@noor.example.com")
    response = browser.post("/warehouses", json={"name": "Main"}, headers=as_user(browser))
    assert response.status_code == 201, response.text


def test_a_cookie_and_a_token_together_are_refused(client, register, browser):
    admin = register("Noor", "admin@noor.example.com")
    sign_in(browser, "admin@noor.example.com")
    assert browser.get("/me", headers=admin).status_code == 400


def test_an_expired_cookie_is_refused(client, register, browser):
    admin = register("Noor", "admin@noor.example.com")
    me = client.get("/me", headers=admin).json()
    old = jwt.encode({"sub": str(me["id"]), "org": me["organization"]["id"],
                      "exp": datetime.now(timezone.utc) - timedelta(seconds=1)}, SECRET_KEY, algorithm="HS256")
    browser.cookies.set(SESSION_COOKIE, old)
    assert browser.get("/me").status_code == 401


def test_logout_removes_the_cookie(client, register, browser):
    register("Noor", "admin@noor.example.com")
    sign_in(browser, "admin@noor.example.com")
    response = browser.post("/auth/logout")
    assert response.status_code == 204
    header = set_cookie_header(response)
    assert header.startswith(f'{SESSION_COOKIE}=""') and "max-age=0" in header
    assert browser.get("/me").status_code == 401


def test_logout_from_another_page_is_refused(client, register, browser):
    register("Noor", "admin@noor.example.com")
    sign_in(browser, "admin@noor.example.com")
    assert browser.post("/auth/logout", headers={"Origin": "http://evil.example.com"}).status_code == 403
    assert browser.get("/me").status_code == 200


def test_accepting_an_invitation_from_our_page_signs_in_with_the_cookie(client, register, browser):
    admin = register("Noor", "admin@noor.example.com")
    code = client.post("/invitations", json={"email": "sami@noor.example.com", "role": "employee"}, headers=admin).json()["code"]
    body = {"code": code, "name": "Sami", "email": "sami@noor.example.com", "password": PASSWORD}

    # From another page: refused before the invitation is used, so it is still open afterwards.
    assert client.post("/invitations/accept", json=body, headers={"Origin": "http://evil.example.com"}).status_code == 403
    accepted = browser.post("/invitations/accept", json=body)
    assert accepted.status_code == 201, accepted.text
    assert accepted.json() == {"token_type": "cookie"}
    assert browser.get("/me").json()["email"] == "sami@noor.example.com"


def test_a_cookie_of_one_company_finds_nothing_of_another(client, register, browser):
    noor = register("Noor", "admin@noor.example.com")
    register("Quds", "admin@quds.example.com")
    warehouse, products = setup_shop(client, noor, {"Noor-1": 5})
    order = client.post("/orders", json={"warehouse_id": warehouse, "payment_token": "tok_ok",
                                         "items": [{"product_id": products["Noor-1"], "quantity": 1}]}, headers=with_key(noor))
    assert order.status_code == 201
    sign_in(browser, "admin@quds.example.com")
    assert browser.get(f"/orders/{order.json()['id']}", headers=as_user(browser)).status_code == 404


def test_the_page_may_send_its_cookie_and_the_account_header(client):
    allowed = client.options("/warehouses", headers={
        "Origin": ORIGIN, "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type,x-expected-user",
    })
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == ORIGIN  # one origin, never *
    assert allowed.headers["access-control-allow-credentials"] == "true"
    refused = client.options("/warehouses", headers={
        "Origin": "http://evil.example.com", "Access-Control-Request-Method": "POST",
    })
    # Starlette still says allow-credentials here; what refuses is the missing allow-origin: without it a browser
    # neither sends the real request nor lets the page read anything.
    assert refused.status_code == 400 and "access-control-allow-origin" not in refused.headers
