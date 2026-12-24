"""Payments that survive failures: one test per line of the state table, plus crashes."""

import os
import random
import subprocess
import sys
import threading
import time
from datetime import timedelta

import httpx
import pytest
import uvicorn
from helpers import setup_shop, with_key
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.audit.models import AuditLog
from app.db import engine
from app.inventory.models import Stock, StockMovement
from app.orders.models import Order, OrderItem
from app.payments import provider, service
from app.payments.fake_provider import create_app
from app.payments.models import PaymentAttempt


@pytest.fixture(scope="module")
def provider_url():
    server = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=0, log_level="critical"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started:
        assert time.monotonic() < deadline, "fake provider did not start"
        time.sleep(0.02)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    thread.join(timeout=10)


class Provider:
    def __init__(self, url):
        self.http = httpx.Client(base_url=url, trust_env=False)

    def control(self, **settings):
        self.http.post("/_control", json=settings).raise_for_status()

    def charged(self):
        return self.http.get("/_ledger").json()["charged"]

    def charge_calls(self):
        return self.http.get("/_ledger").json()["charge_calls"]


@pytest.fixture
def fake(provider_url, monkeypatch):
    monkeypatch.setenv("PAYMENT_PROVIDER_URL", provider_url)
    monkeypatch.setenv("PAYMENT_TIMEOUT_SECONDS", "1")  # the fake hangs 1.5 s
    monkeypatch.setenv("PAYMENT_RETRY_BASE_SECONDS", "60")  # retries are due only when a test says so
    monkeypatch.setenv("PAYMENT_CIRCUIT_THRESHOLD", "1000")  # the breaker has its own tests
    result = Provider(provider_url)
    result.http.post("/_reset").raise_for_status()
    yield result
    result.http.close()


@pytest.fixture
def shop(client, register):
    """A company with 10 units of one product."""

    class Shop:
        headers = register("Noor", "admin@noor.example.com")

        def __init__(self):
            self.warehouse_id, products = setup_shop(client, self.headers, {"A-1": 10})
            self.product_id = products["A-1"]

        def order(self, token="tok_ok", quantity=2, key=None):
            body = {
                "warehouse_id": self.warehouse_id,
                "payment_token": token,
                "items": [{"product_id": self.product_id, "quantity": quantity}],
            }
            response = client.post("/orders", json=body, headers=with_key(self.headers, key))
            assert response.status_code == 201, response.text
            return response.json()["id"]

        def status(self, order_id):
            return client.get(f"/orders/{order_id}", headers=self.headers).json()["status"]

        def resolve(self, order_id, outcome, headers=None):
            return client.post(
                f"/orders/{order_id}/resolve", json={"outcome": outcome}, headers=headers or self.headers
            )

    return Shop()


def stock():
    with Session(engine) as db:
        return db.scalar(select(Stock.quantity))


def releases():
    with Session(engine) as db:
        return db.scalar(select(func.count()).select_from(StockMovement).where(StockMovement.reason == "release"))


def attempt():
    with Session(engine) as db:
        row = db.scalar(select(PaymentAttempt))
        db.expunge(row)
        return row


def change_attempts(**values):
    with Session(engine) as db:
        db.execute(update(PaymentAttempt).values(**values))
        db.commit()


def make_due():
    change_attempts(next_run_at=func.now())


def expire_lease():
    change_attempts(lease_expires_at=func.now() - text("interval '1 second'"), next_run_at=func.now())


class Crash(Exception):
    pass


def crash():
    raise Crash()


# ---------------------------------------------------------------- the state table


def test_order_is_pending_and_the_request_never_calls_the_provider(fake, shop):
    fake.control(hang_seconds=10)
    started = time.monotonic()
    order_id = shop.order("tok_charge_then_timeout")

    assert time.monotonic() - started < 1
    assert shop.status(order_id) == "payment_pending"
    assert (attempt().status, fake.charge_calls(), stock()) == ("pending", 0, 8)


