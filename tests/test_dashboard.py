"""GET /dashboard: what needs a person, what is running low, and what a new company still has to set up."""

from helpers import setup_shop, with_key
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.db import engine
from app.orders.models import Order
from app.payments.models import PaymentAttempt, PaymentConflict


def dashboard(client, headers):
    response = client.get("/dashboard", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def order(client, headers, warehouse, product):
    body = {"warehouse_id": warehouse, "payment_token": "tok_ok", "items": [{"product_id": product, "quantity": 1}]}
    response = client.post("/orders", json=body, headers=with_key(headers))
    assert response.status_code == 201, response.text
    return response.json()["id"]


def sql(statement, **values):
    with Session(engine) as db:
        db.execute(text(statement), values)
        db.commit()


def test_needs_attention_counts_only_what_waits_for_a_person_in_my_company(client, register):
    noor = register("Noor", "admin@noor.example.com")
    quds = register("Quds", "admin@quds.example.com")
    warehouse, products = setup_shop(client, noor, {"A-1": 10})
    ids = [order(client, noor, warehouse, products["A-1"]) for _ in range(6)]
    with Session(engine) as db:
        statuses = ("payment_review", "payment_review", "shipping_review", "payment_conflict", "payment_failed", "shipped")
        for order_id, status in zip(ids, statuses, strict=True):
            db.get(Order, order_id).status = status
        attempt = db.query(PaymentAttempt).filter_by(order_id=ids[0]).one()
        conflict = dict(organization_id=attempt.organization_id, order_id=ids[0], attempt_id=attempt.id,
                        claimed_outcome="succeeded", claimed_amount=1)
        db.add(PaymentConflict(**conflict, reason="amount_mismatch"))
        db.add(PaymentConflict(**conflict, reason="declined_after_success", closed_at=func.now()))
        db.commit()

    # payment_failed is final: nobody has to decide anything, so it is not counted. Neither is shipped.
    assert dashboard(client, noor)["needs_attention"] == {
        "payment_review": 2, "shipping_review": 1, "payment_conflict": 1, "open_conflicts": 1}
    assert dashboard(client, quds)["needs_attention"] == {
        "payment_review": 0, "shipping_review": 0, "payment_conflict": 0, "open_conflicts": 0}


def test_open_conflicts_are_for_admins_only(client, register):
    admin = register("Noor", "admin@noor.example.com")
    code = client.post("/invitations", json={"email": "omar@noor.example.com", "role": "manager"}, headers=admin).json()["code"]
    joined = client.post("/invitations/accept", json={"code": code, "name": "Omar", "email": "omar@noor.example.com",
                                                      "password": "test-pass-123"})
    manager = {"Authorization": f"Bearer {joined.json()['access_token']}"}

    assert dashboard(client, admin)["needs_attention"]["open_conflicts"] == 0
    assert dashboard(client, manager)["needs_attention"]["open_conflicts"] is None


def test_low_stock_counts_a_warehouse_holding_fewer_than_ten(client, register):
    noor = register("Noor", "admin@noor.example.com")
    quds = register("Quds", "admin@quds.example.com")
    warehouse, products = setup_shop(client, noor, {"NINE": 9, "TEN": 10, "ZERO-LEFT": 1, "GONE": 3, "PLENTY": 500})
    client.post(f"/warehouses/{warehouse}/receive", json={"product_id": products["ZERO-LEFT"], "quantity": 1}, headers=noor)
    assert client.delete(f"/products/{products['GONE']}", headers=noor).status_code in (200, 204)  # deleted: not counted
    second = client.post("/warehouses", json={"name": "Second"}, headers=noor).json()["id"]
    client.post(f"/warehouses/{second}/receive", json={"product_id": products["PLENTY"], "quantity": 2}, headers=noor)  # low there

    assert dashboard(client, noor)["low_stock"] == {"below": 10, "count": 3}  # NINE, ZERO-LEFT (2), PLENTY in Second
    assert dashboard(client, quds)["low_stock"] == {"below": 10, "count": 0}


def test_a_new_company_has_everything_left_to_do_and_each_step_checks_itself(client, register):
    admin = register("Noor", "admin@noor.example.com")
    assert dashboard(client, admin)["get_started"] == {"warehouse": False, "products": False, "order": False, "team": False}

    warehouse = client.post("/warehouses", json={"name": "Main"}, headers=admin).json()["id"]
    assert dashboard(client, admin)["get_started"]["warehouse"] is True
    product = client.post("/products", json={"sku": "A-1", "name": "A", "price": "1.00"}, headers=admin).json()["id"]
    assert dashboard(client, admin)["get_started"]["products"] is True
    client.post(f"/warehouses/{warehouse}/receive", json={"product_id": product, "quantity": 5}, headers=admin)
    order(client, admin, warehouse, product)
    assert dashboard(client, admin)["get_started"]["order"] is True
    assert dashboard(client, admin)["get_started"]["team"] is False
    client.post("/invitations", json={"email": "sami@noor.example.com", "role": "employee"}, headers=admin)
    assert dashboard(client, admin)["get_started"] == {"warehouse": True, "products": True, "order": True, "team": True}


def test_a_deleted_product_does_not_count_as_a_step_done(client, register):
    admin = register("Noor", "admin@noor.example.com")
    product = client.post("/products", json={"sku": "A-1", "name": "A", "price": "1.00"}, headers=admin).json()["id"]
    client.delete(f"/products/{product}", headers=admin)

    assert dashboard(client, admin)["get_started"]["products"] is False


def test_the_checklist_is_for_those_who_set_up_and_the_team_step_for_admins(client, register):
    admin = register("Noor", "admin@noor.example.com")
    tokens = {}
    for role in ("manager", "employee"):
        code = client.post("/invitations", json={"email": f"{role}@noor.example.com", "role": role}, headers=admin).json()["code"]
        joined = client.post("/invitations/accept", json={"code": code, "name": role.title(), "email": f"{role}@noor.example.com",
                                                          "password": "test-pass-123"})
        tokens[role] = {"Authorization": f"Bearer {joined.json()['access_token']}"}

    assert set(dashboard(client, tokens["manager"])["get_started"]) == {"warehouse", "products", "order", "team"}
    assert dashboard(client, tokens["manager"])["get_started"]["team"] is None  # only an admin can invite
    assert dashboard(client, tokens["employee"])["get_started"] is None
