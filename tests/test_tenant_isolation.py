"""Tenant isolation: Quds must never see or touch Noor's products."""

import pytest

NOOR_LAPTOP = {"sku": "A-100", "name": "Laptop", "price": "500.00"}

# PUT/DELETE /products/{id} are not implemented yet (milestone 1 has POST/GET only).
# strict=True: once the endpoints exist, these XPASS and fail loudly, so the marker
# must be removed and the test starts guarding for real.
not_implemented = pytest.mark.xfail(
    strict=True, reason="PUT/DELETE /products/{id} not implemented yet"
)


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


@not_implemented
def test_update_isolation(client, two_companies):
    noor, quds, product = two_companies
    url = f"/products/{product['id']}"

    response = client.put(url, json={**NOOR_LAPTOP, "name": "Hacked"}, headers=quds)
    assert response.status_code == 404

    assert client.get(url, headers=noor).json() == product  # nothing changed


@not_implemented
def test_delete_isolation(client, two_companies):
    noor, quds, product = two_companies
    url = f"/products/{product['id']}"

    assert client.delete(url, headers=quds).status_code == 404

    assert client.get(url, headers=noor).status_code == 200  # still there
