"""Overselling: concurrent orders must never take more stock than exists."""

import time

from helpers import burst, db_totals, setup_shop, with_key
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import engine
from app.inventory import service
from app.inventory.models import Stock
from app.orders.models import OrderItem


def test_100_orders_for_10_units_sell_exactly_10(client, register):
    headers = register("Noor", "admin@noor.example.com")
    warehouse_id, products = setup_shop(client, headers, {"A-1": 10})
    body = {"warehouse_id": warehouse_id, "payment_token": "tok_ok", "items": [{"product_id": products["A-1"], "quantity": 1}]}

    codes = burst(headers, [body] * 100)

    assert codes.count(201) == 10
    assert codes.count(409) == 90
    totals = db_totals()
    assert totals["stock"] == 0
    assert totals["orders"] == 10
    # 10 received - 10 sold: the movement history explains the final quantity.
    assert totals["moved"] == totals["stock"]


def test_failed_item_rolls_back_the_whole_order(client, register):
    headers = register("Noor", "admin@noor.example.com")
    warehouse_id, products = setup_shop(client, headers, {"A-1": 5, "B-1": 1})
    body = {
        "warehouse_id": warehouse_id,
        "payment_token": "tok_ok",
        "items": [
            {"product_id": products["A-1"], "quantity": 3},  # available
            {"product_id": products["B-1"], "quantity": 2},  # only 1 in stock
        ],
    }

    assert client.post("/orders", json=body, headers=with_key(headers)).status_code == 409

    totals = db_totals()
    assert totals["stock"] == 6  # A-1 was not decremented
    assert totals["moved"] == 6
    assert totals["orders"] == 0


def test_opposite_item_order_does_not_deadlock(client, register):
    headers = register("Noor", "admin@noor.example.com")
    warehouse_id, products = setup_shop(client, headers, {"A-1": 100, "B-1": 100})
    a = {"product_id": products["A-1"], "quantity": 1}
    b = {"product_id": products["B-1"], "quantity": 1}
    bodies = [{"warehouse_id": warehouse_id, "payment_token": "tok_ok", "items": [a, b] if i % 2 else [b, a]} for i in range(60)]

    codes = burst(headers, bodies)

    assert codes == [201] * 60  # no 500 from a deadlock
    assert db_totals()["stock"] == 200 - 120


def test_company_cannot_order_from_another_companys_warehouse_or_products(client, register):
    noor = register("Noor", "admin@noor.example.com")
    quds = register("Quds", "admin@quds.example.com")
    warehouse_id, products = setup_shop(client, noor, {"A-1": 5})
    body = {"warehouse_id": warehouse_id, "payment_token": "tok_ok", "items": [{"product_id": products["A-1"], "quantity": 1}]}

    assert client.post("/orders", json=body, headers=with_key(quds)).status_code == 404
    receive = {"product_id": products["A-1"], "quantity": 5}
    assert client.post(f"/warehouses/{warehouse_id}/receive", json=receive, headers=quds).status_code == 404
    assert db_totals()["stock"] == 5


def test_old_order_keeps_the_price_it_was_bought_at(client, register):
    headers = register("Noor", "admin@noor.example.com")
    warehouse_id, products = setup_shop(client, headers, {"A-1": 5})
    pid = products["A-1"]
    body = {"warehouse_id": warehouse_id, "payment_token": "tok_ok", "items": [{"product_id": pid, "quantity": 1}]}
    assert client.post("/orders", json=body, headers=with_key(headers)).status_code == 201

    client.put(f"/products/{pid}", json={"sku": "A-1", "name": "Renamed", "price": "99.00"}, headers=headers)

    with Session(engine) as db:
        item = db.scalar(select(OrderItem))
        assert (str(item.unit_price), item.product_name) == ("10.00", "A-1")


def test_the_race_test_really_detects_overselling(client, register, monkeypatch):
    """Negative control: with a read-then-write reserve, the same burst oversells.

    If this test ever stops failing the naive code, the burst is too weak to prove anything.
    """

    def naive_reserve(db, organization_id, warehouse_id, items, order_id):
        for product_id, wanted in items.items():
            stock = db.scalar(select(Stock).where(Stock.warehouse_id == warehouse_id, Stock.product_id == product_id))
            if stock.quantity < wanted:
                raise service.InsufficientStock(product_id)
            time.sleep(0.02)  # widen the gap between the check and the write
            stock.quantity = stock.quantity - wanted
            db.flush()

    monkeypatch.setattr(service, "reserve", naive_reserve)
    headers = register("Noor", "admin@noor.example.com")
    warehouse_id, products = setup_shop(client, headers, {"A-1": 10})
    body = {"warehouse_id": warehouse_id, "payment_token": "tok_ok", "items": [{"product_id": products["A-1"], "quantity": 1}]}

    codes = burst(headers, [body] * 100)

    assert codes.count(201) > 10, "naive code was expected to oversell"
