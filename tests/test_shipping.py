"""Shipping: a paid order is never cancelled, never forgotten and never sent twice."""

import subprocess
import sys
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session
from test_payments import fake, provider_url, releases, shop, stock  # noqa: F401
from test_webhooks import deliver, secret  # noqa: F401

from app.audit.models import AuditLog
from app.db import engine
from app.payments import service as payments
from app.payments.models import PaymentCircuit
from app.shipping import service
from app.shipping.models import OutboxMessage, Shipment


@pytest.fixture(autouse=True)
def shipping_env(monkeypatch, provider_url):
    monkeypatch.setenv("SHIPPING_PROVIDER_URL", provider_url)
    monkeypatch.setenv("SHIPPING_TIMEOUT_SECONDS", "1")  # the fake hangs 1.5 s
    monkeypatch.setenv("SHIPPING_RETRY_BASE_SECONDS", "60")
    monkeypatch.setenv("SHIPPING_CIRCUIT_THRESHOLD", "1000")


def paid_order(shop, quantity=2):
    order_id = shop.order("tok_ok", quantity=quantity)
    payments.run_pending()
    assert shop.status(order_id) == "paid"
    return order_id


def ledger(fake):
    return fake.http.get("/_shipping_ledger").json()


def shipment(order_id):
    with Session(engine) as db:
        row = db.scalar(select(Shipment).where(Shipment.order_id == order_id))
        db.expunge(row)
        return row


def change_shipments(**values):
    with Session(engine) as db:
        db.execute(update(Shipment).values(**values))
        db.commit()


def make_due():
    change_shipments(next_run_at=func.now())


def expire_lease():
    change_shipments(lease_expires_at=func.now() - text("interval '1 second'"), next_run_at=func.now())


class Crash(Exception):
    pass


def crash():
    raise Crash()


def test_a_paid_order_is_shipped_once_and_notified(fake, shop):
    order_id = paid_order(shop)

    assert service.run_pending() == 1
    assert service.run_pending() == 0

    assert shop.status(order_id) == "shipped"
    data = ledger(fake)
    assert list(data["shipments"]) == [shipment(order_id).reference]
    assert shipment(order_id).tracking_number == data["shipments"][shipment(order_id).reference]
    assert list(data["notifications"].values()) == [order_id]
    assert (stock(), releases()) == (8, 0)


def test_an_order_paid_by_webhook_is_also_queued(fake, shop, client):
    order_id = shop.order("tok_ok")
    deliver(client, order_id, "succeeded")

    service.run_pending()

    assert shop.status(order_id) == "shipped"


def test_timeout_after_creating_is_found_by_lookup(fake, shop):
    order_id = paid_order(shop)
    fake.control(shipping="create_then_timeout")
    service.run_pending()
    assert (shop.status(order_id), shipment(order_id).status) == ("shipping_pending", "sent")

    fake.control()
    make_due()
    service.run_pending()

    assert shop.status(order_id) == "shipped"
    assert (len(ledger(fake)["shipments"]), ledger(fake)["create_calls"]) == (1, 1)


def test_timeout_with_nothing_created_is_created_with_the_same_reference(fake, shop):
    order_id = paid_order(shop)
    fake.control(shipping="timeout_no_create")
    service.run_pending()
    assert ledger(fake)["shipments"] == {}

    fake.control()
    make_due()
    service.run_pending()

    assert shop.status(order_id) == "shipped"
    assert list(ledger(fake)["shipments"]) == [shipment(order_id).reference]


@pytest.mark.parametrize("moment", ["before_call", "after_call"])
def test_a_worker_dying_around_the_call_ships_once(fake, shop, moment):
    order_id = paid_order(shop)
    with pytest.raises(Crash):
        service.process_one(**{moment: crash})
    assert shipment(order_id).status == "sent"
    assert not service.process_one()  # the dead worker's lease is still valid

    expire_lease()
    service.run_pending()

    assert shop.status(order_id) == "shipped"
    assert (len(ledger(fake)["shipments"]), ledger(fake)["create_calls"]) == (1, 1)


def test_a_worker_that_lost_its_lease_cannot_write(fake, shop):
    order_id = paid_order(shop)

    def taken_over():
        expire_lease()
        fake.control(shipping="503")  # the new owner learns nothing
        assert service.process_one()

    service.process_one(after_call=taken_over)

    assert (shop.status(order_id), shipment(order_id).claim_number) == ("shipping_pending", 2)
    assert shipment(order_id).tracking_number is None


