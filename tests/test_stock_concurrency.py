"""Overselling: concurrent orders must never take more stock than exists."""

import asyncio
import time

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import engine
from app.inventory import service
from app.inventory.models import Stock, StockMovement
from app.main import app
from app.orders.models import Order


def setup_shop(client, headers, quantities: dict[str, int]):
    """One warehouse and one product per entry of quantities; returns (warehouse_id, {sku: product_id})."""
    warehouse_id = client.post("/warehouses", json={"name": "Main"}, headers=headers).json()["id"]
    product_ids = {}
    for sku, quantity in quantities.items():
        product = client.post("/products", json={"sku": sku, "name": sku, "price": "10.00"}, headers=headers)
        product_ids[sku] = product.json()["id"]
        received = client.post(
            f"/warehouses/{warehouse_id}/receive",
            json={"product_id": product_ids[sku], "quantity": quantity},
            headers=headers,
        )
        assert received.status_code == 200, received.text
    return warehouse_id, product_ids


def burst(headers, bodies):
    """Send all order requests at the same time through the real app; returns the status codes."""

    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            responses = await asyncio.gather(*(http.post("/orders", json=b, headers=headers) for b in bodies))
        return [r.status_code for r in responses]

    return asyncio.run(run())


def db_totals():
    with Session(engine) as db:
        return {
            "stock": db.scalar(select(func.sum(Stock.quantity))),
            "moved": db.scalar(select(func.sum(StockMovement.change))),
            "orders": db.scalar(select(func.count(Order.id))),
        }


def test_100_orders_for_10_units_sell_exactly_10(client, register):
    headers = register("Noor", "admin@noor.example.com")
    warehouse_id, products = setup_shop(client, headers, {"A-1": 10})
    body = {"warehouse_id": warehouse_id, "items": [{"product_id": products["A-1"], "quantity": 1}]}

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
        "items": [
            {"product_id": products["A-1"], "quantity": 3},  # available
            {"product_id": products["B-1"], "quantity": 2},  # only 1 in stock
        ],
    }

    assert client.post("/orders", json=body, headers=headers).status_code == 409

    totals = db_totals()
    assert totals["stock"] == 6  # A-1 was not decremented
    assert totals["moved"] == 6
    assert totals["orders"] == 0


def test_opposite_item_order_does_not_deadlock(client, register):
    headers = register("Noor", "admin@noor.example.com")
    warehouse_id, products = setup_shop(client, headers, {"A-1": 100, "B-1": 100})
    a = {"product_id": products["A-1"], "quantity": 1}
    b = {"product_id": products["B-1"], "quantity": 1}
    bodies = [{"warehouse_id": warehouse_id, "items": [a, b] if i % 2 else [b, a]} for i in range(60)]

    codes = burst(headers, bodies)

    assert codes == [201] * 60  # no 500 from a deadlock
    assert db_totals()["stock"] == 200 - 120


def test_company_cannot_order_from_another_companys_warehouse_or_products(client, register):
    noor = register("Noor", "admin@noor.example.com")
    quds = register("Quds", "admin@quds.example.com")
    warehouse_id, products = setup_shop(client, noor, {"A-1": 5})
    body = {"warehouse_id": warehouse_id, "items": [{"product_id": products["A-1"], "quantity": 1}]}

    assert client.post("/orders", json=body, headers=quds).status_code == 404
    receive = {"product_id": products["A-1"], "quantity": 5}
    assert client.post(f"/warehouses/{warehouse_id}/receive", json=receive, headers=quds).status_code == 404
    assert db_totals()["stock"] == 5


def test_old_order_keeps_the_price_it_was_bought_at(client, register):
    headers = register("Noor", "admin@noor.example.com")
    warehouse_id, products = setup_shop(client, headers, {"A-1": 5})
    pid = products["A-1"]
    body = {"warehouse_id": warehouse_id, "items": [{"product_id": pid, "quantity": 1}]}
    assert client.post("/orders", json=body, headers=headers).status_code == 201

    client.put(f"/products/{pid}", json={"sku": "A-1", "name": "Renamed", "price": "99.00"}, headers=headers)

    from app.orders.models import OrderItem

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
    body = {"warehouse_id": warehouse_id, "items": [{"product_id": products["A-1"], "quantity": 1}]}

    codes = burst(headers, [body] * 100)

    assert codes.count(201) > 10, "naive code was expected to oversell"
