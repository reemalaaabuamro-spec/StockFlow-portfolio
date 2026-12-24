"""Passwords cannot be guessed at full speed, and emails cannot be sent without end (ADR 0021)."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.auth import limits
from app.db import engine
from app.main import app

EMAIL = "admin@noor.example.com"
RIGHT, WRONG = "test-pass-123", "wrong-pass-123"


def login(client, password=WRONG, email=EMAIL):
    return client.post("/auth/login", json={"email": email, "password": password})


def from_client(address):
    return TestClient(app, client=(address, 50000))


def windows_end():
    with engine.begin() as db:
        db.execute(text("UPDATE attempt_counts SET resets_at = now() - interval '1 second'"))


def test_the_eleventh_guess_is_refused_even_with_the_right_password(client, register):
    register("Noor", EMAIL)
    assert [login(client).status_code for _ in range(10)] == [401] * 10

    refused = login(client, RIGHT)

    assert refused.status_code == 429
    assert 0 < int(refused.headers["retry-after"]) <= 15 * 60
    assert "15 minutes" in refused.json()["detail"]
    windows_end()
    assert login(client, RIGHT).status_code == 200


def test_the_owner_can_still_sign_in_from_elsewhere_however_long_one_client_goes_on(client, register):
    register("Noor", EMAIL)
    for _ in range(120):  # past the limit of the address too, if refused tries counted for it
        login(client)
    assert login(from_client("10.0.0.9"), RIGHT).status_code == 200


def test_guesses_from_many_clients_are_limited_per_address(client, register, monkeypatch):
    register("Noor", EMAIL)
    monkeypatch.setattr(limits, "LOGINS_PER_ADDRESS", 5)
    assert [login(from_client(f"10.0.0.{i}")).status_code for i in range(6)] == [401] * 5 + [429]


def test_one_client_trying_many_addresses_is_limited(client, register, monkeypatch):
    register("Noor", EMAIL)
    monkeypatch.setattr(limits, "LOGINS_PER_CLIENT", 5)
    windows_end()
    assert [login(client, email=f"a{i}@x.example.com").status_code for i in range(3)] == [401] * 3
    assert login(client, RIGHT).status_code == 200  # gives back its own try, not the three before it
    assert [login(client, email=f"b{i}@x.example.com").status_code for i in range(3)] == [401, 401, 429]


def test_an_unknown_address_is_limited_the_same_way(client):
    answers = [login(client, email="nobody@x.example.com") for _ in range(11)]
    assert [a.status_code for a in answers] == [401] * 10 + [429]


def test_the_right_password_starts_the_count_again(client, register):
    register("Noor", EMAIL)
    for _ in range(3):
        assert [login(client).status_code for _ in range(9)] == [401] * 9
        assert login(client, RIGHT).status_code == 200


def test_guesses_sent_together_are_all_counted(client, register):
    register("Noor", EMAIL)
    with ThreadPoolExecutor(20) as pool:
        codes = list(pool.map(lambda _: login(client).status_code, range(20)))
    assert sorted(codes) == [401] * 10 + [429] * 10


@pytest.mark.parametrize("path, body", [
    ("/auth/register", lambda i: {"organization_name": "X", "name": "X", "email": f"a{i}@x.example.com", "password": RIGHT}),
    ("/auth/resend-confirmation", lambda i: {"email": f"a{i}@x.example.com"}),
    ("/auth/forgot-password", lambda i: {"email": f"a{i}@x.example.com"}),
])
def test_one_client_cannot_make_us_send_emails_without_end(client, monkeypatch, path, body):
    monkeypatch.setattr(limits, "MAILS_PER_CLIENT", 3)
    assert [client.post(path, json=body(i)).status_code for i in range(4)] == [202] * 3 + [429]
    assert from_client("10.0.0.9").post(path, json=body(9)).status_code == 202


def test_a_company_cannot_invite_without_end(client, register, monkeypatch):
    noor, quds = register("Noor", EMAIL), register("Quds", "admin@quds.example.com")
    monkeypatch.setattr(limits, "INVITATIONS_PER_COMPANY", 2)
    invite = lambda headers, i: client.post("/invitations", json={"email": f"a{i}@x.example.com", "role": "employee"}, headers=headers).status_code  # noqa: E731
    assert [invite(noor, i) for i in range(3)] == [201, 201, 429]
    assert invite(quds, 1) == 201


def test_ended_windows_are_thrown_away_and_no_address_is_stored(client, monkeypatch):
    login(client, email="old@x.example.com")
    windows_end()
    monkeypatch.setattr(limits.random, "random", lambda: 0.0)
    login(client, email="new@x.example.com")
    with engine.connect() as db:
        rows = db.scalars(text("SELECT CAST(a AS text) FROM attempt_counts a")).all()
    assert len(rows) == 3 and "example.com" not in "".join(rows)
