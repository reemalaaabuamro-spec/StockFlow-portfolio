"""Provider webhooks: forged, duplicated, late, racing the worker, or contradicting us."""

import json
import threading
import time

import pytest
import uvicorn
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from test_payments import fake, make_due, provider_url, releases, shop, stock  # noqa: F401

from app.audit.models import AuditLog
from app.db import engine
from app.main import app
from app.payments import service, signing
from app.payments.models import PaymentAttempt, PaymentConflict, WebhookEvent

SECRET = "test-webhook-secret-0123456789abcdef"


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setenv("PAYMENT_WEBHOOK_SECRET", SECRET)


@pytest.fixture(scope="module")
def api_url():
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="critical"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started:
        assert time.monotonic() < deadline, "api did not start"
        time.sleep(0.02)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}/webhooks/payments"
    server.should_exit = True
    thread.join(timeout=10)


def the_attempt(order_id):
    with Session(engine) as db:
        row = db.scalar(select(PaymentAttempt).where(PaymentAttempt.order_id == order_id))
        db.expunge(row)
        return row


def post_signed(client, body: bytes, age=0, key=SECRET):
    timestamp = str(int(time.time()) - age)
    headers = {"X-Webhook-Timestamp": timestamp, "X-Webhook-Signature": signing.sign(key, timestamp, body)}
    return client.post("/webhooks/payments", content=body, headers=headers)


def deliver(client, order_id, outcome, event_id="evt-1", amount=None, **signature):
    row = the_attempt(order_id)
    event = {"event_id": event_id, "reference": row.reference, "outcome": outcome, "amount": str(amount or row.amount)}
    return post_signed(client, json.dumps(event).encode(), **signature)


def rows(model):
    with Session(engine) as db:
        return db.scalar(select(func.count()).select_from(model))


def test_forged_old_and_tampered_requests_change_nothing(fake, shop, client, monkeypatch):
    order_id = shop.order("tok_ok")

    assert client.post("/webhooks/payments", content=b"{}").status_code == 401
    assert deliver(client, order_id, "succeeded", key="x" * 40).status_code == 401
    assert deliver(client, order_id, "succeeded", age=400).status_code == 401
    assert deliver(client, order_id, "succeeded", age=-400).status_code == 401
    timestamp = str(int(time.time()))
    headers = {"X-Webhook-Timestamp": timestamp, "X-Webhook-Signature": signing.sign(SECRET, timestamp, b"one")}
    assert client.post("/webhooks/payments", content=b"two", headers=headers).status_code == 401
    assert (shop.status(order_id), rows(WebhookEvent)) == ("payment_pending", 0)

    monkeypatch.setenv("PAYMENT_WEBHOOK_TOLERANCE_SECONDS", "600")  # the window is a setting
    assert deliver(client, order_id, "succeeded", age=400).status_code == 200

    monkeypatch.setenv("PAYMENT_WEBHOOK_SECRET", "")
    assert deliver(client, order_id, "succeeded", key="").status_code == 503  # fails closed


@pytest.mark.parametrize("outcome,status,left", [("succeeded", "paid", 8), ("declined", "payment_failed", 10)])
def test_settles_once_however_often_it_arrives(fake, shop, client, outcome, status, left):
    order_id = shop.order("tok_ok")

    assert deliver(client, order_id, outcome).json() == {"result": "settled"}
    assert deliver(client, order_id, outcome).json() == {"result": "duplicate"}
    assert deliver(client, order_id, outcome, event_id="evt-2").json() == {"result": "already settled"}

    assert (shop.status(order_id), stock(), releases()) == (status, left, 1 if left == 10 else 0)
    assert service.run_pending() == 0  # nothing left for the worker


def test_simultaneous_duplicates_apply_once(fake, shop, api_url):
    order_id = shop.order("tok_ok")
    row = the_attempt(order_id)
    body = {"url": api_url, "reference": row.reference, "outcome": "declined", "amount": str(row.amount),
            "event_id": "evt-same", "copies": 10}

    responses = fake.http.post("/_webhook", json=body, timeout=60).json()["responses"]

    assert sorted(r[1]["result"] for r in responses) == ["duplicate"] * 9 + ["settled"]
    assert (shop.status(order_id), stock(), releases()) == ("payment_failed", 10, 1)


def test_a_crash_while_settling_loses_nothing(fake, shop, client, monkeypatch):
    order_id = shop.order("tok_ok")
    real = service.finish

    def die(*args):
        raise RuntimeError("process died")

    monkeypatch.setattr(service, "finish", die)
    assert deliver(client, order_id, "succeeded").status_code == 500  # the provider sends it again
    assert rows(WebhookEvent) == 0  # not remembered as handled

    monkeypatch.setattr(service, "finish", real)
    assert deliver(client, order_id, "succeeded").json() == {"result": "settled"}
    assert shop.status(order_id) == "paid"


def test_it_settles_an_order_waiting_for_review(fake, shop, client, monkeypatch):
    monkeypatch.setenv("PAYMENT_MAX_TRIES", "1")
    order_id = shop.order("tok_charge_then_timeout")
    service.run_pending()
    assert shop.status(order_id) == "payment_review"

    deliver(client, order_id, "succeeded")

    assert (shop.status(order_id), stock()) == ("paid", 8)


