"""Tenant isolation: Quds must never see or touch Noor's products."""

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.auth.models import Membership
from app.catalog.models import Product
from app.db import engine

NOOR_LAPTOP = {"sku": "A-100", "name": "Laptop", "price": "500.00"}

@pytest.fixture
def two_companies(client, register):
    noor = register("Noor", "admin@noor.example.com")
    quds = register("Quds", "admin@quds.example.com")
    product = client.post("/products", json=NOOR_LAPTOP, headers=noor).json()
    return noor, quds, product


def test_read_isolation(client, two_companies):
    noor, quds, product = two_companies

    # Quds: 404 (not 403, so the existence of the id is not leaked) and an empty list.
    assert client.get(f"/products/{product['id']}", headers=quds).status_code == 404
    assert client.get("/products", headers=quds).json() == []

    # Noor still sees her own product, unchanged.
    assert client.get(f"/products/{product['id']}", headers=noor).json() == product
    assert client.get("/products", headers=noor).json() == [product]


def test_update_isolation(client, two_companies):
    noor, quds, product = two_companies
    url = f"/products/{product['id']}"

    response = client.put(url, json={**NOOR_LAPTOP, "name": "Hacked"}, headers=quds)
    assert response.status_code == 404

    assert client.get(url, headers=noor).json() == product  # nothing changed


def test_delete_isolation(client, two_companies):
    noor, quds, product = two_companies
    url = f"/products/{product['id']}"

    assert client.delete(url, headers=quds).status_code == 404

    assert client.get(url, headers=noor).status_code == 200  # still there


def set_role(role: str) -> None:
    with Session(engine) as db:
        db.execute(update(Membership).values(role=role))
        db.commit()


def test_update_and_delete_work_for_the_owner(client, two_companies):
    noor, _, product = two_companies
    url = f"/products/{product['id']}"

    response = client.put(url, json={**NOOR_LAPTOP, "name": "Laptop Pro"}, headers=noor)
    assert response.status_code == 200
    assert client.get(url, headers=noor).json()["name"] == "Laptop Pro"

    assert client.delete(url, headers=noor).status_code == 204
    assert client.get(url, headers=noor).status_code == 404


def test_update_to_an_existing_sku_is_rejected(client, two_companies):
    noor, _, product = two_companies
    client.post("/products", json={**NOOR_LAPTOP, "sku": "B-200"}, headers=noor)
    response = client.put(f"/products/{product['id']}", json={**NOOR_LAPTOP, "sku": "B-200"}, headers=noor)
    assert response.status_code == 409


def test_employee_cannot_update_or_delete(client, two_companies):
    noor, _, product = two_companies
    url = f"/products/{product['id']}"
    set_role("employee")

    assert client.put(url, json={**NOOR_LAPTOP, "name": "X"}, headers=noor).status_code == 403
    assert client.delete(url, headers=noor).status_code == 403
    assert client.get(url, headers=noor).json() == product  # untouched


def test_manager_can_update_but_not_delete(client, two_companies):
    noor, _, product = two_companies
    url = f"/products/{product['id']}"
    set_role("manager")

    assert client.put(url, json={**NOOR_LAPTOP, "name": "X"}, headers=noor).status_code == 200
    assert client.delete(url, headers=noor).status_code == 403


def test_soft_deleted_product_is_hidden_but_row_is_kept(client, two_companies):
    noor, _, product = two_companies
    url = f"/products/{product['id']}"

    assert client.delete(url, headers=noor).status_code == 204

    assert client.get(url, headers=noor).status_code == 404
    assert client.get("/products", headers=noor).json() == []
    assert client.put(url, json=NOOR_LAPTOP, headers=noor).status_code == 404
    assert client.delete(url, headers=noor).status_code == 404  # second delete

    # The row survives for old orders, marked as deleted.
    with Session(engine) as db:
        row = db.get(Product, product["id"])
        assert row is not None and row.deleted_at is not None


def test_sku_can_be_reused_after_delete_but_not_while_live(client, two_companies):
    noor, _, product = two_companies

    assert client.post("/products", json=NOOR_LAPTOP, headers=noor).status_code == 409
    client.delete(f"/products/{product['id']}", headers=noor)

    again = client.post("/products", json=NOOR_LAPTOP, headers=noor)
    assert again.status_code == 201
    assert again.json()["id"] != product["id"]
    assert client.get("/products", headers=noor).json() == [again.json()]
