"""Shared helpers for the order/stock tests."""

import asyncio
import uuid

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import engine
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


def with_key(headers, key=None):
    """Order requests need an Idempotency-Key; a fresh one means "a new order"."""
    return {**headers, "Idempotency-Key": key or uuid.uuid4().hex}


def burst_responses(headers, bodies, keys=None):
    """Send all order requests at the same time through the real app; returns the responses.

    keys: one Idempotency-Key per request; by default every request gets its own.
    """

    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            return await asyncio.gather(
                *(
                    http.post("/orders", json=b, headers=with_key(headers, keys[i] if keys else None))
                    for i, b in enumerate(bodies)
                )
            )

    return asyncio.run(run())


def burst(headers, bodies, keys=None):
    return [r.status_code for r in burst_responses(headers, bodies, keys)]


def db_totals():
    with Session(engine) as db:
        return {
            "stock": db.scalar(select(func.sum(Stock.quantity))),
            "moved": db.scalar(select(func.sum(StockMovement.change))),
            "orders": db.scalar(select(func.count(Order.id))),
        }
