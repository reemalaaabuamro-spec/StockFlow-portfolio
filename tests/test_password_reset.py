"""A forgotten password: a link to the address, once, for an hour, and every old session ends (ADR 0022)."""

from concurrent.futures import ThreadPoolExecutor

from conftest import code_in
from sqlalchemy import text

from app.db import engine

EMAIL = "admin@noor.example.com"
OLD, NEW = "test-pass-123", "brand-new-456"


def sql(statement):
    with engine.begin() as db:
        result = db.execute(text(statement))
        return result.all() if result.returns_rows else None


def forgot(client, email=EMAIL):
    return client.post("/auth/forgot-password", json={"email": email})


def reset(client, code, password=NEW):
    return client.post("/auth/reset-password", json={"code": code, "password": password})


def login(client, password, email=EMAIL):
    return client.post("/auth/login", json={"email": email, "password": password})


def test_the_link_changes_the_password_once_and_ends_every_session(client, register, mailbox):
    session = register("Noor", EMAIL)
    other = register("Quds", "admin@quds.example.com")
    mailbox.clear()

    assert forgot(client, "Admin@Noor.example.com").status_code == 202
    [message] = mailbox
    code = code_in(message)
    assert message.to == EMAIL and "/reset#code=" in message.body
    assert code not in str(sql("SELECT CAST(u AS text) FROM users u"))
    assert client.get("/me", headers=session).status_code == 200  # asking changes nothing

    assert reset(client, code).status_code == 204
    assert reset(client, code, "third-pass-789").status_code == 404
    assert client.get("/me", headers=session).status_code == 401
    assert client.get("/me", headers=other).status_code == 200
    assert (login(client, OLD).status_code, login(client, NEW).status_code) == (401, 200)
    again = {"Authorization": f"Bearer {login(client, NEW).json()['access_token']}"}
    assert client.get("/me", headers=again).status_code == 200


def test_the_answer_says_nothing_about_the_address(client, register, mailbox):
    register("Noor", EMAIL)
    client.post("/auth/register", json={"organization_name": "X", "name": "X", "email": "new@x.example.com", "password": OLD})
    mailbox.clear()

    answers = [forgot(client, email) for email in (EMAIL, EMAIL, "nobody@x.example.com", "new@x.example.com")]

    assert {(a.status_code, a.text) for a in answers} == {(202, answers[0].text)}
    assert [m.to for m in mailbox] == [EMAIL]  # once a minute, and only a confirmed account


def test_an_expired_replaced_or_made_up_code_is_refused(client, register, mailbox):
    register("Noor", EMAIL)
    forgot(client)
    first = code_in(mailbox[-1])
    sql("UPDATE users SET reset_sent_at = now() - interval '2 minutes'")
    forgot(client)
    second = code_in(mailbox[-1])
    assert reset(client, first).status_code == reset(client, "x" * 43).status_code == 404
    assert reset(client, second, "short").status_code == 422
    sql("UPDATE users SET reset_expires_at = now() - interval '1 second'")
    assert reset(client, second).status_code == 404
    assert login(client, OLD).status_code == 200


def test_ten_resets_at_once_use_the_code_once(client, register, mailbox):
    register("Noor", EMAIL)
    forgot(client)
    code = code_in(mailbox[-1])
    passwords = [f"brand-new-{i}00" for i in range(10)]
    with ThreadPoolExecutor(10) as pool:
        codes = list(pool.map(lambda p: reset(client, code, p).status_code, passwords))
    assert sorted(codes) == [204] + [404] * 9
    assert login(client, passwords[codes.index(204)]).status_code == 200


def test_someone_locked_out_by_wrong_guesses_can_sign_in_after_the_reset(client, register, mailbox):
    register("Noor", EMAIL)
    for _ in range(11):
        login(client, "wrong-pass-1")
    assert login(client, OLD).status_code == 429
    forgot(client)
    reset(client, code_in(mailbox[-1]))
    assert login(client, NEW).status_code == 200


def test_without_a_mail_server_it_says_so(client, monkeypatch):
    monkeypatch.delenv("MAIL_BACKEND")
    monkeypatch.delenv("SMTP_HOST", raising=False)
    assert forgot(client).status_code == 503