def test_success_makes_the_order_paid_and_the_stock_stays_taken(fake, shop):
    order_id = shop.order("tok_ok")
    assert service.run_pending() == 1

    assert shop.status(order_id) == "paid"
    assert (attempt().status, len(fake.charged()), stock(), releases()) == ("succeeded", 1, 8, 0)


def test_decline_fails_the_order_and_releases_the_stock_once(fake, shop):
    order_id = shop.order("tok_decline")
    service.run_pending()
    make_due()
    assert service.run_pending() == 0  # final: never picked up again

    assert shop.status(order_id) == "payment_failed"
    assert (attempt().status, stock(), releases()) == ("declined", 10, 1)


def test_charge_succeeded_but_the_answer_was_lost(fake, shop):
    order_id = shop.order("tok_charge_then_timeout")
    service.run_pending()
    assert (shop.status(order_id), attempt().status, stock()) == ("payment_pending", "sent", 8)
    assert len(fake.charged()) == 1  # the money is taken, we just do not know it yet

    make_due()
    service.run_pending()

    assert shop.status(order_id) == "paid"
    assert (len(fake.charged()), fake.charge_calls(), stock(), releases()) == (1, 1, 8, 0)


def test_request_that_charged_nothing_is_voided_then_failed(fake, shop):
    order_id = shop.order("tok_timeout_no_charge")
    service.run_pending()
    assert (shop.status(order_id), attempt().status, stock()) == ("payment_pending", "sent", 8)

    make_due()
    service.run_pending()

    assert shop.status(order_id) == "payment_failed"
    assert (attempt().status, stock(), releases()) == ("voided", 10, 1)
    # The original request arrives late: the provider must refuse it.
    late = provider.charge(attempt().reference, attempt().amount, "tok_ok")
    assert late == "voided" and fake.charged() == []


def test_processing_keeps_waiting(fake, shop):
    order_id = shop.order("tok_timeout_no_charge")
    service.run_pending()
    fake.control(status="processing")
    make_due()
    service.run_pending()

    assert (shop.status(order_id), attempt().status, stock()) == ("payment_pending", "sent", 8)


def test_not_found_but_void_says_it_already_succeeded(fake, shop):
    order_id = shop.order("tok_charge_then_timeout")
    service.run_pending()
    fake.control(status="not_found")  # the status endpoint lags behind the charge
    make_due()
    service.run_pending()

    assert shop.status(order_id) == "paid"
    assert (len(fake.charged()), stock()) == (1, 8)


def test_provider_down_ends_in_review_only_by_the_time_limit(fake, shop, monkeypatch):
    monkeypatch.setenv("PAYMENT_MAX_TRIES", "3")
    order_id = shop.order("tok_timeout_no_charge")
    service.run_pending()  # sent, answer lost
    fake.control(status="503", void="503")
    for _ in range(3):
        make_due()
        assert service.run_pending() == 1
    assert (shop.status(order_id), attempt().tries) == ("payment_pending", 1)  # the outage used no try

    change_attempts(sent_at=func.now() - timedelta(hours=1), next_run_at=func.now())
    service.run_pending()

    assert (shop.status(order_id), attempt().status, stock(), releases()) == ("payment_review", "needs_review", 8, 0)


def test_too_many_unclear_answers_end_in_review_with_the_stock_still_reserved(fake, shop, monkeypatch):
    monkeypatch.setenv("PAYMENT_MAX_TRIES", "3")
    order_id = shop.order("tok_timeout_no_charge")
    fake.control(status="processing")
    for _ in range(3):
        make_due()
        assert service.run_pending() == 1

    assert shop.status(order_id) == "payment_review"
    assert (attempt().status, attempt().tries, stock(), releases()) == ("needs_review", 3, 8, 0)
    make_due()
    assert service.run_pending() == 0 and fake.charged() == []


