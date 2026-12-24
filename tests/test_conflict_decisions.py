"""Closing a payment conflict that holds its order: the admin continues or cancels it (ADR 0020)."""

import threading
import time
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session
from test_payments import fake, provider_url, releases, shop, stock  # noqa: F401
from test_payments import make_due as payment_due
from test_shipping import change_shipments, ledger, paid_order, shipment, shipping_env  # noqa: F401
from test_webhooks import api_url, deliver, secret  # noqa: F401

from app.audit.models import AuditLog
from app.db import engine
from app.inventory.models import StockMovement
from app.orders.models import Order
from app.payments import service as payments
from app.payments.models import PaymentConflict
from app.shipping import service as shipping


def taken():
    """Stock movements that took stock for an order."""
    with Session(engine) as db:
        return db.scalar(select(func.count()).select_from(StockMovement).where(StockMovement.reason == "order"))


def audit_actions():
    with Session(engine) as db:
        return list(db.scalars(select(AuditLog.action).order_by(AuditLog.id)))


def the_conflict(shop, client, open_only=True):
    [conflict] = client.get(f"/payment-conflicts?open_only={str(open_only).lower()}", headers=shop.headers).json()
    return conflict


def close(client, shop, conflict, decision=None, note="checked in the provider dashboard"):
    body = {"note": note} | ({"decision": decision} if decision else {})
    return client.post(f"/payment-conflicts/{conflict['id']}/close", json=body, headers=shop.headers)


def paid_after_void(shop, client, quantity=2):
    """We voided and failed the order (stock back), then the provider says the charge succeeded."""
    order_id = shop.order("tok_timeout_no_charge", quantity=quantity)
    payments.run_pending()
    payment_due()
    payments.run_pending()
    assert (shop.status(order_id), stock()) == ("payment_failed", 10)
    assert deliver(client, order_id, "succeeded").json() == {"result": "conflict"}
    return order_id


def declined_after_paid(shop, client):
    order_id = paid_order(shop)
    deliver(client, order_id, "declined")
    assert shop.status(order_id) == "payment_conflict"
    return order_id


# --- succeeded_after_failure --------------------------------------------------------------------


def test_continue_after_a_late_success_takes_the_stock_again_and_ships(fake, shop, client):
    order_id = paid_after_void(shop, client)
    before = taken()

    response = close(client, shop, the_conflict(shop, client), "continue")

    assert response.status_code == 200, response.text
    assert (response.json()["decision"], response.json()["closed"]["by"]) == ("continue", "admin@noor.example.com")
    assert (shop.status(order_id), stock(), taken()) == ("paid", 8, before + 1)
    assert shipping.run_pending() == 1
    assert shop.status(order_id) == "shipped"
    assert audit_actions() == ["payment_conflict.closed"]


def test_continue_without_the_stock_changes_nothing(fake, shop, client):
    order_id = paid_after_void(shop, client)
    other = shop.order("tok_ok", quantity=10)  # sold to someone else meanwhile
    payments.run_pending()
    before = taken()

    response = close(client, shop, the_conflict(shop, client), "continue")

    assert response.status_code == 409
    assert "Not enough stock" in response.json()["detail"]
    assert (shop.status(order_id), shop.status(other), stock(), taken()) == ("payment_conflict", "paid", 0, before)
    assert the_conflict(shop, client)["closed"] is None  # still open: receive stock, or cancel
    assert audit_actions() == []
    assert close(client, shop, the_conflict(shop, client), "cancel").status_code == 200


def test_cancel_after_a_late_success_leaves_the_stock_alone(fake, shop, client):
    order_id = paid_after_void(shop, client)
    before = (taken(), releases())

    assert close(client, shop, the_conflict(shop, client), "cancel").status_code == 200

    assert (shop.status(order_id), stock(), (taken(), releases())) == ("payment_failed", 10, before)
    assert shipping.run_pending() == 0
    assert ledger(fake)["create_calls"] == 0


# --- declined_after_success ---------------------------------------------------------------------


def test_continue_after_a_late_decline_ships_even_after_a_long_hold(fake, shop, client):
    order_id = declined_after_paid(shop, client)
    # held for two days: longer than the 24-hour shipping limit, which is not the shipment's fault
    change_shipments(queued_at=func.now() - timedelta(days=2))

    assert close(client, shop, the_conflict(shop, client), "continue").status_code == 200

    assert (shop.status(order_id), stock()) == ("paid", 8)
    assert shipping.run_pending() == 1
    assert (shop.status(order_id), shipment(order_id).status) == ("shipped", "created")


def test_cancel_after_a_late_decline_gives_the_stock_back_and_cancels_the_shipment(fake, shop, client):
    order_id = declined_after_paid(shop, client)

    assert close(client, shop, the_conflict(shop, client), "cancel").status_code == 200

    assert (shop.status(order_id), stock(), releases()) == ("payment_failed", 10, 1)
    assert shipment(order_id).status == "cancelled"
    assert shipping.run_pending() == 0
    assert ledger(fake)["create_calls"] == 0


