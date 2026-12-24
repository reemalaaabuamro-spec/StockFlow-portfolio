"""GET /products?q= finds products by part of the name or SKU, in the caller's company only."""

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import engine


def add(client, admin, sku, name):
    response = client.post("/products", json={"sku": sku, "name": name, "price": "1.00"}, headers=admin)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def found(client, admin, q, **params):
    response = client.get("/products", params={"q": q, **params}, headers=admin)
    assert response.status_code == 200, response.text
    return [p["sku"] for p in response.json()]


def test_finds_part_of_the_name_or_the_sku_in_any_case(client, register):
    admin = register("Noor", "admin@noor.example.com")
    add(client, admin, "LAP-001", "Gaming Laptop 15 inch")
    add(client, admin, "MOU-002", "Wireless Mouse")
    add(client, admin, "XYZ-003", "Desk Lamp")
    add(client, admin, "PIN-004", "Lapel Pin")        # "lap" only in the name
    add(client, admin, "ABC-LAP", "Case")              # "lap" only in the SKU

    assert found(client, admin, "laptop") == ["LAP-001"]      # inside the name, other case
    assert found(client, admin, "ming lap") == ["LAP-001"]    # in the middle
    assert found(client, admin, "mou-0") == ["MOU-002"]       # part of the SKU
    assert found(client, admin, "lap") == ["LAP-001", "PIN-004", "ABC-LAP"]  # name, name, SKU; "Lamp" is not "lap"
    assert found(client, admin, "nothing like this") == []
    assert found(client, admin, "  mouse  ") == ["MOU-002"]  # spaces around are ignored


def test_an_empty_search_is_no_search(client, register):
    admin = register("Noor", "admin@noor.example.com")
    add(client, admin, "A-1", "One")
    add(client, admin, "A-2", "Two")
    assert found(client, admin, "") == found(client, admin, "   ") == ["A-1", "A-2"]
    assert [p["sku"] for p in client.get("/products", headers=admin).json()] == ["A-1", "A-2"]


def test_percent_underscore_and_backslash_are_letters_not_wildcards(client, register):
    admin = register("Noor", "admin@noor.example.com")
    add(client, admin, "P-1", "100% Cotton")
    add(client, admin, "P-2", "Rope_5m")
    add(client, admin, "P-3", "Rope 5m")
    add(client, admin, "P-4", "Back\\slash")

    assert found(client, admin, "%") == ["P-1"]            # not "everything"
    assert found(client, admin, "100%") == ["P-1"]
    assert found(client, admin, "_") == ["P-2"]            # not "any one character"
    assert found(client, admin, "rope_5") == ["P-2"]       # P-3 would match if _ were a wildcard
    assert found(client, admin, "\\") == ["P-4"]
    assert found(client, admin, "' OR 1=1 --") == []


def test_only_the_callers_company_and_only_live_products(client, register):
    admin = register("Noor", "admin@noor.example.com")
    other = register("Quds", "admin@quds.example.com")
    mine = add(client, admin, "LAP-1", "Laptop")
    gone = add(client, admin, "LAP-2", "Old laptop")
    add(client, other, "LAP-9", "Laptop of the other company")
    client.delete(f"/products/{gone}", headers=admin)

    assert found(client, admin, "laptop") == ["LAP-1"]
    assert found(client, other, "laptop") == ["LAP-9"]
    assert mine


def test_paging_works_with_a_search(client, register):
    admin = register("Noor", "admin@noor.example.com")
    for n in range(5):
        add(client, admin, f"BOLT-{n}", f"Bolt {n}")
    add(client, admin, "NUT-1", "Nut")

    assert found(client, admin, "bolt", limit=2) == ["BOLT-0", "BOLT-1"]
    assert found(client, admin, "bolt", limit=2, offset=2) == ["BOLT-2", "BOLT-3"]
    assert found(client, admin, "bolt", limit=2, offset=4) == ["BOLT-4"]


def test_a_very_long_search_is_refused(client, register):
    admin = register("Noor", "admin@noor.example.com")
    assert client.get("/products", params={"q": "x" * 101}, headers=admin).status_code == 422
    assert client.get("/products", params={"q": "x" * 100}, headers=admin).status_code == 200


def test_the_stock_of_a_warehouse_is_searched_the_same_way(client, register):
    admin = register("Noor", "admin@noor.example.com")
    other = register("Quds", "admin@quds.example.com")
    laptop = add(client, admin, "LAP-001", "Gaming Laptop")
    add(client, admin, "P-1", "100% Cotton")
    add(client, other, "LAP-001", "Gaming Laptop")
    warehouse = client.post("/warehouses", json={"name": "Main"}, headers=admin).json()["id"]
    client.post(f"/warehouses/{warehouse}/receive", json={"product_id": laptop, "quantity": 4}, headers=admin)

    def stock(q):
        rows = client.get(f"/warehouses/{warehouse}/stock", params={"q": q}, headers=admin).json()
        return [(r["sku"], r["quantity"]) for r in rows]

    assert stock("laptop") == [("LAP-001", 4)]
    assert stock("%") == [("P-1", 0)]
    assert stock(" ") == [("LAP-001", 4), ("P-1", 0)]
    assert stock("nothing") == []
