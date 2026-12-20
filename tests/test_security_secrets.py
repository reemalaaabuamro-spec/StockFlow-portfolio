"""No secrets in the Git history, none in the logs."""

import logging
import os
import subprocess
from pathlib import Path

import pytest
from dotenv import dotenv_values
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db import engine


def git(*args) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          check=True).stdout


@pytest.mark.skipif(not Path(".git").exists(), reason="not a git checkout")
def test_no_secret_of_this_machine_is_in_the_git_history():
    env = dotenv_values(".env")
    secrets = {n: env[n] for n in ("SECRET_KEY", "PAYMENT_WEBHOOK_SECRET") if env.get(n, "change-me") != "change-me"}
    for name in ("DATABASE_URL", "TEST_DATABASE_URL"):
        if env.get(name):
            url = make_url(env[name])
            secrets[name] = f"{url.username}:{url.password}@"
    history = git("log", "--all", "-p", "--no-color")
    found = [name for name, value in secrets.items() if value in history]
    if found:  # names only: a failure message must not print the secret
        pytest.fail(f"values of these .env entries are in the history: {found}")
    assert ".env" not in git("log", "--all", "--name-only", "--format=").split("\n")
    assert ".env" in Path(".gitignore").read_text().split()


@pytest.mark.skipif(not Path(".git").exists(), reason="not a git checkout")
def test_the_history_holds_nothing_that_looks_like_a_key_or_token():
    patterns = [
        "-----BEGIN [A-Z ]*PRIVATE KEY",
        r"eyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}\.",  # a signed token
        "AKIA[0-9A-Z]{16}",
        "gh[pousr]_[A-Za-z0-9]{30,}",
    ]
    for pattern in patterns:
        commits = git("log", "--all", "--format=%h", "--extended-regexp", f"-G{pattern.replace(chr(92) + '.', '[.]')}")
        assert commits == "", (pattern, commits)


TOKEN = "eyJhbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiIxIn0" + "." + "c2lnbmF0dXJl"
SECRETS = ["hunter2-pass", "tok_live_4242", TOKEN, "db-pass-9"]


def test_passwords_and_tokens_are_masked_in_log_messages(caplog):
    log = logging.getLogger("stockflow.test")
    with caplog.at_level(logging.INFO):
        log.info("login password=%s", SECRETS[0])
        log.info('body {"payment_token": "%s"}', SECRETS[1])
        log.info("Authorization: Bearer %s", TOKEN)
        log.info("token in a url /x?access_token=%s", TOKEN)
        log.info("connecting to postgresql+psycopg://app:%s@localhost/db", SECRETS[3])
        try:
            raise ValueError(f"could not charge, payment_token={SECRETS[1]}")
        except ValueError:
            log.exception("job crashed")
    for secret in SECRETS:
        assert secret not in caplog.text
    assert "***" in caplog.text and "job crashed" in caplog.text and "ValueError" in caplog.text


def test_the_access_log_still_works_and_masks_the_query():
    from uvicorn.logging import AccessFormatter

    record = logging.getLogRecordFactory()(
        "uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:1", "GET", f"/orders?access_token={TOKEN}", "1.1", 200), None,
    )
    line = AccessFormatter('%(client_addr)s "%(request_line)s" %(status_code)s', use_colors=False).format(record)
    assert TOKEN not in line and "/orders" in line and "200" in line


def test_a_database_error_does_not_print_the_values(client):
    with Session(engine) as db, pytest.raises(DBAPIError) as error:
        db.execute(text("INSERT INTO organizations (id, name) VALUES (:a, :b)"),
                   {"a": "not a number", "b": SECRETS[0]})
    assert SECRETS[0] not in str(error.value).split("[SQL")[-1]
    assert "parameters hidden" in str(error.value)
