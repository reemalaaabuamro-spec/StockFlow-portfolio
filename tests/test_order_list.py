"""GET /orders: newest first, one row per order, only the caller's company."""

import os
import subprocess
import sys
import time
from datetime import datetime

from alembic import command
from alembic.config import Config
from helpers import setup_shop, with_key
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from app.db import engine


def admin_shop(client, register, name="Noor", email="admin@noor.example.com"):
    headers = register(name, email)
    warehouse_id, products = setup_shop(client, headers, {f"{name}-1": 100, f"{name}-2": 100})
    return headers, warehouse_id, list(products.values())


def place(client, headers, warehouse_id, quantities: dict[int, int]) -> int:
    body = {
        "warehouse_id": warehouse_id,
        "payment_token": "tok_ok",
        "items": [{"product_id": p, "quantity": q} for p, q in quantities.items()],
    }
    response = client.post("/orders", json=body, headers=with_key(headers))
    assert response.status_code == 201, response.text
    return response.json()["id"]


def execute(sql, **values):
    with Session(engine) as db:
        db.execute(text(sql), values)
        db.commit()


def ids(client, headers, **params):
    response = client.get("/orders", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return [row["id"] for row in response.json()]


def test_a_row_has_the_totals_taken_at_purchase_time(client, register):
    headers, warehouse, (first, second) = admin_shop(client, register)
    order_id = place(client, headers, warehouse, {first: 2, second: 3})
    client.put(f"/products/{first}", json={"sku": "Noor-1", "name": "x", "price": "99.00"}, headers=headers)

    [row] = client.get("/orders", headers=headers).json()

    assert set(row) == {"id", "status", "total_amount", "item_count", "created_by", "created_at"}
    assert (row["id"], row["status"], row["total_amount"], row["item_count"]) == (order_id, "payment_pending", "50.00", 5)
    assert isinstance(row["created_by"], int) and datetime.fromisoformat(row["created_at"])


def test_newest_first_and_the_id_breaks_ties(client, register):
    headers, warehouse, (first, _) = admin_shop(client, register)
    a, b, c = (place(client, headers, warehouse, {first: 1}) for _ in range(3))
    execute("UPDATE orders SET created_at = '2026-01-01' WHERE id <> :id", id=a)

    assert ids(client, headers) == [a, c, b]


def test_status_filter_and_pages(client, register):
    headers, warehouse, (first, _) = admin_shop(client, register)
    a, b, c = (place(client, headers, warehouse, {first: 1}) for _ in range(3))
    execute("UPDATE orders SET status = 'paid' WHERE id = :id", id=b)

    assert ids(client, headers, status="paid") == [b]
    assert ids(client, headers, limit=2) == [c, b]
    assert ids(client, headers, limit=2, offset=2) == [a]
    for bad in ({"limit": 101}, {"limit": 0}, {"offset": -1}, {"status": "lost"}):
        assert client.get("/orders", params=bad, headers=headers).status_code == 422


def test_another_company_sees_none_of_them(client, register):
    headers, warehouse, (first, _) = admin_shop(client, register)
    mine = place(client, headers, warehouse, {first: 1})
    other, other_warehouse, (product, _) = admin_shop(client, register, "Quds", "admin@quds.example.com")
    theirs = place(client, other, other_warehouse, {product: 1})

    assert (ids(client, headers), ids(client, other)) == ([mine], [theirs])
    assert client.get("/orders").status_code in (401, 403)


def test_the_number_of_queries_does_not_grow_with_the_rows(client, register):
    headers, warehouse, (first, second) = admin_shop(client, register)

    def count_queries():
        statements = []

        def record(*args):
            statements.append(args[2])

        event.listen(engine, "before_cursor_execute", record)
        try:
            ids(client, headers)
        finally:
            event.remove(engine, "before_cursor_execute", record)
        return len(statements)

    place(client, headers, warehouse, {first: 1, second: 1})
    with_one = count_queries()
    for _ in range(9):
        place(client, headers, warehouse, {first: 1, second: 1})

    assert count_queries() == with_one


def test_the_migration_fills_totals_for_existing_orders(client, register):
    headers, warehouse, (first, second) = admin_shop(client, register)
    place(client, headers, warehouse, {first: 2, second: 1})
    config = Config("alembic.ini")

    command.downgrade(config, "0009")
    command.upgrade(config, "head")

    [row] = client.get("/orders", headers=headers).json()
    assert (row["total_amount"], row["item_count"]) == ("30.00", 3)


def test_the_index_returns_the_list_already_sorted(client, register):
    """A test table is too small for the planner to choose well by itself, so sorting and scanning
    the whole table are switched off: the question is only whether the index CAN give this order."""
    admin_shop(client, register)
    with engine.connect() as db:
        for setting in ("enable_seqscan", "enable_bitmapscan", "enable_sort"):
            db.execute(text(f"SET LOCAL {setting} = off"))
        plan = "\n".join(db.execute(text(
            "EXPLAIN SELECT id FROM orders WHERE organization_id = 1 ORDER BY created_at DESC, id DESC LIMIT 50"
        )).scalars())

    assert "Index" in plan and "ix_orders_org_created_id" in plan and "Sort" not in plan, plan


def test_building_the_index_does_not_stop_writes(client, register):
    """An open order transaction makes the index build wait. A plain CREATE INDEX would then
    queue every later write behind itself; CONCURRENTLY lets them through."""
    headers, warehouse, (first, _) = admin_shop(client, register)
    order_id, another_id = (place(client, headers, warehouse, {first: 1}) for _ in range(2))
    command.downgrade(Config("alembic.ini"), "0010")
    write = text("UPDATE orders SET item_count = item_count WHERE id = :id")
    building = text(
        "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
        " AND query ILIKE 'CREATE INDEX%' AND wait_event_type = 'Lock'"
    )

    with engine.connect() as open_order:
        open_order.execute(write, {"id": order_id})
        migration = subprocess.Popen([sys.executable, "-m", "alembic", "upgrade", "head"], env=os.environ.copy())
        try:
            deadline = time.monotonic() + 30
            while True:
                with engine.connect() as watcher:
                    if watcher.execute(building).scalar():
                        break
                assert migration.poll() is None and time.monotonic() < deadline, "the build never waited"
                time.sleep(0.1)
            with engine.connect() as other_order:
                other_order.execute(text("SET LOCAL lock_timeout = '2s'"))
                other_order.execute(write, {"id": another_id})  # must not wait for the migration
                other_order.commit()
            open_order.commit()
            assert migration.wait(timeout=30) == 0
        finally:
            open_order.rollback()
            if migration.poll() is None:
                migration.wait(timeout=30)

    with engine.connect() as db:
        valid = text("SELECT indisvalid FROM pg_index WHERE indexrelid = 'ix_orders_org_created_id'::regclass")
        assert db.execute(valid).scalar() is True
