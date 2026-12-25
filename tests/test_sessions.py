"""Logging out ends the token itself, here or everywhere (ADR 0025)."""

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db import engine
from app.main import app

EMAIL = "admin@noor.example.com"
PAGE = {"Origin": "http://127.0.0.1:5173"}


def login(client, email=EMAIL, headers=None):
    return client.post("/auth/login", json={"email": email, "password": "test-pass-123"}, headers=headers or {})


def token(client, email=EMAIL):
    return {"Authorization": f"Bearer {login(client, email).json()['access_token']}"}


def test_a_copy_of_the_cookie_stops_working_after_logout(client, register):
    register("Noor", EMAIL)
    other = token(client)
    with TestClient(app) as browser:
        login(browser, headers=PAGE)
        copy = {"Authorization": f"Bearer {browser.cookies['stockflow_session']}"}
        assert client.get("/me", headers=copy).status_code == 200
        assert browser.post("/auth/logout", headers=PAGE).status_code == 204
    assert client.get("/me", headers=copy).status_code == 401
    assert client.get("/me", headers=other).status_code == 200  # this one only


def test_a_program_ends_its_token_and_may_say_so_twice(client, register):
    register("Noor", EMAIL)
    mine = token(client)
    assert [client.post("/auth/logout", headers=mine).status_code for _ in range(2)] == [204, 204]
    assert client.get("/me", headers=mine).status_code == 401
    assert client.post("/auth/logout", headers={"Authorization": "Bearer not.a.token"}).status_code == 204


def test_ended_tokens_are_forgotten_once_they_have_expired(client, register):
    register("Noor", EMAIL)
    client.post("/auth/logout", headers=token(client))
    with engine.begin() as db:
        db.execute(text("UPDATE ended_tokens SET expires_at = now() - interval '1 second'"))
    client.post("/auth/logout", headers=token(client))
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM ended_tokens")) == 1


def test_log_out_everywhere_ends_every_session_of_this_person_only(client, register):
    first, other = register("Noor", EMAIL), register("Quds", "admin@quds.example.com")
    second = token(client)
    assert client.post("/auth/logout-everywhere", headers=second).status_code == 204
    assert [client.get("/me", headers=h).status_code for h in (first, second, other)] == [401, 401, 200]
    assert client.get("/me", headers=token(client)).status_code == 200


def test_log_out_everywhere_covers_every_company_of_the_person(client, register):
    first = register("Noor", EMAIL)
    company = client.post("/companies", json={"name": "Second"}, headers=first).json()["id"]
    switched = client.post("/auth/switch", json={"company_id": company}, headers=first).json()["access_token"]
    second = {"Authorization": f"Bearer {switched}"}
    assert client.post("/auth/logout-everywhere", headers=second).status_code == 204
    assert [client.get("/me", headers=h).status_code for h in (first, second)] == [401, 401]