def test_long_outage_no_review_sales_continue_and_each_ships_once(fake, shop, monkeypatch):
    monkeypatch.setenv("SHIPPING_CIRCUIT_THRESHOLD", "3")
    monkeypatch.setenv("SHIPPING_RESUME_SPREAD_SECONDS", "0")
    orders = [paid_order(shop, quantity=1) for _ in range(5)]
    fake.control(shipping="503")

    def pause_over():
        with Session(engine) as db:
            db.execute(update(PaymentCircuit).where(PaymentCircuit.id == 2).values(open_until=func.now()))
            db.commit()

    service.run_pending()
    for _ in range(12):  # more rounds than SHIPPING_MAX_TRIES
        pause_over()
        make_due()
        service.run_pending()
    assert ledger(fake)["create_calls"] == 3 + 12  # one probe per pause
    assert {shop.status(o) for o in orders} <= {"paid", "shipping_pending"}  # waiting, none in review

    late = paid_order(shop, quantity=1)  # a shipping outage does not stop sales

    fake.control()
    pause_over()
    service.run_pending()

    assert [shop.status(o) for o in [*orders, late]] == ["shipped"] * 6
    data = ledger(fake)
    assert (len(data["shipments"]), len(data["notifications"])) == (6, 6)


def test_an_explicit_503_does_not_use_up_tries(fake, shop, monkeypatch):
    monkeypatch.setenv("SHIPPING_MAX_TRIES", "2")
    order_id = paid_order(shop)
    fake.control(shipping="503")
    for _ in range(4):
        make_due()
        service.run_pending()

    fake.control(shipping="timeout_no_create")  # the first try that counts
    make_due()
    service.run_pending()

    assert (shop.status(order_id), shipment(order_id).tries) == ("shipping_pending", 1)


def test_a_503_on_lookup_uses_no_try_and_never_creates(fake, shop, monkeypatch):
    monkeypatch.setenv("SHIPPING_MAX_TRIES", "2")
    order_id = paid_order(shop)
    fake.control(shipping="create_then_timeout")
    service.run_pending()

    fake.control(shipping="503")
    for _ in range(4):
        make_due()
        service.run_pending()
    assert (shop.status(order_id), shipment(order_id).status, shipment(order_id).tries) == ("shipping_pending", "sent", 1)
    assert ledger(fake)["create_calls"] == 1

    fake.control()
    make_due()
    service.run_pending()
    assert shop.status(order_id) == "shipped"


def test_unanswered_too_often_or_too_long_goes_to_review_without_cancelling(fake, shop, monkeypatch):
    monkeypatch.setenv("SHIPPING_MAX_TRIES", "2")
    silent = paid_order(shop)
    fake.control(shipping="timeout_no_create")
    service.run_pending()
    make_due()  # looked up, not found, created again: still no answer
    service.run_pending()
    assert (shop.status(silent), shipment(silent).status) == ("shipping_review", "needs_review")

    old = paid_order(shop)
    with Session(engine) as db:
        db.execute(
            update(Shipment).where(Shipment.order_id == old).values(queued_at=func.now() - timedelta(hours=25))
        )
        db.commit()
    service.run_pending()
    assert shop.status(old) == "shipping_review"
    assert (stock(), releases()) == (6, 0)  # still sold, nothing returned


def test_open_conflict_blocks_until_the_admin_closes_it(fake, shop, client):
    order_id = shop.order("tok_ok")
    deliver(client, order_id, "succeeded", event_id="bad", amount="0.01")  # conflict, nothing settled
    payments.run_pending()
    assert shop.status(order_id) == "paid"

    assert service.run_pending() == 0
    assert ledger(fake)["create_calls"] == 0

    [conflict] = client.get("/payment-conflicts", headers=shop.headers).json()
    client.post(f"/payment-conflicts/{conflict['id']}/close", json={"note": "amount checked"}, headers=shop.headers)
    service.run_pending()
    assert shop.status(order_id) == "shipped"


def test_payment_conflict_order_is_never_shipped(fake, shop, client):
    order_id = paid_order(shop)
    deliver(client, order_id, "declined")

    assert service.run_pending() == 0
    [conflict] = client.get("/payment-conflicts", headers=shop.headers).json()
    body = {"note": "not paid", "decision": "cancel"}
    assert client.post(f"/payment-conflicts/{conflict['id']}/close", json=body, headers=shop.headers).status_code == 200
    assert service.run_pending() == 0  # the shipment is cancelled, not only its order
    assert (shop.status(order_id), shipment(order_id).status, ledger(fake)["create_calls"]) == (
        "payment_failed", "cancelled", 0)


@pytest.mark.parametrize("first,shipped", [("create_then_timeout", 1), ("timeout_no_create", 0)])
def test_conflict_while_sent_looks_up_but_never_creates(fake, shop, client, first, shipped):
    order_id = paid_order(shop)
    fake.control(shipping=first)
    service.run_pending()
    calls = ledger(fake)["create_calls"]
    deliver(client, order_id, "declined")
    fake.control()
    make_due()
    service.run_pending()

    assert shop.status(order_id) == "payment_conflict"  # not overwritten by "shipped"
    assert (len(ledger(fake)["shipments"]), ledger(fake)["create_calls"]) == (shipped, calls)
    assert ledger(fake)["notifications"] == {}
    [conflict] = client.get("/payment-conflicts", headers=shop.headers).json()
    assert conflict["shipment"]["status"] == ("created" if shipped else "pending")


