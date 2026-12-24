"""Nobody joins a company, or gets a role, without an admin's open invitation."""

import asyncio
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.auth.models import Invitation, Membership, User
from app.db import engine
from app.main import app

PASSWORD = "test-pass-123"


def invite(client, admin, email="sami@noor.example.com", role="employee"):
    response = client.post("/invitations", json={"email": email, "role": role}, headers=admin)
    assert response.status_code == 201, response.text
    return response.json()


def accept(client, code, email="sami@noor.example.com", **extra):
    return client.post("/invitations/accept", json={"code": code, "name": "Sami", "email": email, "password": PASSWORD, **extra})


def bearer(response):
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def people():
    with Session(engine) as db:
        return db.scalar(select(func.count(User.id))), db.scalar(select(func.count()).select_from(Membership))


def change(invitation_id, **values):
    with Session(engine) as db:
        invitation = db.get(Invitation, invitation_id)
        for name, value in values.items():
            setattr(invitation, name, value)
        db.commit()


def test_the_invited_person_joins_with_the_admins_role(client, register):
    admin = register("Noor", "admin@noor.example.com")
    invitation = invite(client, admin, "Sami@Noor.example.com", "manager")

    joined = accept(client, invitation["code"])

    assert joined.status_code == 201, joined.text
    me = client.get("/me", headers=bearer(joined)).json()
    assert (me["organization"]["name"], me["role"]) == ("Noor", "manager")
    login = client.post("/auth/login", json={"email": "sami@noor.example.com", "password": PASSWORD})
    assert login.status_code == 200
    assert client.get("/invitations", headers=admin).json() == []


def test_the_code_is_stored_only_as_a_hash_and_lasts_three_days(client, register):
    admin = register("Noor", "admin@noor.example.com")
    invitation = invite(client, admin)
    with Session(engine) as db:
        row = db.scalar(text("SELECT CAST(t AS text) FROM invitations t"))
    assert invitation["code"] not in row
    lasts = datetime.fromisoformat(invitation["expires_at"]) - datetime.fromisoformat(invitation["created_at"])
    assert lasts == timedelta(days=3)
    assert "code" not in client.get("/invitations", headers=admin).json()[0]


def test_accept_cannot_choose_a_role_or_a_company(client, register):
    admin = register("Noor", "admin@noor.example.com")
    code = invite(client, admin)["code"]
    before = people()
    for extra in ({"role": "admin"}, {"organization_id": 1}):
        assert accept(client, code, **extra).status_code == 422
    assert people() == before
    assert accept(client, code).status_code == 201  # the refused calls did not use it up


def test_nobody_joins_without_a_valid_invitation(client, register):
    admin = register("Noor", "admin@noor.example.com")
    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    expired = invite(client, admin, "a@noor.example.com")
    change(expired["id"], expires_at=past)
    revoked = invite(client, admin, "b@noor.example.com")
    assert client.delete(f"/invitations/{revoked['id']}", headers=admin).status_code == 204
    open_one = invite(client, admin, "c@noor.example.com")
    before = people()

    attempts = {
        "made-up code": ("x" * 43, "c@noor.example.com"),
        "expired": (expired["code"], "a@noor.example.com"),
        "revoked": (revoked["code"], "b@noor.example.com"),
        "another address": (open_one["code"], "stranger@example.com"),
    }
    for name, (code, email) in attempts.items():
        assert accept(client, code, email).status_code == 404, name
    assert people() == before


def test_registering_cannot_enter_an_existing_company(client, register):
    register("Noor", "admin@noor.example.com")
    body = {"organization_name": "Noor", "name": "X", "email": "x@example.com", "password": PASSWORD}
    for extra in ({"organization_id": 1}, {"role": "admin"}):
        assert client.post("/auth/register", json={**body, **extra}).status_code == 422
    # The same name only makes another, empty company.
    mine = register("Noor", "x@example.com")
    theirs = bearer(client.post("/auth/login", json={"email": "admin@noor.example.com", "password": PASSWORD}))
    ids = [client.get("/me", headers=h).json()["organization"]["id"] for h in (mine, theirs)]
    assert ids[0] != ids[1]


def test_only_an_admin_invites(client, register):
    admin = register("Noor", "admin@noor.example.com")
    for role in ("manager", "employee"):
        email = f"{role}@noor.example.com"
        member = bearer(accept(client, invite(client, admin, email, role)["code"], email))
        response = client.post("/invitations", json={"email": "friend@example.com", "role": "admin"}, headers=member)
        assert response.status_code == 403, role


def test_an_address_that_has_an_account_is_refused(client, register):
    admin = register("Noor", "admin@noor.example.com")
    register("Quds", "admin@quds.example.com")
    response = client.post("/invitations", json={"email": "admin@quds.example.com", "role": "employee"}, headers=admin)
    assert response.status_code == 409

    # Registered elsewhere after being invited: refused, and the invitation is not used up.
    invitation = invite(client, admin)
    register("Other", "sami@noor.example.com")
    assert accept(client, invitation["code"]).status_code == 409
    assert [i["id"] for i in client.get("/invitations", headers=admin).json()] == [invitation["id"]]


def test_an_account_nobody_confirmed_does_not_block_an_invitation(client, register):
    admin = register("Noor", "admin@noor.example.com")

    def squat(email):
        body = {"organization_name": "Evil", "name": "X", "email": email, "password": "stranger-pass-1"}
        assert client.post("/auth/register", json=body).status_code == 202

    squat("sami@noor.example.com")  # before the invitation
    invitation = invite(client, admin)
    assert accept(client, "x" * 43).status_code == 404 and people() == (2, 2)  # only the code replaces the account
    assert accept(client, invitation["code"]).status_code == 201

    second = invite(client, admin, "lina@noor.example.com")
    squat("lina@noor.example.com")  # after it
    joined = accept(client, second["code"], "lina@noor.example.com")
    assert joined.status_code == 201
    assert client.get("/me", headers=bearer(joined)).json()["organization"]["name"] == "Noor"
    assert people() == (3, 3)


def test_a_new_invitation_replaces_the_old_one(client, register):
    admin = register("Noor", "admin@noor.example.com")
    old = invite(client, admin, role="admin")
    new = invite(client, admin, role="employee")
    assert accept(client, old["code"]).status_code == 404
    assert client.get("/me", headers=bearer(accept(client, new["code"]))).json()["role"] == "employee"


def test_a_used_invitation_cannot_be_revoked(client, register):
    admin = register("Noor", "admin@noor.example.com")
    invitation = invite(client, admin)
    accept(client, invitation["code"])
    assert client.delete(f"/invitations/{invitation['id']}", headers=admin).status_code == 409


def test_ten_accepts_at_once_make_one_account(client, register):
    admin = register("Noor", "admin@noor.example.com")
    body = {"code": invite(client, admin)["code"], "name": "Sami", "email": "sami@noor.example.com", "password": PASSWORD}
    before = people()
    blocked = text(
        "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )

    async def burst(holder):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            posts = [asyncio.create_task(http.post("/invitations/accept", json=body)) for _ in range(10)]
            # The test holds the invitation's row until all ten are stopped at it, so they truly
            # overlap. Without this the first can finish before the others look, and a
            # check-then-act bug passes by luck.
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
        holder.execute(text("SELECT id FROM invitations FOR UPDATE"))
        queued, responses = asyncio.run(burst(holder))

    assert queued == 10
    # 404 and not 409: the losers were stopped by the invitation, not later by the unique email.
    assert sorted(r.status_code for r in responses) == [201] + [404] * 9
    assert people() == (before[0] + 1, before[1] + 1)
