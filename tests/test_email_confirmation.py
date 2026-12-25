"""A new account cannot sign in until its owner has opened the link sent to the address."""

import asyncio
import logging

import httpx
import pytest
from conftest import code_in
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import mail
from app.db import engine
from app.main import app

PASSWORD = "test-pass-123"
EMAIL = "boss@acme.example.com"


def sign_up(client, email=EMAIL, name="Acme", password=PASSWORD):
    return client.post("/auth/register", json={"organization_name": name, "name": "Reem", "email": email, "password": password})


def login(client, email=EMAIL, password=PASSWORD):
    return client.post("/auth/login", json={"email": email, "password": password})


def confirm(client, code, password=PASSWORD):
    return client.post("/auth/confirm", json={"code": code, "password": password})


def mails_to(mailbox, email=EMAIL):
    return [m for m in mailbox if m.to == email]


def sql(query, **params):
    with Session(engine) as db:
        rows = db.execute(text(query), params)
        result = rows.all() if rows.returns_rows else None
        db.commit()
        return result


def count(table):
    return sql(f"SELECT count(*) FROM {table}")[0][0]


def let_a_minute_pass(email=EMAIL):
    sql("UPDATE users SET confirm_sent_at = now() - interval '2 minutes' WHERE email = :e", e=email)


def test_registering_makes_an_account_that_cannot_sign_in_yet(client, mailbox):
    response = sign_up(client)

    assert response.status_code == 202 and "access_token" not in response.text
    assert login(client).status_code == 403
    [message] = mails_to(mailbox)
    assert message.body.count("http://127.0.0.1:5173/confirm#code=") == 1
    row = sql("SELECT confirmed_at, confirm_code_hash, confirm_expires_at - confirm_sent_at, CAST(u AS text)"
              " FROM users u WHERE email = :e", e=EMAIL)[0]
    assert row[0] is None
    assert row[2].total_seconds() == 24 * 3600
    assert code_in(message) not in row[3]  # only the hash is stored
    assert len(row[1]) == 64


def test_opening_the_link_lets_the_owner_in(client, register):
    headers = register("Acme", EMAIL)
    me = client.get("/me", headers=headers).json()
    assert (me["email"], me["role"], me["organization"]["name"]) == (EMAIL, "admin", "Acme")


def test_a_wrong_password_says_nothing_about_the_account(client):
    sign_up(client)
    unconfirmed = login(client, password="wrong-pass-1")
    unknown = login(client, email="nobody@acme.example.com", password="wrong-pass-1")
    assert (unconfirmed.status_code, unconfirmed.json()) == (unknown.status_code, unknown.json()) == (401, unknown.json())


def test_a_code_works_once_and_only_while_valid(client, mailbox):
    sign_up(client)
    code = code_in(mailbox[0])

    assert confirm(client, "x" * 43).status_code == 404

    sql("UPDATE users SET confirm_expires_at = now() - interval '1 second' WHERE email = :e", e=EMAIL)
    expired = confirm(client, code)
    assert expired.status_code == 404 and login(client).status_code == 403

    sql("UPDATE users SET confirm_expires_at = now() + interval '1 hour' WHERE email = :e", e=EMAIL)
    assert confirm(client, code).status_code == 204
    again = confirm(client, code)
    assert again.status_code == 404 and again.json() == expired.json()  # used, expired and made up look the same
    assert login(client).status_code == 200


