from sqlalchemy import update
from sqlalchemy.orm import Session

from app.auth.models import Membership
from app.db import engine

LAPTOP = {"sku": "A-100", "name": "Laptop", "price": "500.00"}


def test_login_succeeds_and_wrong_password_fails(client, register):
    register("Noor", "admin@noor.example.com")
    good = {"email": "admin@noor.example.com", "password": "test-pass-123"}
    assert client.post("/auth/login", json=good).status_code == 200
    assert client.post("/auth/login", json={**good, "password": "wrong-pass"}).status_code == 401


def test_a_duplicate_email_makes_no_second_account(client, register, mailbox):
    register("Noor", "admin@noor.example.com")
    response = client.post(
        "/auth/register",
        json={"organization_name": "Other", "name": "Other", "email": "ADMIN@noor.example.com", "password": "test-pass-123"},
    )
    assert response.status_code == 202  # says nothing about the address: see test_email_confirmation
    assert client.post("/auth/login", json={"email": "admin@noor.example.com", "password": "test-pass-123"}).status_code == 200


def test_missing_and_forged_tokens_are_rejected(client):
    assert client.get("/products").status_code == 401
    forged = {"Authorization": "Bearer not.a.token"}
    assert client.get("/products", headers=forged).status_code == 401


def test_company_cannot_see_products_of_another_company(client, register):
    noor = register("Noor", "admin@noor.example.com")
    quds = register("Quds", "admin@quds.example.com")
    product_id = client.post("/products", json=LAPTOP, headers=noor).json()["id"]

    assert client.get(f"/products/{product_id}", headers=noor).status_code == 200
    assert client.get(f"/products/{product_id}", headers=quds).status_code == 404
    assert client.get("/products", headers=quds).json() == []


def test_sku_is_unique_per_company_only(client, register):
    noor = register("Noor", "admin@noor.example.com")
    quds = register("Quds", "admin@quds.example.com")

    assert client.post("/products", json=LAPTOP, headers=noor).status_code == 201
    assert client.post("/products", json=LAPTOP, headers=noor).status_code == 409
    assert client.post("/products", json=LAPTOP, headers=quds).status_code == 201


def test_client_cannot_choose_the_organization(client, register):
    noor = register("Noor", "admin@noor.example.com")
    response = client.post("/products", json={**LAPTOP, "organization_id": 999}, headers=noor)
    assert response.status_code == 422


def test_negative_price_is_rejected(client, register):
    noor = register("Noor", "admin@noor.example.com")
    response = client.post("/products", json={**LAPTOP, "price": "-1"}, headers=noor)
    assert response.status_code == 422


def test_employee_can_read_but_not_create(client, register):
    headers = register("Noor", "admin@noor.example.com")
    with Session(engine) as db:
        db.execute(update(Membership).values(role="employee"))
        db.commit()

    assert client.get("/products", headers=headers).status_code == 200
    assert client.post("/products", json=LAPTOP, headers=headers).status_code == 403
