"""An admin manages the people of the company, which always keeps an admin (ADR 0023)."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from helpers import setup_shop, with_key
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.audit.models import AuditLog
from app.db import engine

PASSWORD = "test-pass-123"


def join(client, admin, email, role, password=PASSWORD):
    code = client.post("/invitations", json={"email": email, "role": role}, headers=admin).json()["code"]
    answer = client.post("/invitations/accept", json={"code": code, "name": "Sami", "email": email, "password": password})
    assert answer.status_code == 201, answer.text
    return {"Authorization": f"Bearer {answer.json()['access_token']}"}


def id_of(client, headers):
    return client.get("/me", headers=headers).json()["id"]


@pytest.fixture
def team(client, register):
    admin = register("Noor", "admin@noor.example.com")
    return admin, join(client, admin, "sami@noor.example.com", "employee")


def test_the_list_holds_this_company_only(client, register, team):
    admin, _ = team
    quds = register("Quds", "admin@quds.example.com")
    assert [(m["email"], m["role"]) for m in client.get("/members", headers=admin).json()] == [
        ("admin@noor.example.com", "admin"), ("sami@noor.example.com", "employee")]
    assert [m["email"] for m in client.get("/members", headers=quds).json()] == ["admin@quds.example.com"]


def test_a_new_role_works_at_once_and_is_audited(client, team):
    admin, sami = team
    url = f"/members/{id_of(client, sami)}"
    assert client.post("/warehouses", json={"name": "One"}, headers=sami).status_code == 403
    for _ in range(2):  # the second changes nothing and writes nothing
        assert client.put(url, json={"role": "manager"}, headers=admin).json()["role"] == "manager"
    assert client.post("/warehouses", json={"name": "One"}, headers=sami).status_code == 201
    with Session(engine) as db:
        assert list(db.execute(select(AuditLog.action, AuditLog.note))) == [("member.role_changed", "employee to manager")]


def test_the_only_admin_can_neither_step_down_nor_leave(client, team):
    admin, sami = team
    me = f"/members/{id_of(client, admin)}"
    assert client.put(me, json={"role": "employee"}, headers=admin).status_code == 409
    assert client.delete(me, headers=admin).status_code == 409
    client.put(f"/members/{id_of(client, sami)}", json={"role": "admin"}, headers=admin)
    assert client.delete(me, headers=admin).status_code == 204
    assert client.get("/me", headers=admin).status_code == 401


def test_someone_removed_loses_access_at_once_and_their_orders_stay(client, team):
    admin, sami = team
    warehouse, products = setup_shop(client, admin, {"A-1": 5})
    order = client.post("/orders", headers=with_key(sami), json={
        "warehouse_id": warehouse, "payment_token": "tok_ok", "items": [{"product_id": products["A-1"], "quantity": 1}]}).json()

    assert client.delete(f"/members/{id_of(client, sami)}", headers=admin).status_code == 204

    with Session(engine) as db:
        assert list(db.execute(select(AuditLog.action, AuditLog.note))) == [("member.removed", "was employee")]
    assert client.get("/me", headers=sami).status_code == 401
    assert client.post("/auth/login", json={"email": "sami@noor.example.com", "password": PASSWORD}).status_code == 401
    assert client.get(f"/orders/{order['id']}", headers=admin).status_code == 200


def test_someone_removed_can_join_again_but_the_old_session_stays_ended(client, team):
    admin, sami = team
    client.delete(f"/members/{id_of(client, sami)}", headers=admin)

    again = join(client, admin, "sami@noor.example.com", "manager", "another-pass-1")

    assert client.get("/me", headers=again).json()["role"] == "manager"
    assert client.get("/me", headers=sami).status_code == 401
    assert client.post("/auth/login", json={"email": "sami@noor.example.com", "password": "another-pass-1"}).status_code == 200


def test_two_companies_inviting_someone_removed_both_get_them(client, register, team):
    admin, sami = team
    quds = register("Quds", "admin@quds.example.com")
    client.delete(f"/members/{id_of(client, sami)}", headers=admin)
    email = "sami@noor.example.com"
    codes = [client.post("/invitations", json={"email": email, "role": "employee"}, headers=h).json()["code"] for h in (admin, quds)]
    accept = lambda code: client.post("/invitations/accept", json={"code": code, "name": "S", "email": email, "password": PASSWORD}).status_code  # noqa: E731
    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(accept, codes))
    # The second may find that the account changed while its password was hashed. Its invitation is then still open.
    assert 201 in answers and set(answers) <= {201, 409}
    if 409 in answers:
        assert accept(codes[answers.index(409)]) == 201


def test_admins_removing_each_other_at_once_leave_one(client, team):
    admin, sami = team
    client.put(f"/members/{id_of(client, sami)}", json={"role": "admin"}, headers=admin)
    pairs = [(admin, id_of(client, sami)), (sami, id_of(client, admin))]
    with ThreadPoolExecutor(2) as pool:
        codes = sorted(pool.map(lambda p: client.delete(f"/members/{p[1]}", headers=p[0]).status_code, pairs))
    assert codes[0] == 204 and codes[1] in (401, 403)
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM memberships WHERE role = 'admin'")) == 1


def test_leaving_waits_for_a_change_that_makes_one_the_last_admin(client, team):
    """The same race with the order fixed: the other admin is losing the role while this one leaves."""
    admin, sami = team
    client.put(f"/members/{id_of(client, sami)}", json={"role": "admin"}, headers=admin)
    me, other = id_of(client, admin), id_of(client, sami)
    with ThreadPoolExecutor(1) as pool, engine.connect() as db:
        db.execute(text("UPDATE memberships SET role = 'employee' WHERE user_id = :id"), {"id": other})
        leaving = pool.submit(client.delete, f"/members/{me}", headers=admin)
        with pytest.raises(TimeoutError):
            leaving.result(1)  # it waits for the lock
        db.commit()
        assert leaving.result(10).status_code == 409
