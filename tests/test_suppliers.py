"""Suppliers belong to one company; a product may name one of its own company's, and no other."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import engine

PASSWORD = "test-pass-123"


def supplier(client, admin, name="Acme Parts", **extra):
    response = client.post("/suppliers", json={"name": name, **extra}, headers=admin)
    assert response.status_code == 201, response.text
    return response.json()


def product(client, admin, sku="P-1", **extra):
    response = client.post("/products", json={"sku": sku, "name": "Thing", "price": "2.50", **extra}, headers=admin)
    assert response.status_code == 201, response.text
    return response.json()


def member(client, register, admin, role):
    email = f"{role}@noor.example.com"
    code = client.post("/invitations", json={"email": email, "role": role}, headers=admin).json()["code"]
    joined = client.post("/invitations/accept", json={"code": code, "name": "Sami", "email": email, "password": PASSWORD})
    return {"Authorization": f"Bearer {joined.json()['access_token']}"}


def test_managers_write_employees_only_read(client, register):
    admin = register("Noor", "admin@noor.example.com")
    manager, employee = (member(client, register, admin, role) for role in ("manager", "employee"))

    made = supplier(client, manager, "Zed Ltd", email="orders@zed.example.com", phone="+970 59 000 0000")
    supplier(client, admin, "Acme Parts")

    assert made["email"] == "orders@zed.example.com"
    assert [s["name"] for s in client.get("/suppliers", headers=employee).json()] == ["Acme Parts", "Zed Ltd"]
    assert client.get(f"/suppliers/{made['id']}", headers=employee).json()["name"] == "Zed Ltd"
    for call in (
        client.post("/suppliers", json={"name": "X"}, headers=employee),
        client.put(f"/suppliers/{made['id']}", json={"name": "X"}, headers=employee),
        client.delete(f"/suppliers/{made['id']}", headers=employee),
    ):
        assert call.status_code == 403
    renamed = client.put(f"/suppliers/{made['id']}", json={"name": "Zed Group"}, headers=manager)
    assert (renamed.status_code, renamed.json()["email"]) == (200, None)  # PUT replaces the whole record


def test_input_is_checked(client, register):
    admin = register("Noor", "admin@noor.example.com")
    first = supplier(client, admin, "Acme Parts")
    second = supplier(client, admin, "Other")
    bad = [
        {"name": ""}, {"name": "x" * 201}, {"name": "A", "email": "not-an-email"},
        {"name": "A", "organization_id": 1}, {"name": "A", "phone": ""},
    ]
    for body in bad:
        assert client.post("/suppliers", json=body, headers=admin).status_code == 422, body
    assert client.post("/suppliers", json={"name": "Acme Parts"}, headers=admin).status_code == 409
    assert client.put(f"/suppliers/{second['id']}", json={"name": "Acme Parts"}, headers=admin).status_code == 409
    assert client.put(f"/suppliers/{first['id']}", json={"name": "Acme Parts"}, headers=admin).status_code == 200


def test_a_deleted_supplier_leaves_the_lists_and_frees_its_name(client, register):
    admin = register("Noor", "admin@noor.example.com")
    old = supplier(client, admin)

    assert client.delete(f"/suppliers/{old['id']}", headers=admin).status_code == 204

    assert client.get("/suppliers", headers=admin).json() == []
    assert client.get(f"/suppliers/{old['id']}", headers=admin).status_code == 404
    assert client.delete(f"/suppliers/{old['id']}", headers=admin).status_code == 404
    assert supplier(client, admin)["id"] != old["id"]  # the same name again


def test_a_product_shows_its_supplier(client, register):
    admin = register("Noor", "admin@noor.example.com")
    acme = supplier(client, admin)
    made = product(client, admin, supplier_id=acme["id"])
    plain = product(client, admin, "P-2")

    expected = {"id": acme["id"], "name": "Acme Parts", "deleted": False}
    assert made["supplier"] == expected and plain["supplier"] is None
    assert client.get(f"/products/{made['id']}", headers=admin).json()["supplier"] == expected
    listed = {p["sku"]: p["supplier"] for p in client.get("/products", headers=admin).json()}
    assert listed == {"P-1": expected, "P-2": None}

    body = {"sku": "P-1", "name": "Thing", "price": "2.50"}  # no supplier_id: PUT replaces the whole product
    assert client.put(f"/products/{made['id']}", json=body, headers=admin).json()["supplier"] is None


def test_a_product_cannot_take_another_companys_supplier(client, register):
    admin = register("Noor", "admin@noor.example.com")
    other = register("Quds", "admin@quds.example.com")
    theirs = supplier(client, other, "Quds Parts")
    mine = product(client, admin)
    body = {"sku": "P-9", "name": "New", "price": "1.00"}

    created = client.post("/products", json={**body, "supplier_id": theirs["id"]}, headers=admin)
    changed = client.put(f"/products/{mine['id']}", json={**body, "supplier_id": theirs["id"]}, headers=admin)
    nobody = client.post("/products", json={**body, "supplier_id": 999_999}, headers=admin)

    assert (created.status_code, changed.status_code, nobody.status_code) == (422, 422, 422)
    assert created.json() == nobody.json()  # another company's id looks like one that does not exist
    assert client.get(f"/products/{mine['id']}", headers=admin).json()["supplier"] is None
    assert [p["sku"] for p in client.get("/products", headers=admin).json()] == ["P-1"]


def test_the_database_itself_refuses_a_foreign_supplier(client, register):
    """Not only the API: a query that forgets the check is stopped by the composite foreign key."""
    admin = register("Noor", "admin@noor.example.com")
    other = register("Quds", "admin@quds.example.com")
    theirs = supplier(client, other, "Quds Parts")
    mine = product(client, admin)

    with Session(engine) as db:
        with pytest.raises(IntegrityError, match="fk_products_supplier"):
            db.execute(text("UPDATE products SET supplier_id = :s WHERE id = :p"),
                       {"s": theirs["id"], "p": mine["id"]})


def test_a_deleted_supplier_keeps_its_name_on_the_products(client, register):
    admin = register("Noor", "admin@noor.example.com")
    acme = supplier(client, admin)
    made = product(client, admin, supplier_id=acme["id"])
    other = product(client, admin, "P-2")
    client.delete(f"/suppliers/{acme['id']}", headers=admin)

    shown = client.get(f"/products/{made['id']}", headers=admin).json()["supplier"]
    assert shown == {"id": acme["id"], "name": "Acme Parts", "deleted": True}

    # The product can still be edited with the supplier it has, but nobody can choose a deleted one.
    keep = {"sku": "P-1", "name": "Renamed", "price": "3.00", "supplier_id": acme["id"]}
    assert client.put(f"/products/{made['id']}", json=keep, headers=admin).status_code == 200
    choose = {"sku": "P-2", "name": "Thing", "price": "2.50", "supplier_id": acme["id"]}
    assert client.put(f"/products/{other['id']}", json=choose, headers=admin).status_code == 422
