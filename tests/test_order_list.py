"""GET /orders: newest first, one row per order, only the caller's company."""

import base64
import os
import subprocess
import sys
import time
from datetime import datetime

import pytest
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


def page(client, headers, **params):
    response = client.get("/orders", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def ids(client, headers, **params):
    return [row["id"] for row in page(client, headers, **params)["items"]]


def walk(client, headers, **params) -> list[list[int]]:
    """Follows next_cursor to the end; returns the ids of every page."""
    pages, cursor = [], None
    while True:
        body = page(client, headers, **params, **({"cursor": cursor} if cursor else {}))
        pages.append([row["id"] for row in body["items"]])
        cursor = body["next_cursor"]
        if cursor is None:
            return pages
        assert len(pages) < 20, "the cursor does not move forward"


def test_a_row_has_the_totals_taken_at_purchase_time(client, register):
    headers, warehouse, (first, second) = admin_shop(client, register)
    order_id = place(client, headers, warehouse, {first: 2, second: 3})
    client.put(f"/products/{first}", json={"sku": "Noor-1", "name": "x", "price": "99.00"}, headers=headers)

    [row] = page(client, headers)["items"]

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
    execute("UPDATE orders SET status = 'paid' WHERE id <> :id", id=b)

    assert ids(client, headers, status="payment_pending") == [b]
    assert walk(client, headers, status="paid", limit=1) == [[c], [a]]
    assert walk(client, headers, limit=2) == [[c, b], [a]]
    assert walk(client, headers, limit=3) == [[c, b, a]]  # exactly full: no empty page after it
    for bad in ({"limit": 101}, {"limit": 0}, {"status": "lost"}):
        assert client.get("/orders", params=bad, headers=headers).status_code == 422


def test_orders_with_the_same_time_are_neither_lost_nor_repeated(client, register):
    headers, warehouse, (first, _) = admin_shop(client, register)
    older = place(client, headers, warehouse, {first: 1})
    same = [place(client, headers, warehouse, {first: 1}) for _ in range(5)]
    execute("UPDATE orders SET created_at = '2026-01-01 10:00:00.123456' WHERE id <> :id", id=older)
    execute("UPDATE orders SET created_at = '2025-01-01' WHERE id = :id", id=older)

    pages = walk(client, headers, limit=2)

    assert pages == [[same[4], same[3]], [same[2], same[1]], [same[0], older]]


def test_an_order_placed_between_two_pages_does_not_shift_them(client, register):
    headers, warehouse, (first, _) = admin_shop(client, register)
    a, b, c = (place(client, headers, warehouse, {first: 1}) for _ in range(3))

    start = page(client, headers, limit=2)
    newest = place(client, headers, warehouse, {first: 1})
    rest = page(client, headers, limit=2, cursor=start["next_cursor"])

    assert [row["id"] for row in start["items"]] == [c, b]
    assert ([row["id"] for row in rest["items"]], rest["next_cursor"]) == ([a], None)
    assert ids(client, headers) == [newest, c, b, a]


def test_known_limit_an_order_committed_late_can_be_skipped_by_a_walk(client, register):
    """created_at is the START of the transaction, visibility comes at COMMIT. See ADR 0010.
    This records what happens today; it is not what a sync or an export would want."""
    headers, warehouse, (first, _) = admin_shop(client, register)
    oldest, older = (place(client, headers, warehouse, {first: 1}) for _ in range(2))

    with engine.connect() as slow:
        late = slow.execute(text(
            "INSERT INTO orders (organization_id, warehouse_id, status, created_by, total_amount, item_count)"
            " SELECT organization_id, warehouse_id, status, created_by, total_amount, item_count"
            " FROM orders WHERE id = :id RETURNING id"
        ), {"id": older}).scalar_one()
        newer = place(client, headers, warehouse, {first: 1})
        start = page(client, headers, limit=2)
        slow.commit()
    rest = page(client, headers, limit=2, cursor=start["next_cursor"])

    assert [row["id"] for row in start["items"]] == [newer, older]
    assert [row["id"] for row in rest["items"]] == [oldest]  # the late order is in neither page
    assert ids(client, headers) == [newer, late, older, oldest]  # a fresh read has it


def test_a_cursor_works_only_with_the_filter_it_came_from(client, register):
    headers, warehouse, (first, _) = admin_shop(client, register)
    for _ in range(2):
        place(client, headers, warehouse, {first: 1})
    unfiltered = page(client, headers, limit=1)["next_cursor"]
    filtered = page(client, headers, limit=1, status="payment_pending")["next_cursor"]
    wrong_types = base64.urlsafe_b64encode(b'{"at": "soon", "id": "1", "status": null}').decode()

    for params in (
        {"cursor": filtered},
        {"cursor": filtered, "status": "paid"},
        {"cursor": unfiltered, "status": "payment_pending"},
        {"cursor": "not a cursor"},
        {"cursor": wrong_types},
        {"cursor": ""},
    ):
        assert client.get("/orders", params=params, headers=headers).status_code == 422, params


def test_a_cursor_of_another_company_shows_only_my_orders(client, register):
    headers, warehouse, (first, _) = admin_shop(client, register)
    mine = place(client, headers, warehouse, {first: 1})
    other, other_warehouse, (product, _) = admin_shop(client, register, "Quds", "admin@quds.example.com")
    for _ in range(2):
        place(client, other, other_warehouse, {product: 1})

    stolen = page(client, other, limit=1)["next_cursor"]

    assert ids(client, headers, cursor=stolen) == [mine]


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

    [row] = page(client, headers)["items"]
    assert (row["total_amount"], row["item_count"]) == ("30.00", 3)


def test_the_index_gives_both_pages_sorted_and_jumps_to_the_cursor(client, register):
    """A test table is too small for the planner to choose well by itself, so sorting and scanning
    the whole table are switched off: the question is only what the index CAN do with the real SQL."""
    headers, warehouse, (first, _) = admin_shop(client, register)
    for _ in range(2):
        place(client, headers, warehouse, {first: 1})
    cursor = page(client, headers, limit=1)["next_cursor"]

    def plan_of(**params):
        seen = []

        def record(conn, db_cursor, statement, parameters, context, executemany):
            seen.append((statement, parameters))

        event.listen(engine, "before_cursor_execute", record)
        try:
            page(client, headers, **params)
        finally:
            event.remove(engine, "before_cursor_execute", record)
        with engine.connect() as db:
            for setting in ("enable_seqscan", "enable_bitmapscan", "enable_sort"):
                db.exec_driver_sql(f"SET LOCAL {setting} = off")
            return "\n".join(db.exec_driver_sql("EXPLAIN " + seen[-1][0], seen[-1][1]).scalars())

    for status in ("payment_conflict", "payment_review", "shipping_review"):
        plan = plan_of(status=status)
        assert "ix_orders_org_status_rare" in plan and "Sort" not in plan, plan
    assert "ix_orders_org_status_rare" not in plan_of(status="paid")  # common statuses are not in it

    for plan in (plan_of(), plan_of(cursor=cursor)):
        assert "ix_orders_org_created_id" in plan and "Sort" not in plan, plan
    [condition] = [line for line in plan_of(cursor=cursor).splitlines() if "Index Cond" in line]
    assert "ROW(created_at, id) <" in condition, condition  # a place to start from, not a filter


@pytest.mark.parametrize(
    "before, index",
    [("0010", "ix_orders_org_created_id"), ("0011", "ix_orders_org_status_rare")],
)
def test_building_an_index_does_not_stop_writes(client, register, before, index):
    """An open order transaction makes the index build wait. A plain CREATE INDEX would then
    queue every later write behind itself; CONCURRENTLY lets them through."""
    headers, warehouse, (first, _) = admin_shop(client, register)
    order_id, another_id = (place(client, headers, warehouse, {first: 1}) for _ in range(2))
    command.downgrade(Config("alembic.ini"), before)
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
        valid = text("SELECT indisvalid FROM pg_index WHERE indexrelid = CAST(:name AS regclass)")
        assert db.execute(valid, {"name": index}).scalar() is True


def test_several_statuses_in_one_list(client, register):
    headers, warehouse, (first, _) = admin_shop(client, register)
    a, b, c, d = (place(client, headers, warehouse, {first: 1}) for _ in range(4))
    for order_id, status in ((a, "paid"), (b, "shipping_pending"), (c, "shipped"), (d, "payment_failed")):
        execute("UPDATE orders SET status = :s WHERE id = :id", s=status, id=order_id)

    assert ids(client, headers, status=["paid", "shipping_pending"]) == [b, a]
    assert ids(client, headers, status=["shipping_pending", "paid", "paid"]) == [b, a]  # order and repeats do not matter
    assert ids(client, headers, status=["paid"]) == [a]
    assert walk(client, headers, status=["paid", "shipping_pending", "shipped"], limit=2) == [[c, b], [a]]
    first_page = page(client, headers, status=["paid", "shipping_pending"], limit=1)
    # The cursor belongs to the set, however it is written, and to nothing else.
    same = client.get("/orders", params={"status": ["shipping_pending", "paid"], "cursor": first_page["next_cursor"]}, headers=headers)
    assert same.status_code == 200 and [row["id"] for row in same.json()["items"]] == [a]
    for params in ({"status": ["paid"]}, {"status": ["paid", "shipped"]}, {}):
        assert client.get("/orders", params={**params, "cursor": first_page["next_cursor"]}, headers=headers).status_code == 422
    assert client.get("/orders", params={"status": ["paid", "lost"]}, headers=headers).status_code == 422
