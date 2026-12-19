"""Retrying the same order request must not create a second order or take stock twice."""

import time

from helpers import burst_responses, db_totals, setup_shop, with_key
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.auth.models import Organization
from app.db import engine
from app.orders import routes as order_routes
from app.orders.models import IdempotencyKey


def shop(client, register, quantity=10):
    headers = register("Noor", "admin@noor.example.com")
    warehouse_id, products = setup_shop(client, headers, {"A-1": quantity})
    body = {"warehouse_id": warehouse_id, "payment_token": "tok_ok", "items": [{"product_id": products["A-1"], "quantity": 1}]}
    return headers, body, products["A-1"], warehouse_id


def test_same_key_twice_gives_the_same_order_and_takes_stock_once(client, register):
    headers, body, _, _ = shop(client, register)
    sent = with_key(headers, "key-1")

    first = client.post("/orders", json=body, headers=sent)
    second = client.post("/orders", json=body, headers=sent)

    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert "idempotent-replayed" not in first.headers
    assert second.headers["idempotent-replayed"] == "true"
    totals = db_totals()
    assert totals["orders"] == 1
    assert totals["stock"] == 9


def test_item_order_in_the_json_does_not_change_the_request(client, register):
    headers = register("Noor", "admin@noor.example.com")
    warehouse_id, products = setup_shop(client, headers, {"A-1": 5, "B-1": 5})
    a = {"product_id": products["A-1"], "quantity": 1}
    b = {"product_id": products["B-1"], "quantity": 2}
    sent = with_key(headers, "key-1")

    first = client.post("/orders", json={"warehouse_id": warehouse_id, "payment_token": "tok_ok", "items": [a, b]}, headers=sent)
    second = client.post("/orders", json={"warehouse_id": warehouse_id, "payment_token": "tok_ok", "items": [b, a]}, headers=sent)

    assert second.status_code == 201 and second.json() == first.json()
    assert db_totals()["orders"] == 1


def test_same_key_with_different_content_is_rejected(client, register):
    headers, body, product_id, warehouse_id = shop(client, register)
    sent = with_key(headers, "key-1")
    assert client.post("/orders", json=body, headers=sent).status_code == 201

    other = {"warehouse_id": warehouse_id, "payment_token": "tok_ok", "items": [{"product_id": product_id, "quantity": 5}]}
    response = client.post("/orders", json=other, headers=sent)

    assert response.status_code == 422
    totals = db_totals()
    assert totals["orders"] == 1
    assert totals["stock"] == 9  # the rejected request took nothing


def test_different_keys_make_different_orders(client, register):
    headers, body, _, _ = shop(client, register)

    one = client.post("/orders", json=body, headers=with_key(headers, "key-1")).json()
    two = client.post("/orders", json=body, headers=with_key(headers, "key-2")).json()

    assert one["id"] != two["id"]
    assert db_totals()["stock"] == 8


def test_missing_key_is_rejected(client, register):
    headers, body, _, _ = shop(client, register)
    assert client.post("/orders", json=body, headers=headers).status_code == 422
    assert db_totals()["orders"] == 0


def test_keys_are_scoped_per_company(client, register):
    noor = register("Noor", "admin@noor.example.com")
    quds = register("Quds", "admin@quds.example.com")
    warehouse_id, products = setup_shop(client, noor, {"A-1": 5})
    body = {"warehouse_id": warehouse_id, "payment_token": "tok_ok", "items": [{"product_id": products["A-1"], "quantity": 1}]}
    assert client.post("/orders", json=body, headers=with_key(noor, "same-key")).status_code == 201

    # Quds uses the same key text: it must not replay Noor's order or leak it.
    response = client.post("/orders", json=body, headers=with_key(quds, "same-key"))
    assert response.status_code == 404  # her own request ran, and her warehouse lookup failed
    assert "idempotent-replayed" not in response.headers


def test_failed_request_does_not_burn_the_key(client, register):
    headers, _, product_id, warehouse_id = shop(client, register, quantity=1)
    big = {"warehouse_id": warehouse_id, "payment_token": "tok_ok", "items": [{"product_id": product_id, "quantity": 5}]}
    sent = with_key(headers, "key-1")

    assert client.post("/orders", json=big, headers=sent).status_code == 409
    client.post(f"/warehouses/{warehouse_id}/receive", json={"product_id": product_id, "quantity": 10}, headers=headers)

    assert client.post("/orders", json=big, headers=sent).status_code == 201  # same key, now it works
    assert db_totals()["orders"] == 1


def test_retry_after_the_product_was_deleted_still_returns_the_original_order(client, register):
    headers, body, product_id, _ = shop(client, register)
    sent = with_key(headers, "key-1")
    first = client.post("/orders", json=body, headers=sent)

    client.delete(f"/products/{product_id}", headers=headers)

    again = client.post("/orders", json=body, headers=sent)
    assert again.status_code == 201 and again.json() == first.json()


def concurrent_same_key(headers, body, copies):
    responses = burst_responses(headers, [body] * copies, keys=["same-key"] * copies)
    return [(r.status_code, r.json()) for r in responses]


def test_simultaneous_requests_with_the_same_key_create_one_order(client, register):
    headers, body, _, _ = shop(client, register)

    results = concurrent_same_key(headers, body, 20)

    assert {status for status, _ in results} == {201}
    assert len({payload["id"] for _, payload in results}) == 1  # everyone got the same order
    totals = db_totals()
    assert totals["orders"] == 1
    assert totals["stock"] == 9


def test_the_race_test_really_detects_duplicates(client, register, monkeypatch):
    """Negative control: check-then-insert without waiting lets simultaneous attempts all run."""

    def naive_claim(db, org_id, key, digest):
        exists = db.scalar(select(IdempotencyKey.key).where(IdempotencyKey.key == key))
        if exists:
            return {"replayed": True}
        time.sleep(0.05)  # the gap between "not found" and "stored"
        return None  # nothing stored, nothing locked: everyone becomes the owner

    monkeypatch.setattr(order_routes, "claim_key", naive_claim)
    headers, body, _, _ = shop(client, register)

    concurrent_same_key(headers, body, 20)

    assert db_totals()["orders"] > 1, "naive claim was expected to create duplicates"


def test_retry_gives_up_with_409_when_the_first_attempt_is_stuck(client, register, monkeypatch):
    headers, body, _, _ = shop(client, register)
    monkeypatch.setattr(order_routes, "IDEMPOTENCY_WAIT_MS", 300)
    with Session(engine) as stuck:  # plays the first attempt: key claimed, transaction never finishes
        org_id = stuck.scalar(select(Organization.id))
        stuck.execute(insert(IdempotencyKey).values(organization_id=org_id, key="key-1", request_hash="x"))

        started = time.monotonic()
        response = client.post("/orders", json=body, headers=with_key(headers, "key-1"))

        assert response.status_code == 409
        assert response.headers["retry-after"] == "1"
        assert time.monotonic() - started < 3  # gave up quickly instead of hanging
        stuck.rollback()  # the first attempt dies

    assert client.post("/orders", json=body, headers=with_key(headers, "key-1")).status_code == 201
    assert db_totals()["orders"] == 1
