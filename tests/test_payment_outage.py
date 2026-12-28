"""A long provider outage: nothing goes to manual review, nothing is charged twice, orders complete."""

import logging

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session
from test_payments import attempt, change_attempts, fake, make_due, provider_url, releases, shop, stock  # noqa: F401

from app.db import engine
from app.orders.models import Order
from app.payments import circuit, service
from app.payments.models import PaymentAttempt, PaymentCircuit


def configure(monkeypatch, spread="0"):
    monkeypatch.setenv("PAYMENT_CIRCUIT_THRESHOLD", "3")
    monkeypatch.setenv("PAYMENT_CIRCUIT_OPEN_SECONDS", "60")
    monkeypatch.setenv("PAYMENT_RESUME_SPREAD_SECONDS", spread)


def pause_over():
    """Time passes: the circuit's pause ends."""
    with Session(engine) as db:
        db.execute(update(PaymentCircuit).values(open_until=func.now() - text("interval '1 second'")))
        db.commit()


def circuit_open():
    with Session(engine) as db:
        return db.get(PaymentCircuit, 1).opened_at is not None


def order_statuses():
    with Session(engine) as db:
        return sorted(db.scalars(select(Order.status)))


def attempts():
    with Session(engine) as db:
        return db.execute(select(PaymentAttempt.status, PaymentAttempt.tries)).all()


def post(client, shop, key):
    body = {
        "warehouse_id": shop.warehouse_id,
        "payment_token": "tok_ok",
        "items": [{"product_id": shop.product_id, "quantity": 1}],
    }
    return client.post("/orders", json=body, headers={**shop.headers, "Idempotency-Key": key})


def test_long_outage_then_recovery_pays_every_order_once(fake, shop, client, monkeypatch, caplog):
    configure(monkeypatch)
    for i in range(8):
        assert post(client, shop, f"order-{i}").status_code == 201
    fake.control(charge="503", status="503", void="503")

    with caplog.at_level(logging.ERROR):
        assert service.run_pending() == 3  # three failures open the circuit, then silence
        assert circuit_open() and fake.charge_calls() == 3
        for _ in range(20):  # far more rounds than PAYMENT_MAX_TRIES (8)
            pause_over()
            make_due()
            assert service.run_pending() == 1  # exactly one probe per pause

    assert fake.charge_calls() == 23
    assert set(attempts()) == {("pending", 0)}  # the outage cost the orders nothing
    assert order_statuses() == ["payment_pending"] * 8
    assert [r.message for r in caplog.records if "ALERT" in r.message].__len__() == 1

    # A new order is refused while paused and reserves nothing; an old one is still answered.
    refused = post(client, shop, "new-order")
    assert refused.status_code == 503 and int(refused.headers["retry-after"]) > 0
    assert stock() == 2
    assert post(client, shop, "order-0").headers["idempotent-replayed"] == "true"

    fake.control()  # the provider is back
    pause_over()
    service.run_pending()

    assert not circuit_open()
    assert order_statuses() == ["paid"] * 8
    assert (len(fake.charged()), len(set(fake.charged())), stock(), releases()) == (8, 8, 2, 0)


def test_new_orders_are_accepted_again_once_the_pause_ends(fake, shop, client, monkeypatch):
    """Otherwise an open circuit with no waiting work could never be probed: a deadlock."""
    configure(monkeypatch)
    for i in range(3):
        post(client, shop, f"order-{i}")
    fake.control(charge="503")
    service.run_pending()
    assert post(client, shop, "late").status_code == 503

    pause_over()

    assert post(client, shop, "late").status_code == 201  # the same key was not burnt


def test_backlog_is_resumed_gradually(fake, shop, client, monkeypatch):
    configure(monkeypatch, spread="600")
    for i in range(8):
        post(client, shop, f"order-{i}")
    fake.control(charge="503")
    service.run_pending()
    fake.control()
    pause_over()
    service.run_pending()  # the probe succeeds; the rest are scheduled over 10 minutes

    with Session(engine) as db:
        delays = db.scalars(
            select(func.extract("epoch", PaymentAttempt.next_run_at - func.now())).where(
                PaymentAttempt.status == "pending"
            )
        ).all()
    assert len(delays) >= 6 and max(delays) - min(delays) > 100 and max(delays) <= 600