def test_the_time_limit_also_leads_to_review(fake, shop):
    order_id = shop.order("tok_timeout_no_charge")
    service.run_pending()
    fake.control(status="processing")
    change_attempts(sent_at=func.now() - timedelta(hours=1), next_run_at=func.now())
    service.run_pending()

    assert shop.status(order_id) == "payment_review"


# ---------------------------------------------------------------- 503: explicitly not executed


def test_one_503_then_success_keeps_the_order(fake, shop):
    order_id = shop.order("tok_503_once")
    service.run_pending()
    assert (shop.status(order_id), attempt().status, stock()) == ("payment_pending", "pending", 8)
    assert service.run_pending() == 0  # waits for the backoff, does not hammer the provider

    make_due()
    service.run_pending()

    assert shop.status(order_id) == "paid"
    assert (fake.charge_calls(), len(fake.charged()), stock(), releases()) == (2, 1, 8, 0)


def test_503_never_uses_up_tries_and_expires_into_void_not_review(fake, shop, monkeypatch):
    monkeypatch.setenv("PAYMENT_MAX_TRIES", "3")
    order_id = shop.order("tok_503")
    for _ in range(5):
        make_due()
        assert service.run_pending() == 1
    assert (shop.status(order_id), attempt().status, attempt().tries, stock()) == ("payment_pending", "pending", 0, 8)

    change_attempts(created_at=func.now() - timedelta(hours=1), next_run_at=func.now())
    service.run_pending()

    assert shop.status(order_id) == "payment_failed"
    assert (attempt().status, fake.charge_calls()) == ("voided", 5)
    assert (fake.charged(), stock(), releases()) == ([], 10, 1)


def test_an_expired_attempt_that_was_charged_after_all_becomes_paid(fake, shop):
    order_id = shop.order("tok_charge_then_503")
    service.run_pending()
    change_attempts(created_at=func.now() - timedelta(hours=1), next_run_at=func.now())
    service.run_pending()

    assert shop.status(order_id) == "paid"
    assert (len(fake.charged()), stock(), releases()) == (1, 8, 0)


def test_charged_but_answered_503_is_not_charged_twice(fake, shop):
    order_id = shop.order("tok_charge_then_503")
    service.run_pending()
    assert (attempt().status, len(fake.charged())) == ("pending", 1)

    make_due()
    service.run_pending()  # sends the same reference again; the provider recognises it

    assert shop.status(order_id) == "paid"
    assert (fake.charge_calls(), len(fake.charged()), stock()) == (2, 1, 8)


def test_provider_unreachable_is_retried_not_failed(fake, shop, monkeypatch, provider_url):
    order_id = shop.order("tok_ok")
    monkeypatch.setenv("PAYMENT_PROVIDER_URL", "http://127.0.0.1:1")  # nothing listens there
    service.run_pending()
    assert (shop.status(order_id), attempt().status) == ("payment_pending", "pending")

    monkeypatch.setenv("PAYMENT_PROVIDER_URL", provider_url)
    make_due()
    service.run_pending()
    assert shop.status(order_id) == "paid"


def test_the_time_limit_counts_from_the_first_send(fake, shop):
    shop.order("tok_503")
    service.run_pending()
    first_sent = attempt().sent_at
    make_due()
    service.run_pending()

    assert attempt().sent_at == first_sent and fake.charge_calls() == 2


# ---------------------------------------------------------------- crashes, leases, concurrency


def test_worker_dies_after_marking_sent_and_before_calling(fake, shop):
    order_id = shop.order("tok_ok")
    with pytest.raises(Crash):
        service.process_one(before_call=crash)
    assert (attempt().status, fake.charge_calls()) == ("sent", 0)
    assert not service.process_one()  # the dead worker's lease is still valid

    expire_lease()
    service.run_pending()

    # We cannot know the call never left, so the reference is voided. Nobody is charged.
    assert shop.status(order_id) == "payment_failed"
    assert (fake.charged(), stock(), releases()) == ([], 10, 1)


