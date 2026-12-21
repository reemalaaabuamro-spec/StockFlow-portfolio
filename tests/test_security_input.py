"""Hostile input: SQL injection, broken values, uploads, spreadsheet formulas."""

import csv
import io

import pytest
from helpers import setup_shop, with_key
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import engine
from app.imports import routes as import_routes
from app.imports import service as imports

INJECTIONS = [
    "x' OR '1'='1",
    "x'; DROP TABLE orders; --",
    "x\" OR 1=1 --",
    "1) UNION SELECT password_hash FROM users --",
    "%' AND pg_sleep(5) --",
]


@pytest.fixture
def shop(client, register, tmp_path, monkeypatch):
    monkeypatch.setenv("IMPORT_DIR", str(tmp_path))
    headers = register("Noor", "admin@noor.example.com")
    warehouse, products = setup_shop(client, headers, {"A-1": 100})
    return headers, warehouse, products["A-1"]


def count(table: str) -> int:
    with Session(engine) as db:
        return db.scalar(text(f"SELECT count(*) FROM {table}"))


def upload(client, headers, content: bytes, name="p.csv"):
    return client.post("/imports", files={"file": (name, content)}, headers=headers)


@pytest.mark.parametrize("payload", INJECTIONS)
def test_injection_is_stored_as_plain_text_or_refused(client, shop, payload):
    headers, warehouse, product = shop

    saved = client.post("/products", json={"sku": payload, "name": payload, "price": "1.00"}, headers=headers)
    assert saved.status_code == 201 and (saved.json()["sku"], saved.json()["name"]) == (payload, payload)
    assert client.post("/warehouses", json={"name": payload}, headers=headers).json()["name"] == payload
    order = {"warehouse_id": warehouse, "payment_token": payload, "items": [{"product_id": product, "quantity": 1}]}
    assert client.post("/orders", json=order, headers=with_key(headers, payload)).status_code == 201
    for field in ("warehouse_id", "items"):
        assert client.post("/orders", json={**order, field: payload}, headers=with_key(headers)).status_code == 422

    for params in ({"status": payload}, {"cursor": payload}, {"limit": payload}):
        assert client.get("/orders", params=params, headers=headers).status_code == 422
    for path in ("/products", "/payment-conflicts"):
        assert client.get(path, params={"offset": payload}, headers=headers).status_code == 422
    assert client.get("/orders/1 OR 1=1", headers=headers).status_code == 422
    login = client.post("/auth/login", json={"email": "admin@noor.example.com", "password": payload})
    assert login.status_code == 401
    registered = client.post("/auth/register", json={
        "organization_name": payload, "name": "Reem", "email": "b@quds.example.com", "password": "test-pass-123"})
    assert registered.status_code == 202

    cell = '"' + payload.replace('"', '""') + '"'
    job = upload(client, headers, f"sku,name,price\n{cell},{cell},2.00\n".encode(), name=f"{payload}.csv")
    assert job.status_code == 202, job.text
    imports.run_pending()
    assert client.get(f"/imports/{job.json()['id']}", headers=headers).json()["status"] == "completed"
    assert (count("orders"), count("organizations"), count("users")) == (1, 2, 2)


def test_broken_values_are_refused_without_a_server_error(client, shop):
    headers, warehouse, product = shop
    huge = 10**30
    item = [{"product_id": huge, "quantity": 1}]
    calls = [
        ("POST", "/products", {"json": {"sku": "a\x00b", "name": "n", "price": "1"}}),
        ("POST", "/warehouses", {"json": {"name": "a\x00b"}}),
        ("POST", "/auth/register", {"json": {"organization_name": "a\x00b", "name": "Reem", "email": "z@x.example.com",
                                            "password": "test-pass-123"}}),
        ("POST", "/orders", {"json": {"warehouse_id": huge, "payment_token": "t", "items": item}}),
        ("POST", "/orders", {"json": {"warehouse_id": warehouse, "payment_token": "a\x00b",
                                      "items": [{"product_id": product, "quantity": 1}]}}),
        ("POST", f"/warehouses/{warehouse}/receive", {"json": {"product_id": huge, "quantity": 1}}),
        ("GET", f"/products/{huge}", {}),
        ("GET", f"/orders/{huge}", {}),
        ("GET", f"/imports/{huge}", {}),
        ("GET", "/products", {"params": {"offset": huge}}),
    ]
    for method, url, extra in calls:
        response = client.request(method, url, headers=with_key(headers), **extra)
        assert response.status_code in (404, 422), (url, response.status_code, response.text[:200])


