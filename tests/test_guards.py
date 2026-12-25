"""The limit on all requests, trying an email again, and what PostgreSQL's errors quote."""

import smtplib

import pytest
from fastapi.testclient import TestClient

from app import guards, mail
from app.logsafe import redact
from app.main import app

MESSAGE = mail.Message("a@x.example.com", "s", "b")


def test_one_client_cannot_keep_the_api_busy(client, monkeypatch):
    clock = [6_000_000.0]
    monkeypatch.setattr(guards.time, "time", lambda: clock[0])
    monkeypatch.setenv("REQUESTS_PER_MINUTE", "3")
    assert [client.get("/orders").status_code for _ in range(5)] == [401, 401, 401, 429, 429]
    refused = client.get("/orders", headers={"Origin": "http://127.0.0.1:5173"})
    assert 0 < int(refused.headers["retry-after"]) <= 60
    assert refused.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"  # the page can read it
    assert TestClient(app, client=("10.0.0.9", 1)).get("/orders").status_code == 401
    assert client.get("/ready").status_code == 200  # the host's health check
    assert client.post("/webhooks/payments", json={}).status_code != 429  # signed, and may come in bursts
    clock[0] += 60
    assert client.get("/orders").status_code == 401


@pytest.fixture
def tries(monkeypatch):
    """Sending fails as told, one error per try; returns the waits."""
    monkeypatch.setattr(mail.time, "sleep", lambda seconds: waits.append(seconds))
    waits, errors, calls = [], [], []

    def send(message):
        calls.append(message)
        if errors:
            raise errors.pop(0)

    monkeypatch.setattr(mail, "send", send)
    return errors, calls, waits


def test_an_email_is_tried_again_when_the_server_does_not_answer(tries, caplog):
    errors, calls, waits = tries
    errors += [ConnectionRefusedError(), smtplib.SMTPDataError(451, b"later")]
    mail.send_safely(MESSAGE)
    assert len(calls) == 3 and waits == [2, 10] and not caplog.records


def test_it_gives_up_after_the_third_try_and_logs_no_content(tries, caplog):
    errors, calls, _ = tries
    errors += [TimeoutError("a@x.example.com")] * 5
    mail.send_safely(MESSAGE)
    assert len(calls) == 3 and "TimeoutError" in caplog.text and "example.com" not in caplog.text


@pytest.mark.parametrize("error", [
    smtplib.SMTPAuthenticationError(535, b"no"), smtplib.SMTPRecipientsRefused({"a": (550, b"no")}), ValueError()])
def test_what_will_not_pass_is_not_tried_again(tries, error):
    errors, calls, _ = tries
    errors.append(error)
    mail.send_safely(MESSAGE)
    assert len(calls) == 1


def test_the_row_postgresql_quotes_is_masked():
    error = ('duplicate key value violates unique constraint "users_email_key"\nDETAIL:  Key (email)=(sami@x.example.com)'
             " already\nexists, sami@x.example.com.\nHINT:  none\n[SQL: INSERT]")
    safe = redact(error)
    assert "sami" not in safe and "users_email_key" in safe and "HINT:  none\n[SQL: INSERT]" in safe
    assert "sami" not in redact("x\nDETAIL:  Failing row contains (1, sami).")
