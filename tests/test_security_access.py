"""Who may call what, and no company reaches another company's data.

POLICY is the list of every endpoint of the application. A new endpoint fails
test_every_endpoint_has_a_policy until someone writes down who may call it and how another
company would attack it; the tests below then check both for real.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from helpers import setup_shop, with_key
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth.models import Invitation, Membership, User
from app.auth.security import SECRET_KEY, SESSION_COOKIE, create_token
from app.db import engine
from app.imports import service as imports
from app.main import app
from app.payments.models import PaymentAttempt, PaymentConflict

ADMIN, MANAGER, EMPLOYEE = "admin", "manager", "employee"
EVERYONE, STAFF, ADMINS = (ADMIN, MANAGER, EMPLOYEE), (ADMIN, MANAGER), (ADMIN,)
CSV = b"sku,name,price\nIMP-1,Imported,1.00\nIMP-2,Broken,abc\n"

PRODUCT = {"sku": "NEW-1", "name": "New", "price": "1.00"}
# A call that uses up what it is sent to: before each role, this makes a fresh one.
RENEW = {("DELETE", "/suppliers/{supplier_id}"): "supplier"}


def ORDER(w):
    return {"warehouse_id": w["warehouse"], "payment_token": "tok_ok", "items": [{"product_id": w["product"], "quantity": 1}]}



# (method, path): (roles, request built from company A's ids, what company B must get with it)
# "request" may hold json, files and headers. B's expectation: a status code, or "empty".
POLICY = {
    ("GET", "/me"): (EVERYONE, lambda w: {}, 200),  # B gets B's own, see test_frontend_api
    ("POST", "/invitations"): (ADMINS, lambda w: {"json": {
        "email": "new@noor.example.com", "role": "employee", "organization_id": w["org"]}}, 422),
    ("GET", "/invitations"): (ADMINS, lambda w: {}, "empty"),
    ("DELETE", "/invitations/{invitation_id}"): (ADMINS, lambda w: {}, 404),
    ("POST", "/auth/logout-everywhere"): (EVERYONE, lambda w: {}, 204),  # B's own sessions, see test_sessions
    ("POST", "/auth/switch"): (EVERYONE, lambda w: {"json": {"company_id": w["org"]}}, 404),
    ("POST", "/companies"): (EVERYONE, lambda w: {"json": {"name": "Another"}}, 201),
    ("GET", "/members"): (ADMINS, lambda w: {}, 200),  # B sees B's own, see test_members
    ("PUT", "/members/{user_id}"): (ADMINS, lambda w: {"json": {"role": "manager"}}, 404),
    ("DELETE", "/members/{user_id}"): (ADMINS, lambda w: {}, 404),
    ("POST", "/suppliers"): (STAFF, lambda w: {"json": {"name": "New supplier", "organization_id": w["org"]}}, 422),
    ("GET", "/suppliers"): (EVERYONE, lambda w: {}, "empty"),
    ("GET", "/suppliers/{supplier_id}"): (EVERYONE, lambda w: {}, 404),
    ("PUT", "/suppliers/{supplier_id}"): (STAFF, lambda w: {"json": {"name": "Renamed"}}, 404),
    ("DELETE", "/suppliers/{supplier_id}"): (STAFF, lambda w: {}, 404),
    ("POST", "/products"): (STAFF, lambda w: {"json": {**PRODUCT, "organization_id": w["org"]}}, 422),
    ("GET", "/products"): (EVERYONE, lambda w: {}, "empty"),
    ("GET", "/products/{product_id}"): (EVERYONE, lambda w: {}, 404),
    ("PUT", "/products/{product_id}"): (STAFF, lambda w: {"json": PRODUCT}, 404),
    ("DELETE", "/products/{product_id}"): (ADMINS, lambda w: {}, 404),
    ("POST", "/warehouses"): (STAFF, lambda w: {"json": {"name": "New", "organization_id": w["org"]}}, 422),
    ("GET", "/warehouses"): (EVERYONE, lambda w: {}, "empty"),
    ("GET", "/warehouses/{warehouse_id}/stock"): (EVERYONE, lambda w: {}, 404),
    ("POST", "/warehouses/{warehouse_id}/receive"): (
        STAFF, lambda w: {"json": {"product_id": w["product"], "quantity": 5}}, 404),
    ("GET", "/stock-movements"): (EVERYONE, lambda w: {"params": {"product_id": w["product"]}}, 404),
    ("POST", "/orders"): (EVERYONE, lambda w: {"json": ORDER(w), "headers": with_key({})}, 404),
    ("GET", "/orders"): (EVERYONE, lambda w: {}, "empty"),
    ("GET", "/assistant/forecast"): (EVERYONE, lambda w: {}, "empty"),
    # Not set up in the tests. What it can reach once it is: test_assistant.
    ("POST", "/assistant/questions"): (EVERYONE, lambda w: {"json": {"question": "What runs out?"}}, 409),
    ("GET", "/dashboard"): (EVERYONE, lambda w: {}, 200),  # B counts B's own, see test_dashboard
    ("GET", "/orders/{order_id}"): (EVERYONE, lambda w: {}, 404),
    ("POST", "/orders/{order_id}/resolve"): (ADMINS, lambda w: {"json": {"outcome": "failed"}}, 404),
    ("POST", "/orders/{order_id}/shipping/retry"): (ADMINS, lambda w: {"json": {"note": "again"}}, 404),
    ("POST", "/orders/{order_id}/notification/retry"): (ADMINS, lambda w: {"json": {"note": "again"}}, 404),
    ("POST", "/imports"): (STAFF, lambda w: {"files": {"file": ("p.csv", CSV)},
                                             "data": {"organization_id": str(w["org"])}}, 202),
    ("GET", "/imports/{job_id}"): (EVERYONE, lambda w: {}, 404),
    ("GET", "/imports/{job_id}/errors"): (EVERYONE, lambda w: {}, 404),
    ("GET", "/imports/{job_id}/errors.csv"): (EVERYONE, lambda w: {}, 404),
    ("GET", "/payment-conflicts"): (ADMINS, lambda w: {}, "empty"),
    ("POST", "/payment-conflicts/{conflict_id}/close"): (ADMINS, lambda w: {"json": {"note": "seen"}}, 404),
}
# No login: registration, confirming an address, login and accepting an invitation are public, the webhook is checked by its signature.
# /ready answers "ready" or "not ready" and nothing else.
# /auth/logout only removes the caller's own cookie: nothing of anyone to reach (test_session_cookie.py).
PUBLIC = {
    ("POST", "/auth/logout"),
    ("POST", "/invitations/accept"),
    ("POST", "/auth/confirm"),
    ("POST", "/auth/resend-confirmation"),
    ("POST", "/auth/register"),
    ("POST", "/auth/forgot-password"),
    ("POST", "/auth/reset-password"),
    ("POST", "/auth/login"),
    ("POST", "/webhooks/payments"),
    ("GET", "/ready"),
    ("GET", "/health"),
    ("GET", "/metrics"),
}  # /metrics has a token of its own, see test_observe


def endpoints() -> set[tuple[str, str]]:
    return {(method.upper(), path) for path, methods in app.openapi()["paths"].items() for method in methods}


def test_every_endpoint_has_a_policy():
    assert endpoints() == set(POLICY) | PUBLIC
    hidden = [p.name for p in Path("app").rglob("*.py")
              if "include_in_schema" in p.read_text(encoding="utf-8") and p.name != "fake_provider.py"]
    assert hidden == [], "an endpoint hidden from the schema would escape this list"



@pytest.fixture
def world(client, register, tmp_path, monkeypatch):
    """Company A with one of everything, and users of every role in it."""
    monkeypatch.setenv("IMPORT_DIR", str(tmp_path))
    admin = register("Noor", "admin@noor.example.com")
    warehouse, products = setup_shop(client, admin, {"A-1": 100})
    product = products["A-1"]
    supplier = client.post("/suppliers", json={"name": "Acme Parts"}, headers=admin)
    assert supplier.status_code == 201, supplier.text
    ids = {"warehouse": warehouse, "product": product, "supplier": supplier.json()["id"]}
    order = client.post("/orders", json=ORDER(ids), headers=with_key(admin))
    assert order.status_code == 201, order.text
    job = client.post("/imports", files={"file": ("p.csv", CSV)}, headers=admin)
    assert job.status_code == 202, job.text
    imports.run_pending()
    with Session(engine) as db:
        org = db.scalar(text("SELECT organization_id FROM orders WHERE id = :id"), {"id": order.json()["id"]})
        attempt = db.query(PaymentAttempt).filter_by(order_id=order.json()["id"]).one()
        conflict = PaymentConflict(
            organization_id=org, order_id=attempt.order_id, attempt_id=attempt.id,
            reason="amount_mismatch", claimed_outcome="succeeded", claimed_amount=1,
        )
        db.add(conflict)
        invitation = Invitation(
            organization_id=org, email="pending@noor.example.com", role="employee", code_hash="0" * 64,
            created_by=db.scalar(text("SELECT user_id FROM memberships WHERE organization_id = :o LIMIT 1"), {"o": org}),
            expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        )
        db.add(invitation)
        tokens = {}
        for role in EVERYONE:
            user = User(email=f"{role}2@noor.example.com", name=role.title(), password_hash="-")
            db.add(user)
            db.flush()
            db.add(Membership(organization_id=org, user_id=user.id, role=role))
            tokens[role] = {"Authorization": f"Bearer {create_token(user.id, org)}"}
        db.commit()
        ids |= {"org": org, "order": order.json()["id"], "job": job.json()["id"], "conflict": conflict.id,
                "invitation": invitation.id}
        ids["member"] = db.scalar(text("SELECT id FROM users WHERE email = 'employee2@noor.example.com'"))
    ids["tokens"] = tokens
    ids["other"] = register("Quds", "admin@quds.example.com")
    return ids


def send(client, endpoint, world, headers, own_body=False):
    """own_body: drop the organization_id that only the attack sends."""
    method, path = endpoint
    _, request, _ = POLICY[endpoint]
    url = path.format(product_id=world["product"], warehouse_id=world["warehouse"], order_id=world["order"],
                      job_id=world["job"], conflict_id=world["conflict"],
                      invitation_id=world["invitation"], supplier_id=world["supplier"], user_id=world["member"])
    built = request(world)
    if own_body and "json" in built:
        built["json"] = {k: v for k, v in built["json"].items() if k != "organization_id"}
    return client.request(method, url, **{**built, "headers": {**built.get("headers", {}), **headers}})


def data_of(org: int) -> dict:
    """Every row of one company, in every table that has an organization_id."""
    with Session(engine) as db:
        tables = db.scalars(text(
            "SELECT table_name FROM information_schema.columns WHERE table_schema = 'public'"
            " AND column_name = 'organization_id' ORDER BY 1")).all()
        assert len(tables) >= 10
        return {
            table: db.scalars(text(
                f"SELECT CAST(t AS text) FROM {table} t WHERE organization_id = :org ORDER BY 1"), {"org": org}).all()
            for table in tables
        }


@pytest.mark.parametrize("endpoint", list(POLICY), ids=lambda e: f"{e[0]} {e[1]}")
def test_roles(client, world, endpoint):
    roles = POLICY[endpoint][0]
    assert send(client, endpoint, world, {}).status_code == 401
    before = data_of(world["org"])
    for role in EVERYONE:
        if role not in roles:
            assert send(client, endpoint, world, world["tokens"][role]).status_code == 403, role
    assert data_of(world["org"]) == before, "a refused call changed something"
    for role in reversed(roles):  # the admin last: it may delete what the others use
        if endpoint in RENEW:
            made = client.post("/suppliers", json={"name": f"Again {role}"}, headers=world["tokens"][ADMIN])
            world[RENEW[endpoint]] = made.json()["id"]
        status = send(client, endpoint, world, world["tokens"][role], own_body=True).status_code
        assert status not in (401, 403, 404, 422) and status < 500, (role, status)


@pytest.mark.parametrize("endpoint", list(POLICY), ids=lambda e: f"{e[0]} {e[1]}")
def test_another_company_cannot_reach_it(client, world, endpoint):
    expected = POLICY[endpoint][2]
    before = data_of(world["org"])

    response = send(client, endpoint, world, world["other"])  # B's ADMIN: the strongest role

    if expected == "empty":
        assert response.status_code == 200
        body = response.json()
        assert (body["items"] if isinstance(body, dict) else body) == []
    else:
        assert response.status_code == expected, response.text
    assert data_of(world["org"]) == before, "another company changed something"


def test_an_order_cannot_mix_two_companies(client, world):
    """B's own warehouse with A's product, and the other way round."""
    mine, products = setup_shop(client, world["other"], {"B-1": 5})
    before = data_of(world["org"])
    for warehouse, product in ((mine, world["product"]), (world["warehouse"], products["B-1"])):
        body = ORDER({"warehouse": warehouse, "product": product})
        assert client.post("/orders", json=body, headers=with_key(world["other"])).status_code == 404
        receive = client.post(f"/warehouses/{warehouse}/receive", json={"product_id": product, "quantity": 1},
                              headers=world["other"])
        assert receive.status_code == 404
    assert data_of(world["org"]) == before


def test_forged_and_stale_tokens_are_refused(client, world):
    claims = jwt.decode(world["tokens"][ADMIN]["Authorization"].split()[1], SECRET_KEY, algorithms=["HS256"])
    other = jwt.decode(world["other"]["Authorization"].split()[1], SECRET_KEY, algorithms=["HS256"])
    hour = datetime.now(timezone.utc) + timedelta(hours=1)
    bad = {
        "wrong key": jwt.encode(claims, "x" * 40, algorithm="HS256"),
        "no signature": jwt.encode(claims, None, algorithm="none"),
        "expired": jwt.encode({**claims, "exp": hour - timedelta(hours=2)}, SECRET_KEY, algorithm="HS256"),
        "no expiry": jwt.encode({"sub": claims["sub"], "org": claims["org"]}, SECRET_KEY, algorithm="HS256"),
        "not a member of that company": jwt.encode({**claims, "org": other["org"]}, SECRET_KEY, algorithm="HS256"),
    }
    for name, token in bad.items():
        response = client.get("/orders", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401, name


def test_the_webhook_refuses_an_unsigned_call(client, world):
    body = {"event_id": "e", "reference": "r", "outcome": "succeeded", "amount": "1.00"}
    assert client.post("/webhooks/payments", json=body).status_code in (401, 503)


# The one endpoint that answers a cookie without X-Expected-User: how a page learns whose the cookie is (ADR 0019).
WITHOUT_EXPECTED_USER = {("GET", "/me")}


@pytest.mark.parametrize("endpoint", list(POLICY), ids=lambda e: f"{e[0]} {e[1]}")
def test_a_tab_showing_another_account_cannot_use_any_endpoint(client, world, endpoint):
    """Every endpoint, as test_roles sends it, but with the admin's session cookie from our page and the id of another
    account in X-Expected-User: what a tab still showing that account sends. 409 and nothing changed, wherever the
    check lives. test_roles cannot see this: Bearer tokens never need the header."""
    token = world["tokens"][ADMIN]["Authorization"].split(" ")[1]
    client.cookies.set(SESSION_COOKIE, token)
    before = data_of(world["org"])
    response = send(client, endpoint, world, {"Origin": "http://127.0.0.1:5173", "X-Expected-User": "0"})
    client.cookies.clear()
    assert response.status_code == (200 if endpoint in WITHOUT_EXPECTED_USER else 409), response.text
    assert data_of(world["org"]) == before
