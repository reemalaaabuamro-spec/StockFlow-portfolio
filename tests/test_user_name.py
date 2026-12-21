"""A person's name: asked when registering and joining, shown by /me, never empty."""

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import engine

PASSWORD = "test-pass-123"


def register_with(client, **extra):
    body = {"organization_name": "Noor", "email": "admin@noor.example.com", "password": PASSWORD, **extra}
    return client.post("/auth/register", json=body)


@pytest.mark.parametrize("name", [None, "", "   ", "a\x00b", "line\nbreak", "x" * 101])
def test_a_missing_or_broken_name_is_refused_when_registering(client, name):
    response = register_with(client, **({} if name is None else {"name": name}))

    assert response.status_code == 422, response.text
    assert response.json()["detail"][0]["loc"] == ["body", "name"]


def test_a_name_is_kept_trimmed_and_shown_by_me(client, register, mailbox):
    register_with(client, name="  Reem Abu Amro  ")
    assert client.post("/auth/login", json={"email": "admin@noor.example.com", "password": PASSWORD}).status_code == 403
    with Session(engine) as db:
        assert db.scalar(text("SELECT name FROM users WHERE email = 'admin@noor.example.com'")) == "Reem Abu Amro"
    headers = register("Quds", "admin@quds.example.com")
    assert client.get("/me", headers=headers).json()["name"] == "Quds"


def test_joining_needs_a_name_too(client, register):
    admin = register("Noor", "admin@noor.example.com")
    code = client.post("/invitations", json={"email": "sami@noor.example.com", "role": "employee"}, headers=admin).json()["code"]

    refused = client.post("/invitations/accept", json={"code": code, "email": "sami@noor.example.com", "password": PASSWORD})
    assert refused.status_code == 422  # and the invitation is not used up by a refused request
    joined = client.post("/invitations/accept", json={"code": code, "name": "Sami", "email": "sami@noor.example.com", "password": PASSWORD})
    assert joined.status_code == 201, joined.text
    headers = {"Authorization": f"Bearer {joined.json()['access_token']}"}
    assert client.get("/me", headers=headers).json()["name"] == "Sami"


def test_accounts_that_existed_before_the_migration_get_a_name_from_their_email(client):
    from alembic import command
    from alembic.config import Config

    config = Config("alembic.ini")
    command.downgrade(config, "0016")  # the column is gone
    with Session(engine) as db:
        db.execute(text("INSERT INTO users (email, password_hash) VALUES"
                        " ('layla.abu-amro@acme.example.com', '-'), ('x@acme.example.com', '-'), ('_@acme.example.com', '-')"))
        db.commit()
    command.upgrade(config, "head")

    with Session(engine) as db:
        names = dict(db.execute(text("SELECT email, name FROM users")).all())
    assert names == {"layla.abu-amro@acme.example.com": "Layla Abu Amro", "x@acme.example.com": "X", "_@acme.example.com": "User"}