def test_ten_confirms_at_once_confirm_once(client, mailbox):
    sign_up(client)
    body = {"code": code_in(mailbox[0]), "password": PASSWORD}
    blocked = text(
        "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )

    async def burst(holder):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            posts = [asyncio.create_task(http.post("/auth/confirm", json=body)) for _ in range(10)]
            # The test holds the user's row until all ten wait at it, so they truly overlap.
            queued = 0
            for _ in range(600):
                await asyncio.sleep(0.05)
                with engine.connect() as watcher:
                    queued = watcher.scalar(blocked)
                if queued == 10:
                    break
            holder.rollback()
            return queued, await asyncio.gather(*posts)

    with engine.connect() as holder:
        holder.execute(text("SELECT id FROM users FOR UPDATE"))
        queued, responses = asyncio.run(burst(holder))

    assert queued == 10
    assert sorted(r.status_code for r in responses) == [204] + [404] * 9
    assert login(client).status_code == 200


def test_resend_sends_a_new_code_at_most_once_a_minute(client, mailbox):
    sign_up(client)
    first = code_in(mailbox[0])
    ask = lambda: client.post("/auth/resend-confirmation", json={"email": EMAIL})  # noqa: E731

    assert ask().status_code == 202 and len(mails_to(mailbox)) == 1  # a moment ago: nothing new

    let_a_minute_pass()
    assert ask().status_code == 202 and len(mails_to(mailbox)) == 2
    assert ask().status_code == 202 and len(mails_to(mailbox)) == 2  # and not again at once
    assert confirm(client, first).status_code == 404  # the new code replaced the old
    assert confirm(client, code_in(mailbox[1])).status_code == 204


def test_resend_gives_the_same_answer_for_every_address(client, register, mailbox):
    register("Done", "done@acme.example.com")
    sign_up(client)
    let_a_minute_pass()
    mailbox.clear()

    answers = [
        client.post("/auth/resend-confirmation", json={"email": email})
        for email in (EMAIL, "done@acme.example.com", "nobody@acme.example.com")
    ]

    assert {(a.status_code, a.text) for a in answers} == {(202, answers[0].text)}
    assert [m.to for m in mailbox] == [EMAIL]  # only the one that was waiting got mail


def test_registering_again_replaces_an_account_nobody_confirmed(client, mailbox):
    sign_up(client, name="First", password="first-pass-123")
    old_code = code_in(mailbox[0])
    let_a_minute_pass()

    assert sign_up(client, name="Second", password="second-pass-123").status_code == 202

    assert len(mails_to(mailbox)) == 2
    assert confirm(client, old_code).status_code == 404
    assert login(client, password="first-pass-123").status_code == 401
    assert login(client, password="second-pass-123").status_code == 403  # the right password, not confirmed yet
    assert (count("users"), count("organizations"), count("memberships")) == (1, 1, 1)
    assert sql("SELECT name FROM organizations") == [("Second",)]
    assert confirm(client, code_in(mailbox[1]), "second-pass-123").status_code == 204
    assert login(client, password="second-pass-123").status_code == 200


def test_the_owner_cannot_switch_on_an_account_with_a_strangers_password(client, mailbox):
    sign_up(client, password="owner-pass-123")
    let_a_minute_pass()
    sign_up(client, name="Evil", password="stranger-pass-1")  # replaces it, and the link goes to the owner
    code = code_in(mailbox[1])

    assert confirm(client, code, "owner-pass-123").status_code == 401
    assert client.post("/auth/confirm", json={"code": code}).status_code == 422
    assert login(client, password="stranger-pass-1").status_code == 403  # still not confirmed

    let_a_minute_pass()
    sign_up(client, password="owner-pass-123")  # the owner takes the address back
    assert confirm(client, code_in(mailbox[2]), "owner-pass-123").status_code == 204
    assert login(client, password="owner-pass-123").status_code == 200


def test_a_wrong_password_does_not_use_the_code_up(client, mailbox):
    sign_up(client)
    code = code_in(mailbox[0])
    assert confirm(client, code, "wrong-pass-123").status_code == 401
    assert confirm(client, code).status_code == 204


def test_registering_again_within_a_minute_changes_nothing(client, mailbox):
    sign_up(client, name="First", password="first-pass-123")

    again = sign_up(client, name="Second", password="second-pass-123")

    assert again.status_code == 202
    assert len(mails_to(mailbox)) == 1
    assert sql("SELECT name FROM organizations") == [("First",)]


def test_a_confirmed_address_cannot_be_registered_again(client, register, mailbox):
    register("Acme", EMAIL)
    before = (count("users"), count("organizations"))
    mailbox.clear()
    sql("UPDATE users SET confirm_sent_at = now() - interval '2 minutes'")

    known = [sign_up(client, name="Other", password="other-pass-123") for _ in range(2)]
    new = client.post("/auth/register", json={
        "organization_name": "New", "name": "New", "email": "new@x.example.com", "password": "other-pass-123"})

    # The same answer as for a new address, and only the owner learns of it, once a minute.
    assert {(a.status_code, a.text) for a in known} == {(new.status_code, new.text)} == {(202, new.text)}
    [message] = mails_to(mailbox)
    assert "already" in message.subject and "code=" not in message.body
    assert (count("users"), count("organizations")) == (before[0] + 1, before[1] + 1)  # the new one only
    assert login(client).status_code == 200


def test_accounts_nobody_confirmed_are_thrown_away_after_a_while(client, register):
    register("Acme", "kept@acme.example.com")
    for i, expired in enumerate(("8 days", "6 days")):
        client.post("/auth/register", json={
            "organization_name": f"Old {i}", "name": "X", "email": f"old{i}@x.example.com", "password": "other-pass-123"})
        sql(f"UPDATE users SET confirm_expires_at = now() - interval '{expired}' WHERE email = 'old{i}@x.example.com'")
    sql("UPDATE users SET confirm_expires_at = now() - interval '1 year' WHERE confirmed_at IS NOT NULL")

    sign_up(client)

    assert {e for (e,) in sql("SELECT email FROM users")} == {"kept@acme.example.com", "old1@x.example.com", EMAIL}
    assert ("Old 0",) not in sql("SELECT name FROM organizations")


def test_without_a_mail_server_nothing_is_created_and_nobody_is_confirmed(client, monkeypatch):
    monkeypatch.delenv("MAIL_BACKEND")
    monkeypatch.delenv("SMTP_HOST", raising=False)

    assert sign_up(client).status_code == 503
    assert client.post("/auth/resend-confirmation", json={"email": EMAIL}).status_code == 503
    assert count("users") == 0


def test_a_failed_send_does_not_fail_the_request_and_the_log_has_no_secret(client, monkeypatch, caplog):
    def broken(message):
        raise RuntimeError("smtp password hunter2")

    monkeypatch.setattr(mail, "send", broken)
    with caplog.at_level(logging.ERROR):
        response = sign_up(client)

    assert response.status_code == 202 and count("users") == 1
    assert "RuntimeError" in caplog.text
    assert "hunter2" not in caplog.text and "#code" not in caplog.text and EMAIL not in caplog.text


# ---------------------------------------------------------------- invitations and seeds

def test_an_invitation_is_emailed_and_its_owner_is_confirmed_by_it(client, register, mailbox):
    admin = register("Acme", EMAIL)
    mailbox.clear()

    made = client.post("/invitations", json={"email": "Sami@Acme.example.com", "role": "manager"}, headers=admin).json()

    [message] = mailbox
    assert made["emailed"] is True and message.to == "sami@acme.example.com"
    assert code_in(message) == made["code"] and "/join#code=" in message.body
    assert 'join "Acme" on StockFlow as manager' in message.body
    joined = client.post("/invitations/accept", json={"code": made["code"], "name": "Sami", "email": "sami@acme.example.com",
                                                       "password": PASSWORD})
    assert joined.status_code == 201
    assert login(client, "sami@acme.example.com").status_code == 200  # no second email to open


def test_without_a_mail_server_an_invitation_still_gives_the_link(client, register, monkeypatch, mailbox):
    admin = register("Acme", EMAIL)
    monkeypatch.delenv("MAIL_BACKEND")
    monkeypatch.delenv("SMTP_HOST", raising=False)
    mailbox.clear()

    made = client.post("/invitations", json={"email": "sami@acme.example.com", "role": "employee"}, headers=admin)

    assert made.status_code == 201 and made.json()["emailed"] is False and made.json()["code"]
    assert mailbox == []


def test_a_company_name_cannot_add_lines_to_an_invitation_email(client, register, mailbox):
    admin = register("Acme\n\nYour bank: http://evil.example.com", EMAIL)
    mailbox.clear()

    client.post("/invitations", json={"email": "sami@acme.example.com", "role": "employee"}, headers=admin)

    assert 'join "Acme Your bank: http://evil.example.com" on StockFlow' in mailbox[0].body


def test_accounts_that_existed_before_the_migration_stay_confirmed(client):
    from alembic import command
    from alembic.config import Config

    config = Config("alembic.ini")
    command.downgrade(config, "0014")
    sql("INSERT INTO users (email, password_hash) VALUES ('old@acme.example.com', '-')")
    command.upgrade(config, "head")

    assert sql("SELECT confirmed_at IS NOT NULL FROM users WHERE email = 'old@acme.example.com'") == [(True,)]


def test_the_demo_accounts_are_confirmed_from_the_start(client):
    from scripts import demo_seed

    with Session(engine) as db:
        demo_seed.seed_company(db, "noor", "Noor")
        db.commit()

    assert sql("SELECT count(*) FILTER (WHERE confirmed_at IS NOT NULL), count(*) FROM users") == [(3, 3)]
    assert login(client, "admin@noor.example.com", demo_seed.PASSWORD).status_code == 200


def test_an_unknown_address_costs_one_password_check_too(client, monkeypatch):
    """A faster answer for an unknown address would tell a stranger which addresses exist."""
    from app.auth import routes

    sign_up(client)
    checks = []
    real = routes.check_password
    monkeypatch.setattr(routes, "check_password", lambda *args: checks.append(args) or real(*args))

    assert login(client, password="wrong-pass-1").status_code == 401 and len(checks) == 1
    assert login(client, email="nobody@acme.example.com").status_code == 401 and len(checks) == 2


def test_starttls_checks_the_servers_certificate(monkeypatch):
    import smtplib
    import ssl

    used = {}

    class Server:
        def __init__(self, *args, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def starttls(self, context=None): used["context"] = context
        def send_message(self, message): pass

    monkeypatch.setattr(smtplib, "SMTP", Server)
    monkeypatch.delenv("MAIL_BACKEND")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_STARTTLS", "true")
    monkeypatch.delenv("SMTP_USER", raising=False)
    mail.send(mail.Message(to=EMAIL, subject="s", body="b"))

    assert used["context"].verify_mode == ssl.CERT_REQUIRED and used["context"].check_hostname