def test_worker_dies_after_the_call_and_before_recording(fake, shop):
    order_id = shop.order("tok_ok")
    with pytest.raises(Crash):
        service.process_one(after_call=crash)
    assert (attempt().status, len(fake.charged())) == ("sent", 1)

    expire_lease()
    service.run_pending()

    assert shop.status(order_id) == "paid"
    assert (len(fake.charged()), fake.charge_calls(), stock()) == (1, 1, 8)


def test_a_worker_that_lost_its_lease_cannot_write(fake, shop):
    order_id = shop.order("tok_ok")

    def taken_over_while_stalled():
        expire_lease()
        fake.control(status="503")  # the new owner learns nothing, so the attempt stays "sent"
        assert service.process_one()

    service.process_one(after_call=taken_over_while_stalled)  # it holds "succeeded" but lost the claim

    assert (shop.status(order_id), attempt().status, attempt().claim_number) == ("payment_pending", "sent", 2)
    fake.control()
    make_due()
    service.run_pending()
    assert shop.status(order_id) == "paid" and len(fake.charged()) == 1


def test_a_stalled_worker_that_charges_late_is_stopped_by_the_void(fake, shop):
    order_id = shop.order("tok_ok")

    def taken_over_before_the_call():
        expire_lease()
        assert service.process_one()  # status: not found, void, fail

    service.process_one(before_call=taken_over_before_the_call)  # now the old worker calls charge

    assert shop.status(order_id) == "payment_failed"
    assert (fake.charged(), stock(), releases()) == ([], 10, 1)


def test_a_hanging_provider_call_does_not_block_other_orders_of_the_product(fake, shop, client):
    fake.control(hang_seconds=3)
    shop.order("tok_charge_then_timeout")
    calling = threading.Event()
    worker = threading.Thread(target=service.process_one, kwargs={"before_call": calling.set})
    worker.start()
    assert calling.wait(10)

    started = time.monotonic()
    shop.order("tok_ok")
    elapsed = time.monotonic() - started
    still_calling = worker.is_alive()
    worker.join()

    assert still_calling and elapsed < 0.8