@pytest.mark.parametrize(
    "goods,shipped_status",
    [("created", "shipped"), ("sent", "shipping_pending"), ("needs_review", "shipping_review")],
)
def test_a_decline_once_the_goods_may_have_left_can_only_continue(fake, shop, client, goods, shipped_status):
    order_id = declined_after_paid(shop, client)
    change_shipments(status=goods)
    conflict = the_conflict(shop, client)

    refused = close(client, shop, conflict, "cancel")

    assert refused.status_code == 409
    expected = "shipping review" if goods == "needs_review" else "shipping provider"
    assert expected in refused.json()["detail"]
    assert (shop.status(order_id), stock(), releases(), shipment(order_id).status) == ("payment_conflict", 8, 0, goods)
    assert close(client, shop, conflict, "continue").status_code == 200
    assert (shop.status(order_id), shipment(order_id).status) == (shipped_status, goods)


# --- what may be decided ------------------------------------------------------------------------


def test_a_decision_is_required_exactly_when_the_order_is_held(fake, shop, client):
    held = declined_after_paid(shop, client)
    mismatch = shop.order("tok_ok")
    deliver(client, mismatch, "succeeded", event_id="evt-9", amount="0.01")
    held_conflict, mismatch_conflict = client.get("/payment-conflicts", headers=shop.headers).json()

    assert close(client, shop, held_conflict).status_code == 422
    assert close(client, shop, mismatch_conflict, "continue").status_code == 422
    assert close(client, shop, held_conflict, "maybe").status_code == 422
    assert shop.status(held) == "payment_conflict"
    assert close(client, shop, mismatch_conflict).status_code == 200
    assert close(client, shop, mismatch_conflict).status_code == 409  # nothing to stop it but the closed check
    assert shop.status(mismatch) == "payment_pending"  # an amount mismatch never moved its order
    assert audit_actions() == ["payment_conflict.closed"]


def test_another_open_conflict_on_the_order_comes_first(fake, shop, client):
    order_id = declined_after_paid(shop, client)
    deliver(client, order_id, "succeeded", event_id="evt-2", amount="0.01")  # a second one, same order
    held, mismatch = client.get("/payment-conflicts", headers=shop.headers).json()
    assert (held["reason"], mismatch["reason"]) == ("declined_after_success", "amount_mismatch")

    response = close(client, shop, held, "cancel")

    assert response.status_code == 409
    assert f"#{mismatch['id']}" in response.json()["detail"]
    assert (shop.status(order_id), stock()) == ("payment_conflict", 8)
    assert close(client, shop, mismatch).status_code == 200
    assert close(client, shop, held, "cancel").status_code == 200
    assert shop.status(order_id) == "payment_failed"


def test_a_conflict_closed_before_decisions_can_be_decided_once(fake, shop, client):
    order_id = declined_after_paid(shop, client)
    with Session(engine) as db:  # how closing worked before ADR 0020: the order stayed held
        db.execute(update(PaymentConflict).values(closed_at=func.now()))
        db.commit()
    conflict = the_conflict(shop, client, open_only=False)
    assert (conflict["decision"], shop.status(order_id)) == (None, "payment_conflict")

    assert close(client, shop, conflict, "cancel").status_code == 200
    assert (shop.status(order_id), stock(), shipment(order_id).status) == ("payment_failed", 10, "cancelled")
    assert the_conflict(shop, client, open_only=False)["decision"] == "cancel"
    assert audit_actions() == ["payment_conflict.decided"]
    assert close(client, shop, conflict, "continue").status_code == 409
    assert (shop.status(order_id), stock()) == ("payment_failed", 10)


def test_an_old_closed_conflict_whose_order_moved_on_cannot_be_decided(fake, shop, client):
    order_id = paid_after_void(shop, client)
    with Session(engine) as db:
        db.execute(update(PaymentConflict).values(closed_at=func.now()))
        db.execute(update(Order).where(Order.id == order_id).values(status="payment_failed"))
        db.commit()

    response = close(client, shop, the_conflict(shop, client, open_only=False), "continue")

    assert response.status_code == 409
    assert (shop.status(order_id), stock()) == ("payment_failed", 10)


# --- races ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("decision", ["continue", "cancel"])
@pytest.mark.parametrize("make, outcome", [(paid_after_void, "succeeded"), (declined_after_paid, "declined")])
def test_the_same_answer_again_does_not_hold_a_decided_order(fake, shop, client, make, outcome, decision):
    order_id = make(shop, client)
    assert close(client, shop, the_conflict(shop, client), decision).status_code == 200
    decided = (shop.status(order_id), stock())

    again = deliver(client, order_id, outcome, event_id="evt-again")

    assert again.json() == {"result": "already decided"}
    assert (shop.status(order_id), stock()) == decided
    shipping.run_pending()
    assert shop.status(order_id) == ("shipped" if decision == "continue" else "payment_failed")