def test_probing_a_timed_out_attempt_does_not_push_it_into_review(fake, shop, monkeypatch):
    configure(monkeypatch)
    monkeypatch.setenv("PAYMENT_CIRCUIT_THRESHOLD", "1")
    monkeypatch.setenv("PAYMENT_MAX_TRIES", "3")
    order_id = shop.order("tok_timeout_no_charge")
    fake.control(status="503")
    service.run_pending()  # the timeout opens the circuit
    for _ in range(6):
        pause_over()
        service.run_pending()

    assert (shop.status(order_id), attempt().status, attempt().tries) == ("payment_pending", "sent", 1)


def test_recovery_does_not_wait_for_rows_locked_by_other_workers(fake, shop, monkeypatch):
    """Two workers recording at once must not deadlock: one holds its attempt and wants the circuit row,
    the other holds the circuit row and reschedules the backlog."""
    configure(monkeypatch)
    shop.order("tok_ok")
    with Session(engine) as db:
        db.execute(update(PaymentCircuit).values(opened_at=func.now(), open_until=func.now(), failures=3))
        db.commit()

    with Session(engine) as other_worker, Session(engine) as db:
        other_worker.scalars(select(PaymentAttempt).with_for_update()).all()
        db.execute(text("SET LOCAL lock_timeout = '2s'"))  # fail instead of hanging
        circuit.note(db, healthy=True)
        db.commit()

    assert not circuit_open()


@pytest.mark.parametrize(
    "token,broken,final",
    [
        ("tok_charge_then_timeout", {"status": "503"}, "paid"),  # the status question is refused
        ("tok_timeout_no_charge", {"void": "503"}, "payment_failed"),  # "not found", then the void is refused
    ],
)
def test_a_503_while_asking_uses_no_try(fake, shop, monkeypatch, token, broken, final):
    monkeypatch.setenv("PAYMENT_CIRCUIT_THRESHOLD", "1000")
    monkeypatch.setenv("PAYMENT_MAX_TRIES", "2")
    order_id = shop.order(token)
    service.run_pending()  # the charge is sent and its answer is lost

    fake.control(**broken)
    for _ in range(4):
        make_due()
        service.run_pending()
    assert (shop.status(order_id), attempt().status, attempt().tries) == ("payment_pending", "sent", 1)

    fake.control()
    make_due()
    service.run_pending()
    assert shop.status(order_id) == final
    assert fake.charge_calls() == 1


@pytest.mark.parametrize("outcome", ["paid", "failed"])
def test_admin_resolve_during_an_outage_changes_nothing(fake, shop, client, monkeypatch, outcome):
    monkeypatch.setenv("PAYMENT_MAX_TRIES", "1")
    order_id = shop.order("tok_charge_then_timeout")
    service.run_pending()
    assert shop.status(order_id) == "payment_review"
    fake.control(status="503", void="503")

    response = client.post(f"/orders/{order_id}/resolve", json={"outcome": outcome}, headers=shop.headers)

    assert response.status_code == 503
    assert (shop.status(order_id), releases()) == ("payment_review", 0)


def test_an_outage_longer_than_the_deadline_keeps_the_stock_until_the_provider_confirms(fake, shop, client, monkeypatch):
    """Nothing is given back on the clock alone (ADR 0027): first the provider must confirm that the charge is void."""
    configure(monkeypatch)
    for i in range(3):
        assert post(client, shop, f"order-{i}").status_code == 201
    fake.control(charge="503", status="503", void="503")
    service.run_pending()
    change_attempts(created_at=func.now() - text("interval '3 hours'"))  # the deadline is 30 minutes
    for _ in range(3):
        pause_over()
        make_due()
        service.run_pending()
    assert order_statuses() == ["payment_pending"] * 3 and stock() == 7 and releases() == 0

    fake.control(charge=None, status=None, void=None)
    for _ in range(4):
        pause_over()
        make_due()
        service.run_pending()
    assert order_statuses() == ["payment_failed"] * 3 and stock() == 10
    assert releases() == 3 and fake.charged() in ({}, [], 0)  # once each, and nobody paid