def test_an_invalid_request_does_not_echo_what_was_sent(client):
    response = client.post("/auth/register", json={"organization_name": "x", "name": "Reem", "email": "a@x.example.com",
                                                   "password": "short7!"})
    assert response.status_code == 422 and "short7!" not in response.text
    assert response.json()["detail"][0]["loc"] == ["body", "password"]


# ---------------------------------------------------------------- uploads

def test_a_file_over_the_limit_is_refused_and_nothing_is_kept(client, shop, tmp_path, monkeypatch):
    headers, _, _ = shop
    monkeypatch.setattr(import_routes, "MAX_UPLOAD_BYTES", 1000)

    response = upload(client, headers, b"sku,name,price\n" + b"a,b,1\n" * 40_000)

    assert response.status_code == 413
    assert (count("import_jobs"), list(tmp_path.iterdir())) == (0, [])


@pytest.mark.parametrize("with_length", [True, False], ids=["declared", "chunked"])
def test_a_huge_body_is_cut_off_before_it_is_read(client, shop, with_length):
    """Without a login too: the size is checked before anything else happens."""
    def body():
        for _ in range(400):  # 26 MB, over the upload limit, with no Content-Length
            yield b"x" * 65_536

    headers = {"Content-Type": "multipart/form-data; boundary=b"}
    content = body() if not with_length else b"x" * (2 * 1024 * 1024)
    if with_length:
        response = client.post("/products", content=content, headers={"Content-Type": "application/json"})
    else:
        response = client.post("/imports", content=content, headers=headers)
    assert response.status_code == 413, response.text


@pytest.mark.parametrize("name, content", [
    ("evil.exe", b"sku,name,price\n"),
    ("evil.csv.php", b"sku,name,price\n"),
    ("noextension", b"sku,name,price\n"),
    ("binary.csv", b"MZ\x90\x00\x03\x00\x00\x00"),
    ("late-nul.csv", b"sku,name,price\n" + b"a,b,1\n" * 20_000 + b"a\x00,b,1\n"),
])
def test_only_csv_files_are_accepted(client, shop, tmp_path, name, content):
    headers, _, _ = shop

    assert upload(client, headers, content, name=name).status_code == 415
    assert (count("import_jobs"), list(tmp_path.iterdir())) == (0, [])


@pytest.mark.parametrize("name, kept", [
    ("../../../etc/passwd.csv", "passwd.csv"),
    ("..\\..\\windows\\system32\\x.CSV", "x.CSV"),
    ("C:\\temp\\a.csv", "a.csv"),
    ("n" * 400 + ".csv", "n" * 251 + ".csv"),
])
def test_dangerous_file_names_never_reach_the_disk(client, shop, tmp_path, name, kept):
    headers, _, _ = shop

    response = upload(client, headers, b"sku,name,price\n", name=name)

    assert response.status_code == 202, response.text
    assert response.json()["filename"] == kept
    assert [p.name for p in tmp_path.iterdir()] == [f"{response.json()['id']}.csv"]


def test_control_characters_are_removed_from_a_file_name():
    """Asked directly: an HTTP client encodes them, an attacker writing raw bytes would not."""
    assert import_routes.safe_name("a\r\nSet-Cookie: x\x1b.csv") == "aSet-Cookie: x.csv"


# ---------------------------------------------------------------- spreadsheet formulas

FORMULAS = ['=HYPERLINK("http://evil.example","x")', "+1+1", "-2+3", "@SUM(A1)", "\t=1", "\r=2"]


def error_file(client, headers, job_id) -> list[dict]:
    response = client.get(f"/imports/{job_id}/errors.csv", headers=headers)
    return list(csv.DictReader(io.StringIO(response.text, newline="")))


def rows_to_csv(rows) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["sku", "name", "price"])
    writer.writerows(rows)
    return out.getvalue().encode()


def test_the_error_file_holds_no_formulas_and_can_be_uploaded_again(client, shop):
    headers, _, _ = shop
    job = upload(client, headers, rows_to_csv((f, f, "abc") for f in FORMULAS)).json()
    imports.run_pending()

    rows = error_file(client, headers, job["id"])

    assert len(rows) == len(FORMULAS)
    for row in rows:
        for column, value in row.items():
            assert not value.startswith(("=", "+", "-", "@", "\t", "\r")), (column, value)

    # The user fixes the prices and uploads the same file: the names must come back as they were.
    fixed = upload(client, headers, rows_to_csv((r["sku"], r["name"], "1.00") for r in rows)).json()
    imports.run_pending()
    assert client.get(f"/imports/{fixed['id']}", headers=headers).json()["rejected"] == 0
    stored = {p["name"] for p in client.get("/products", headers=headers).json()} - {"A-1"}
    assert stored == {f.strip() for f in FORMULAS}