def test_the_same_answer_again_before_the_decision_keeps_one_open_conflict(fake, shop, client):
    order_id = declined_after_paid(shop, client)
    assert deliver(client, order_id, "declined", event_id="evt-again").json() == {"result": "conflict"}
    assert close(client, shop, the_conflict(shop, client), "continue").status_code == 200


def test_goods_shipped_during_the_hold_are_announced_once_on_continue(fake, shop, client):
    order_id = paid_order(shop)
    shipping.process_one(after_call=lambda: deliver(client, order_id, "declined"))
    shipping.run_pending()
    assert (shop.status(order_id), shipment(order_id).status) == ("payment_conflict", "created")
    assert ledger(fake)["notifications"] == {}

    assert close(client, shop, the_conflict(shop, client), "continue").status_code == 200
    shipping.run_pending()

    assert shop.status(order_id) == "shipped"
    assert list(ledger(fake)["notifications"].values()) == [order_id]


def test_closing_a_wrong_amount_after_two_days_still_ships(fake, shop, client):
    order_id = paid_order(shop)
    deliver(client, order_id, "succeeded", amount="1.00")
    change_shipments(queued_at=func.now() - timedelta(days=2))

    assert close(client, shop, the_conflict(shop, client)).status_code == 200
    shipping.run_pending()

    assert shop.status(order_id) == "shipped"


def test_ten_admins_deciding_at_once_decide_once(fake, shop, client, api_url):
    order_id = paid_after_void(shop, client)
    url = api_url.replace("/webhooks/payments", f"/payment-conflicts/{the_conflict(shop, client)['id']}/close")
    before = taken()
    start = threading.Barrier(10)
    answers = []

    def decide(decision):
        start.wait()
        response = httpx.post(url, json={"note": "me", "decision": decision}, headers=shop.headers, timeout=30)
        answers.append((response.status_code, decision))

    threads = [threading.Thread(target=decide, args=("continue" if i % 2 else "cancel",)) for i in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(code for code, _ in answers) == [200] + [409] * 9
    [winner] = [decision for code, decision in answers if code == 200]
    expected = {"continue": ("paid", 8, before + 1), "cancel": ("payment_failed", 10, before)}[winner]
    assert (shop.status(order_id), stock(), taken()) == expected
    assert audit_actions() == ["payment_conflict.closed"]


def test_ten_admins_closing_a_wrong_amount_at_once_close_it_once(fake, shop, client, api_url):
    order_id = shop.order("tok_ok")
    deliver(client, order_id, "succeeded", amount="0.01")
    url = api_url.replace("/webhooks/payments", f"/payment-conflicts/{the_conflict(shop, client)['id']}/close")
    start = threading.Barrier(10)
    codes = []

    def send():
        start.wait()  # no order moves here: only the attempt lock stops a second closing
        codes.append(httpx.post(url, json={"note": "me"}, headers=shop.headers, timeout=30).status_code)

    threads = [threading.Thread(target=send) for _ in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(codes) == [200] + [409] * 9
    assert audit_actions() == ["payment_conflict.closed"]


def test_the_shipping_worker_recording_meanwhile_neither_deadlocks_nor_is_overwritten(fake, shop, client, api_url):
    order_id = declined_after_paid(shop, client)
    change_shipments(status="sent")
    url = api_url.replace("/webhooks/payments", f"/payment-conflicts/{the_conflict(shop, client)['id']}/close")
    result = {}

    with Session(engine) as worker:  # does what shipping.record does: the shipment, then the order
        worker.execute(text("SET LOCAL lock_timeout = '10s'"))
        worker.execute(text("SELECT id FROM shipments WHERE order_id = :o FOR UPDATE"), {"o": order_id})
        thread = threading.Thread(
            target=lambda: result.update(
                response=httpx.post(url, json={"note": "n", "decision": "continue"}, headers=shop.headers, timeout=30)
            )
        )
        thread.start()
        deadline = time.monotonic() + 10
        while worker.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'")) == 0:
            assert time.monotonic() < deadline, "the close never waited for the shipment"
            time.sleep(0.02)
        # The close waits for the shipment. If it held the order already, this would deadlock.
        worker.execute(text("SELECT id FROM orders WHERE id = :o FOR UPDATE"), {"o": order_id})
        worker.execute(text("UPDATE shipments SET status = 'created' WHERE order_id = :o"), {"o": order_id})
        worker.commit()
    thread.join(timeout=30)

    assert result["response"].status_code == 200, result["response"].text
    # It decided on what the worker recorded, not on what it read before waiting.
    assert (shop.status(order_id), shipment(order_id).status) == ("shipped", "created")
