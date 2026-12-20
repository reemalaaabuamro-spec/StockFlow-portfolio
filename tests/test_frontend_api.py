"""What the frontend needs from the API: who am I, warehouses and stock, order totals, CORS."""

from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from helpers import setup_shop, with_key
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.db import engine
from app.guards import allow_frontend
from app.orders.models import Order
from app.payments import service as payments
from app.payments.models import PaymentAttempt, PaymentConflict

ORIGIN = "http://127.0.0.1:5173"


def test_me_names_the_company_of_the_token(client, register):
    noor = register("Noor", "admin@noor.example.com")
    quds = register("Quds", "admin@quds.example.com")
    for headers, name in ((noor, "Noor"), (quds, "Quds")):
        body = client.get("/me", headers=headers).json()
        assert body["organization"]["name"] == name
        assert body["email"] == f"admin@{name.lower()}.example.com"
        assert body["role"] == "admin"
        assert set(body) == {"email", "role", "organization"}


def test_stock_is_per_warehouse_and_lists_products_without_any(client, register):
    admin = register("Noor", "admin@noor.example.com")
    main, products = setup_shop(client, admin, {"A-1": 5, "A-2": 7})
    empty = client.post("/warehouses", json={"name": "Empty"}, headers=admin).json()["id"]
    client.delete(f"/products/{products['A-2']}", headers=admin)

    def quantities(warehouse):
        rows = client.get(f"/warehouses/{warehouse}/stock", headers=admin).json()
        return {row["sku"]: row["quantity"] for row in rows}

    assert quantities(main) == {"A-1": 5}  # the deleted product is gone
    assert quantities(empty) == {"A-1": 0}
    assert [w["name"] for w in client.get("/warehouses", headers=admin).json()] == ["Main", "Empty"]


def test_order_detail_has_total_and_time(client, register):
    admin = register("Noor", "admin@noor.example.com")
    warehouse, products = setup_shop(client, admin, {"A-1": 5})
    body = {"warehouse_id": warehouse, "payment_token": "tok_ok",
            "items": [{"product_id": products["A-1"], "quantity": 2}]}
    order = client.post("/orders", json=body, headers=with_key(admin)).json()
    detail = client.get(f"/orders/{order['id']}", headers=admin).json()
    assert detail["total_amount"] == "20.00"
    assert detail["created_at"]


def test_summary_counts_only_what_needs_a_person_in_my_company(client, register):
    noor = register("Noor", "admin@noor.example.com")
    quds = register("Quds", "admin@quds.example.com")
    warehouse, products = setup_shop(client, noor, {"A-1": 10})
    body = {"warehouse_id": warehouse, "payment_token": "tok_ok",
            "items": [{"product_id": products["A-1"], "quantity": 1}]}
    ids = [client.post("/orders", json=body, headers=with_key(noor)).json()["id"] for _ in range(4)]
    with Session(engine) as db:
        for order_id, status in zip(ids, ("payment_review", "payment_review", "shipping_review", "shipped")):
            db.get(Order, order_id).status = status
        attempt = db.query(PaymentAttempt).filter_by(order_id=ids[0]).one()
        conflict = dict(organization_id=attempt.organization_id, order_id=ids[0], attempt_id=attempt.id,
                        claimed_outcome="succeeded", claimed_amount=1)
        db.add(PaymentConflict(**conflict, reason="amount_mismatch"))
        db.add(PaymentConflict(**conflict, reason="declined_after_success", closed_at=func.now()))
        db.commit()

    assert client.get("/orders/summary", headers=noor).json() == {
        "payment_review": 2, "shipping_review": 1, "open_conflicts": 1}
    assert client.get("/orders/summary", headers=quds).json() == {
        "payment_review": 0, "shipping_review": 0, "open_conflicts": 0}


def test_the_timeline_fills_as_the_order_moves(client, register):
    admin = register("Noor", "admin@noor.example.com")
    warehouse, products = setup_shop(client, admin, {"A-1": 5})
    body = {"warehouse_id": warehouse, "payment_token": "tok_ok",
            "items": [{"product_id": products["A-1"], "quantity": 1}]}
    order = client.post("/orders", json=body, headers=with_key(admin)).json()["id"]
    steps = ("payment_finished_at", "shipping_queued_at", "shipped_at")

    new = client.get(f"/orders/{order}", headers=admin).json()
    assert [new[s] for s in steps] == [None, None, None]

    with Session(engine) as db:
        attempt = db.query(PaymentAttempt).filter_by(order_id=order).one()
        payments.finish(db, attempt, "succeeded")
        db.commit()
    paid = client.get(f"/orders/{order}", headers=admin).json()
    assert paid["payment_finished_at"] and paid["shipping_queued_at"] and paid["shipped_at"] is None
    # The same form as created_at, so the page can put them side by side.
    assert paid["created_at"] <= paid["payment_finished_at"] <= paid["shipping_queued_at"]
    assert "+" not in paid["shipping_queued_at"]


def preflight(client, origin):
    return client.options("/orders", headers={
        "Origin": origin,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type,idempotency-key",
    })


def test_only_the_frontend_origin_is_allowed(client):
    allowed = preflight(client, ORIGIN)
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == ORIGIN
    for origin in ("http://evil.example.com", "http://localhost:5173", "null"):
        refused = preflight(client, origin)
        assert "access-control-allow-origin" not in refused.headers, origin


def test_the_page_can_read_refusals_and_the_retry_headers(client):
    for response in (
        client.get("/orders", headers={"Origin": ORIGIN}),  # 401
        client.post("/orders", headers={"Origin": ORIGIN}, content=b"x" * (1024 * 1024 + 1)),  # 413
    ):
        assert response.status_code in (401, 413)
        assert response.headers["access-control-allow-origin"] == ORIGIN
        assert "Retry-After" in response.headers["access-control-expose-headers"]
        assert "Idempotent-Replayed" in response.headers["access-control-expose-headers"]


def test_a_wildcard_origin_is_refused():
    with pytest.raises(RuntimeError):
        allow_frontend(FastAPI(), "*")


def test_times_without_a_zone_are_utc(client, register):
    with Session(engine) as db:
        assert db.scalar(text("SHOW timezone")) == "UTC"
    admin = register("Noor", "admin@noor.example.com")
    warehouse, products = setup_shop(client, admin, {"A-1": 5})
    body = {"warehouse_id": warehouse, "payment_token": "tok_ok",
            "items": [{"product_id": products["A-1"], "quantity": 1}]}
    order = client.post("/orders", json=body, headers=with_key(admin)).json()["id"]
    created = datetime.fromisoformat(client.get(f"/orders/{order}", headers=admin).json()["created_at"])
    utc_now = datetime.now(timezone.utc).replace(tzinfo=None)
    assert abs((utc_now - created).total_seconds()) < 60
