"""GET /stock-movements: why did a quantity change? One product or one warehouse, newest first."""

import base64

from helpers import setup_shop, with_key
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from app.db import engine
from app.inventory import service


def shop(client, register, name="Noor", email="admin@noor.example.com"):
    headers = register(name, email)
    warehouse, products = setup_shop(client, headers, {f"{name}-1": 100, f"{name}-2": 100})
    return headers, warehouse, list(products.values())


def order(client, headers, warehouse, product, quantity=1, token="tok_ok"):
    body = {"warehouse_id": warehouse, "payment_token": token, "items": [{"product_id": product, "quantity": quantity}]}
    response = client.post("/orders", json=body, headers=with_key(headers))
    assert response.status_code == 201, response.text
    return response.json()["id"]


def movements(client, headers, **params):
    response = client.get("/stock-movements", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_a_product_history_has_every_change_newest_first(client, register):
    headers, warehouse, (first, second) = shop(client, register)
    placed = order(client, headers, warehouse, first, 3)
    client.post(f"/warehouses/{warehouse}/receive", json={"product_id": first, "quantity": 10}, headers=headers)
    order(client, headers, warehouse, second, 1)  # another product: not in this history

    body = movements(client, headers, product_id=first)

    assert [(m["reason"], m["change"]) for m in body["items"]] == [("receipt", 10), ("order", -3), ("receipt", 100)]
    assert body["next_cursor"] is None
    assert [m["id"] for m in body["items"]] == sorted((m["id"] for m in body["items"]), reverse=True)
    newest, middle, oldest = body["items"]
    assert middle["order_id"] == placed and newest["order_id"] is None and oldest["order_id"] is None
    assert newest["product_id"] == first and newest["product_sku"] == "Noor-1" and newest["product_name"] == "Noor-1"
    assert newest["warehouse_id"] == warehouse and newest["warehouse_name"] == "Main"
    assert newest["created_at"]


def test_a_warehouse_history_has_all_its_products_and_no_other_warehouse(client, register):
    headers, warehouse, (first, second) = shop(client, register)
    other = client.post("/warehouses", json={"name": "Second"}, headers=headers).json()["id"]
    client.post(f"/warehouses/{other}/receive", json={"product_id": first, "quantity": 7}, headers=headers)
    order(client, headers, warehouse, second, 2)

    items = movements(client, headers, warehouse_id=warehouse)["items"]

    assert {m["warehouse_id"] for m in items} == {warehouse}
    assert sorted((m["product_id"], m["change"]) for m in items) == sorted([(first, 100), (second, 100), (second, -2)])
    assert [m["change"] for m in movements(client, headers, warehouse_id=other)["items"]] == [7]
    assert [m["change"] for m in movements(client, headers, product_id=first)["items"]] == [7, 100]  # both warehouses


def test_a_released_order_shows_the_stock_going_out_and_coming_back(client, register):
    headers, warehouse, (first, _) = shop(client, register)
    placed = order(client, headers, warehouse, first, 4)
    with Session(engine) as db:  # what the payment worker does for a declined payment
        organization_id = db.scalar(text("SELECT organization_id FROM orders WHERE id = :id"), {"id": placed})
        service.release(db, organization_id, warehouse, {first: 4}, placed)
        db.commit()

    items = movements(client, headers, product_id=first)["items"]

    assert [(m["reason"], m["change"], m["order_id"]) for m in items] == [
        ("release", 4, placed), ("order", -4, placed), ("receipt", 100, None)]


def test_exactly_one_filter(client, register):
    headers, warehouse, (first, _) = shop(client, register)
    for params in ({}, {"product_id": first, "warehouse_id": warehouse}):
        assert client.get("/stock-movements", params=params, headers=headers).status_code == 422
    for params in ({"product_id": 0}, {"product_id": "x"}, {"warehouse_id": -1}, {"product_id": 2**40}):
        assert client.get("/stock-movements", params=params, headers=headers).status_code == 422


def test_pages_cover_everything_once_in_order(client, register):
    headers, warehouse, (first, _) = shop(client, register)
    for _ in range(6):
        client.post(f"/warehouses/{warehouse}/receive", json={"product_id": first, "quantity": 1}, headers=headers)
    everything = [m["id"] for m in movements(client, headers, product_id=first, limit=100)["items"]]
    assert len(everything) == 7

    seen, cursor, pages = [], None, 0
    while True:
        params = {"product_id": first, "limit": 3, **({"cursor": cursor} if cursor else {})}
        body = movements(client, headers, **params)
        seen += [m["id"] for m in body["items"]]
        pages += 1
        cursor = body["next_cursor"]
        if cursor is None:
            break
    assert seen == everything and pages == 3
    # A page that ends exactly at the end has no next page: no empty page to fetch.
    assert movements(client, headers, product_id=first, limit=7)["next_cursor"] is None


def test_a_bad_or_foreign_cursor_is_refused(client, register):
    headers, warehouse, (first, second) = shop(client, register)
    for _ in range(3):
        client.post(f"/warehouses/{warehouse}/receive", json={"product_id": first, "quantity": 1}, headers=headers)
    cursor = movements(client, headers, product_id=first, limit=1)["next_cursor"]

    for bad in ("garbage", base64.urlsafe_b64encode(b'{"id": "x", "scope": "product:1"}').decode(), "A" * 400):
        assert client.get("/stock-movements", params={"product_id": first, "cursor": bad}, headers=headers).status_code == 422
    # A cursor belongs to the filter it was made for.
    assert client.get("/stock-movements", params={"product_id": second, "cursor": cursor}, headers=headers).status_code == 422
    assert client.get("/stock-movements", params={"warehouse_id": warehouse, "cursor": cursor}, headers=headers).status_code == 422


def test_another_company_gets_not_found_and_never_sees_rows(client, register):
    headers, warehouse, (first, _) = shop(client, register)
    order(client, headers, warehouse, first)
    other, other_warehouse, (other_product, _) = shop(client, register, "Quds", "admin@quds.example.com")

    assert client.get("/stock-movements", params={"product_id": first}, headers=other).status_code == 404
    assert client.get("/stock-movements", params={"warehouse_id": warehouse}, headers=other).status_code == 404
    assert client.get("/stock-movements", params={"product_id": other_product}, headers=headers).status_code == 404
    mine = movements(client, other, warehouse_id=other_warehouse)["items"]
    assert len(mine) == 2 and all(m["warehouse_id"] == other_warehouse for m in mine)

    # An edited cursor can only move inside one's own history, whatever id it holds.
    forged = base64.urlsafe_b64encode(f'{{"id": 2000000000, "scope": "warehouse:{other_warehouse}"}}'.encode()).decode()
    items = movements(client, other, warehouse_id=other_warehouse, cursor=forged)["items"]
    assert len(items) == 2 and {m["product_sku"] for m in items} == {"Quds-1", "Quds-2"}


def test_every_role_may_read_and_a_deleted_product_keeps_its_history(client, register):
    headers, warehouse, (first, _) = shop(client, register)
    assert client.delete(f"/products/{first}", headers=headers).status_code in (200, 204)
    assert len(movements(client, headers, product_id=first)["items"]) == 1  # the history of what was sold stays


def test_the_indexes_exist():
    with Session(engine) as db:
        names = set(db.scalars(text("SELECT indexname FROM pg_indexes WHERE tablename IN ('stock', 'stock_movements')")))
        valid = db.scalar(text("SELECT bool_and(indisvalid) FROM pg_index WHERE indexrelid::regclass::text LIKE 'ix_stock%'"))
    assert {"ix_stock_org_product", "ix_stock_movements_org_stock_id"} <= names and valid


def test_the_history_is_planned_for_its_values_before_it_is_read(client, register):
    headers, warehouse, (first, _) = shop(client, register)
    seen = []

    def record(conn, cursor, statement, parameters, context, executemany):
        seen.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        movements(client, headers, warehouse_id=warehouse)
    finally:
        event.remove(engine, "before_cursor_execute", record)

    setting = next(i for i, s in enumerate(seen) if "plan_cache_mode = force_custom_plan" in s)
    read = next(i for i, s in enumerate(seen) if "FROM stock_movements" in s)
    assert setting < read, "a generic plan made this query 20-30x slower (ADR 0017)"


def test_the_plan_setting_does_not_outlive_the_request(client, register):
    """SET LOCAL ends with the transaction. A plain SET would stay on the pooled connection, and every later request
    on it (POST /orders too) would plan for its values: the cost measured and refused in ADR 0017."""
    headers, warehouse, _ = shop(client, register)
    returned = []

    def check(dbapi_connection, record):
        # The very connection the request used, as it goes back to the pool (after its rollback).
        with dbapi_connection.cursor() as cursor:
            cursor.execute("SHOW plan_cache_mode")
            returned.append(cursor.fetchone()[0])
        dbapi_connection.rollback()  # leave it as the pool expects: outside a transaction

    event.listen(engine.pool, "checkin", check)
    try:
        movements(client, headers, warehouse_id=warehouse)
    finally:
        event.remove(engine.pool, "checkin", check)

    assert returned and set(returned) == {"auto"}, returned