def test_two_workers_never_charge_the_same_order_twice(fake, shop):
    for _ in range(5):
        shop.order("tok_ok", quantity=1)
    workers = [threading.Thread(target=service.run_pending) for _ in range(4)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()

    assert (len(fake.charged()), len(set(fake.charged())), fake.charge_calls()) == (5, 5, 5)


def test_repeating_the_order_request_creates_no_second_attempt(fake, shop):
    first = shop.order("tok_ok", key="key-1")
    service.run_pending()
    assert shop.order("tok_ok", key="key-1") == first
    assert service.run_pending() == 0 and len(fake.charged()) == 1


def test_retry_delay_doubles_is_capped_and_has_jitter(monkeypatch):
    monkeypatch.setenv("PAYMENT_RETRY_BASE_SECONDS", "5")
    for tries, full in [(1, 5), (2, 10), (4, 40), (20, 300)]:
        delays = [service.backoff_seconds(tries) for _ in range(200)]
        assert full * 0.5 <= min(delays) and max(delays) <= full
        assert max(delays) - min(delays) > full * 0.25  # actually spread out


# ---------------------------------------------------------------- people


def to_review(fake, shop, monkeypatch, token):
    monkeypatch.setenv("PAYMENT_MAX_TRIES", "1")
    order_id = shop.order(token)
    service.run_pending()
    assert shop.status(order_id) == "payment_review"
    return order_id


def test_admin_resolves_a_real_charge_as_paid_only(fake, shop, monkeypatch):
    order_id = to_review(fake, shop, monkeypatch, "tok_charge_then_timeout")

    assert shop.resolve(order_id, "failed").status_code == 409  # the money was taken
    assert shop.resolve(order_id, "paid").json()["status"] == "paid"
    assert shop.resolve(order_id, "paid").status_code == 409  # already closed
    with Session(engine) as db:  # who decided, once: the refused tries write nothing
        [entry] = db.scalars(select(AuditLog))
        assert (entry.action, entry.note) == ("payment.resolved", f"order {order_id} resolved as paid; the provider said succeeded")
    assert (stock(), releases()) == (8, 0)


def test_admin_fails_an_uncharged_order_only_after_void(fake, shop, monkeypatch):
    order_id = to_review(fake, shop, monkeypatch, "tok_timeout_no_charge")

    assert shop.resolve(order_id, "paid").status_code == 409  # no successful charge
    fake.control(void="503")
    assert shop.resolve(order_id, "failed").status_code == 503  # no void, no failure
    assert (shop.status(order_id), stock()) == ("payment_review", 8)
    fake.control()
    assert shop.resolve(order_id, "failed").json()["status"] == "payment_failed"
    assert (stock(), releases()) == (10, 1)


def test_orders_are_private_and_only_admins_resolve(fake, shop, client, register, monkeypatch):
    order_id = to_review(fake, shop, monkeypatch, "tok_timeout_no_charge")
    quds = register("Quds", "admin@quds.example.com")

    assert client.get(f"/orders/{order_id}", headers=quds).status_code == 404
    assert shop.resolve(order_id, "failed", headers=quds).status_code == 404
    with Session(engine) as db:
        db.execute(text("UPDATE memberships SET role = 'manager'"))
        db.commit()
    assert shop.resolve(order_id, "failed").status_code == 403


# ---------------------------------------------------------------- demo and invariants


def test_demo_kill_the_worker_after_the_payment_succeeded_but_before_it_answered(fake, shop, monkeypatch):
    """Real process, real kill: the charge is taken, the answer is still on its way, the worker dies."""
    fake.control(hang_seconds=5)
    order_id = shop.order("tok_charge_then_timeout")
    env = {**os.environ, "PAYMENT_TIMEOUT_SECONDS": "30", "PAYMENT_LEASE_SECONDS": "3"}
    worker = subprocess.Popen(
        [sys.executable, "-m", "app.payments.worker"], env=env, cwd=os.getcwd(),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 60
        while not fake.charged():
            assert time.monotonic() < deadline, "the worker never charged"
            time.sleep(0.02)
    finally:
        worker.kill()
        worker.wait()
    assert (shop.status(order_id), attempt().status) == ("payment_pending", "sent")

    deadline = time.monotonic() + 60
    while not service.process_one():  # the second worker: waits for the dead one's lease
        assert time.monotonic() < deadline, "the abandoned attempt was never picked up"
        time.sleep(0.2)

    assert shop.status(order_id) == "paid"
    assert (len(fake.charged()), fake.charge_calls(), stock(), releases()) == (1, 1, 8, 0)


def test_mixed_faults_keep_money_and_stock_consistent(fake, shop):
    tokens = ["tok_ok", "tok_decline", "tok_503_once", "tok_charge_then_503", "tok_charge_then_timeout"]
    chooser = random.Random(7)
    chosen = tokens + [chooser.choice(tokens) for _ in range(5)]
    for token in chosen:
        shop.order(token, quantity=1)

    for _ in range(3):  # first calls, then the retries
        make_due()
        service.run_pending()

    with Session(engine) as db:
        rows = db.execute(
            select(Order.status, PaymentAttempt.reference)
            .join(PaymentAttempt, PaymentAttempt.order_id == Order.id)
        ).all()
        sold = db.scalar(
            select(func.coalesce(func.sum(OrderItem.quantity), 0))
            .join(Order, Order.id == OrderItem.order_id)
            .where(Order.status != "payment_failed")
        )
    charged = fake.charged()
    assert {status for status, _ in rows} <= {"paid", "payment_failed"}
    assert sorted(charged) == sorted(ref for status, ref in rows if status == "paid")  # once each, only paid
    assert stock() == 10 - sold