@pytest.mark.parametrize("token,outcome", [("tok_ok", "succeeded"), ("tok_decline", "declined")])
def test_webhook_arrives_while_the_worker_holds_the_answer(fake, shop, client, token, outcome):
    order_id = shop.order(token)

    service.process_one(after_call=lambda: deliver(client, order_id, outcome))

    assert shop.status(order_id) == ("paid" if outcome == "succeeded" else "payment_failed")
    assert releases() == (0 if outcome == "succeeded" else 1)


def test_workers_and_webhooks_racing_release_stock_exactly_once(fake, shop, api_url):
    orders = [shop.order("tok_decline", quantity=1) for _ in range(8)]
    attempts = [the_attempt(o) for o in orders]
    codes = []

    def send(row):
        body = {"url": api_url, "reference": row.reference, "outcome": "declined", "amount": str(row.amount)}
        codes.append(fake.http.post("/_webhook", json=body, timeout=60).json()["responses"][0][0])

    threads = [threading.Thread(target=service.run_pending) for _ in range(3)]
    threads += [threading.Thread(target=send, args=(row,)) for row in attempts]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert codes == [200] * 8
    assert [shop.status(o) for o in orders] == ["payment_failed"] * 8
    assert (stock(), releases(), rows(PaymentConflict)) == (10, 8, 0)


def test_success_after_void_with_the_stock_sold_to_someone_else_is_a_conflict(fake, shop, client):
    first = shop.order("tok_timeout_no_charge", quantity=2)
    service.run_pending()
    make_due()
    service.run_pending()  # not found, void, failed: the stock is free again
    assert (shop.status(first), the_attempt(first).status, stock()) == ("payment_failed", "voided", 10)
    second = shop.order("tok_ok", quantity=10)  # another order buys everything
    service.run_pending()
    assert (shop.status(second), stock()) == ("paid", 0)
    releases_before = releases()

    assert deliver(client, first, "succeeded").json() == {"result": "conflict"}
    deliver(client, first, "succeeded", event_id="evt-2")  # said again: still one conflict

    assert shop.status(first) == "payment_conflict"
    assert (shop.status(second), the_attempt(second).status) == ("paid", "succeeded")  # untouched
    assert (stock(), releases(), rows(PaymentConflict)) == (0, releases_before, 1)
    assert the_attempt(first).status == "voided"  # history stays true

    [conflict] = client.get("/payment-conflicts", headers=shop.headers).json()
    assert (conflict["order_id"], conflict["created_by"]) == (first, "admin@noor.example.com")
    assert (conflict["reference"], conflict["amount"]) == (the_attempt(first).reference, "20.00")
    assert conflict["settled_at"] and conflict["webhook_at"] and conflict["closed"] is None
    assert conflict["items"] == [{"product_id": shop.product_id, "quantity": 2, "available": 0}]


def test_declined_for_a_paid_order_and_a_wrong_amount_are_conflicts(fake, shop, client):
    paid = shop.order("tok_ok")
    service.run_pending()
    deliver(client, paid, "declined")
    assert (shop.status(paid), stock(), releases()) == ("payment_conflict", 8, 0)

    other = shop.order("tok_ok")
    result = deliver(client, other, "succeeded", event_id="evt-9", amount="0.01").json()
    assert result == {"result": "conflict"}
    assert (shop.status(other), the_attempt(other).status) == ("payment_pending", "pending")
    assert rows(PaymentConflict) == 2


def test_unknown_reference_is_404_and_not_remembered(fake, shop, client):
    body = json.dumps({"event_id": "e", "reference": "pay_nope", "outcome": "succeeded", "amount": "1"}).encode()

    assert post_signed(client, body).status_code == 404
    assert rows(WebhookEvent) == 0


def test_closing_is_admin_only_private_and_audited(fake, shop, client, register):
    order_id = shop.order("tok_ok")
    service.run_pending()
    deliver(client, order_id, "declined")
    [conflict] = client.get("/payment-conflicts", headers=shop.headers).json()
    url = f"/payment-conflicts/{conflict['id']}/close"
    quds = register("Quds", "admin@quds.example.com")

    assert client.get("/payment-conflicts", headers=quds).json() == []
    assert client.post(url, json={"note": "x"}, headers=quds).status_code == 404
    assert client.post(url, json={"note": "   "}, headers=shop.headers).status_code == 422

    body = {"note": "Refunded in the provider dashboard", "decision": "cancel"}
    closed = client.post(url, json=body, headers=shop.headers).json()["closed"]
    assert (closed["by"], closed["note"]) == ("admin@noor.example.com", "Refunded in the provider dashboard")
    assert closed["at"]
    assert client.post(url, json={"note": "again", "decision": "continue"}, headers=shop.headers).status_code == 409
    assert rows(AuditLog) == 1
    assert client.get("/payment-conflicts", headers=shop.headers).json() == []
    assert len(client.get("/payment-conflicts?open_only=false", headers=shop.headers).json()) == 1
    assert shop.status(order_id) == "payment_failed"  # the decision moved it (ADR 0020)

    with Session(engine) as db:
        db.execute(text("UPDATE memberships SET role = 'manager'"))
        db.commit()
    assert client.get("/payment-conflicts", headers=shop.headers).status_code == 403