def test_admin_retry_is_private_admin_only_and_audited(fake, shop, client, register, monkeypatch):
    monkeypatch.setenv("SHIPPING_MAX_TRIES", "1")
    order_id = paid_order(shop)
    fake.control(shipping="create_then_timeout")
    service.run_pending()
    assert shop.status(order_id) == "shipping_review"
    url = f"/orders/{order_id}/shipping/retry"
    quds = register("Quds", "admin@quds.example.com")

    assert client.post(url, json={"note": "x"}, headers=quds).status_code == 404
    with Session(engine) as db:
        db.execute(text("UPDATE memberships SET role = 'manager'"))
        db.commit()
    assert client.post(url, json={"note": "x"}, headers=shop.headers).status_code == 403
    with Session(engine) as db:
        db.execute(text("UPDATE memberships SET role = 'admin'"))
        db.commit()

    assert client.post(url, json={"note": "provider is back"}, headers=shop.headers).status_code == 200
    assert client.post(url, json={"note": "again"}, headers=shop.headers).status_code == 409
    fake.control()
    service.run_pending()

    assert shop.status(order_id) == "shipped"
    assert ledger(fake)["create_calls"] == 1  # looked up, not created again
    with Session(engine) as db:
        assert db.scalar(select(AuditLog.note)) == "provider is back"


def test_a_failed_notification_is_retried_and_arrives_once(fake, shop):
    order_id = paid_order(shop)
    fake.control(notifications="503")
    service.run_pending()
    assert shop.status(order_id) == "shipped" and ledger(fake)["notifications"] == {}

    fake.control()
    with Session(engine) as db:
        db.execute(update(OutboxMessage).values(next_run_at=func.now()))
        db.commit()
    service.run_pending()
    service.run_pending()

    assert list(ledger(fake)["notifications"].values()) == [order_id]


def test_a_message_that_failed_a_thousand_times_does_not_stop_the_others(fake, shop, monkeypatch):
    monkeypatch.setenv("NOTIFICATION_MAX_TRIES", "10000")
    first = paid_order(shop)
    service.process_one()
    second = paid_order(shop)
    service.process_one()
    with Session(engine) as db:
        db.execute(update(OutboxMessage).where(OutboxMessage.order_id == first).values(tries=5000))
        db.commit()

    service.run_pending()

    assert sorted(ledger(fake)["notifications"].values()) == sorted([first, second])
    assert payments.backoff_seconds(5000) <= 300


def test_a_notification_that_keeps_failing_is_given_up_and_an_admin_can_send_it_again(fake, shop, client, monkeypatch):
    monkeypatch.setenv("NOTIFICATION_MAX_TRIES", "3")
    order_id = paid_order(shop)
    notification = lambda: client.get(f"/orders/{order_id}", headers=shop.headers).json()["notification"]  # noqa: E731
    retry = lambda: client.post(f"/orders/{order_id}/notification/retry", json={"note": "receiver fixed"}, headers=shop.headers)  # noqa: E731
    calls = []
    real = service.provider.notify
    monkeypatch.setattr(service.provider, "notify", lambda *args: calls.append(args) or real(*args))

    def rounds(number):
        for _ in range(number):
            with Session(engine) as db:
                db.execute(update(OutboxMessage).values(next_run_at=func.now()))
                db.commit()
            service.run_pending()

    assert notification() is None
    fake.control(notifications="503")
    service.run_pending()
    assert notification() == "pending" and retry().status_code == 409

    rounds(6)
    assert len(calls) == 3  # and not once more
    assert (notification(), shop.status(order_id)) == ("failed", "shipped")

    fake.control()
    rounds(1)
    assert notification() == "failed"  # it does not start again by itself
    assert retry().json()["notification"] == "pending"
    service.run_pending()

    assert notification() == "sent" and retry().status_code == 409
    assert list(ledger(fake)["notifications"].values()) == [order_id]
    with Session(engine) as db:
        assert list(db.execute(select(AuditLog.action, AuditLog.note))) == [("notification.retried", "receiver fixed")]


def test_demo_with_real_processes_and_real_kills(client):
    """scripts/demo_milestone3.py is acceptance criterion 9; it asserts its own totals."""
    result = subprocess.run(
        [sys.executable, "-m", "scripts.demo_milestone3"], capture_output=True, text=True, timeout=180
    )
    assert result.returncode == 0 and "DEMO PASSED" in result.stdout, result.stdout[-2000:] + result.stderr[-3000:]
