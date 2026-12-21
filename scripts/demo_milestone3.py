"""The Milestone 3 demo with real processes. ERASES the test database (TEST_DATABASE_URL).

    python -m scripts.demo_milestone3

A customer orders 2 laptops. The payment succeeds but its answer is late and the payment worker is
killed. The provider then sends the webhook twice. The shipment is created but its answer is late and
the shipping worker is killed. At the end: one charge, one stock deduction, one shipment, one notification.
"""

import os
import socket
import subprocess
import sys
import time

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

load_dotenv()
test_url = os.environ["TEST_DATABASE_URL"]
if not make_url(test_url).database.endswith("_test"):
    sys.exit("Refusing to run: the database name must end with _test")
os.environ["DATABASE_URL"] = test_url

import httpx  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_until(what: str, check, seconds: float = 60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if result := check():
                return result
        except httpx.HTTPError:
            pass  # a server is still starting
        time.sleep(0.1)
    raise SystemExit(f"DEMO FAILED: timed out waiting for {what}")


def step(message: str):
    print(f"- {message}", flush=True)


def main():
    config = Config("alembic.ini")
    command.downgrade(config, "base")
    command.upgrade(config, "head")

    api_port, provider_port = free_port(), free_port()
    provider_url, api_url = f"http://127.0.0.1:{provider_port}", f"http://127.0.0.1:{api_port}"
    env = {
        **os.environ,
        "PAYMENT_PROVIDER_URL": provider_url,
        "SHIPPING_PROVIDER_URL": provider_url,
        "PAYMENT_WEBHOOK_SECRET": "demo-webhook-secret-0123456789abcdef",
        "PAYMENT_TIMEOUT_SECONDS": "30",
        "SHIPPING_TIMEOUT_SECONDS": "30",
        "PAYMENT_LEASE_SECONDS": "3",
        "SHIPPING_LEASE_SECONDS": "3",
        "MAIL_BACKEND": "memory",  # nothing is sent; the demo confirms the account in the database
        "FRONTEND_ORIGIN": "http://127.0.0.1:5173",
    }
    running: list[subprocess.Popen] = []

    def start(*args) -> subprocess.Popen:
        process = subprocess.Popen(
            [sys.executable, "-m", *args], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        running.append(process)
        return process

    def kill(process: subprocess.Popen):
        process.kill()  # no cleanup code runs
        process.wait()

    try:
        start("uvicorn", "app.payments.fake_provider:create_app", "--factory", "--port", str(provider_port))
        start("uvicorn", "app.main:app", "--port", str(api_port))
        provider = httpx.Client(base_url=provider_url, trust_env=False, timeout=30)
        api = httpx.Client(base_url=api_url, trust_env=False, timeout=30)
        wait_until("the provider", lambda: provider.get("/_ledger").status_code == 200)
        wait_until("the API", lambda: api.get("/docs").status_code == 200)

        account = {"organization_name": "Demo", "name": "Demo", "email": "admin@demo.example.com", "password": "demo-pass-123"}
        api.post("/auth/register", json=account).raise_for_status()
        with create_engine(test_url).begin() as db:
            db.execute(text("UPDATE users SET confirmed_at = now() WHERE email = :e"), {"e": account["email"]})
        token = api.post("/auth/login", json=account).json()["access_token"]
        api.headers["Authorization"] = f"Bearer {token}"
        warehouse = api.post("/warehouses", json={"name": "Main"}).json()["id"]
        product = api.post("/products", json={"sku": "A-1", "name": "Laptop", "price": "500.00"}).json()["id"]
        api.post(f"/warehouses/{warehouse}/receive", json={"product_id": product, "quantity": 10})
        step("shop ready: 10 laptops in stock")

        provider.post("/_control", json={"hang_seconds": 5})
        body = {"warehouse_id": warehouse, "payment_token": "tok_charge_then_timeout",
                "items": [{"product_id": product, "quantity": 2}]}
        order = api.post("/orders", json=body, headers={"Idempotency-Key": "demo-1"}).json()
        again = api.post("/orders", json=body, headers={"Idempotency-Key": "demo-1"}).json()
        assert again["id"] == order["id"]
        step(f"order {order['id']} for 2 laptops is {order['status']} (the request was sent twice)")

        def status():
            return api.get(f"/orders/{order['id']}").json()["status"]

        worker = start("app.payments.worker")
        wait_until("the charge", lambda: provider.get("/_ledger").json()["charged"])
        kill(worker)
        step(f"charge taken, payment worker KILLED before the answer; order is still {status()}")

        second = start("app.payments.worker")
        wait_until("the order to be paid", lambda: status() == "paid")
        step("a second payment worker asked the provider: order is paid")
        kill(second)

        reference = provider.get("/_ledger").json()["charged"][0]
        webhook = {"url": f"{api_url}/webhooks/payments", "reference": reference, "outcome": "succeeded",
                   "amount": "1000.00", "event_id": "evt-demo", "copies": 2}
        results = [r[1]["result"] for r in provider.post("/_webhook", json=webhook).json()["responses"]]
        results += [r[1]["result"] for r in provider.post("/_webhook", json={**webhook, "copies": 1}).json()["responses"]]
        assert sorted(results) == ["already settled", "duplicate", "duplicate"], results
        step(f"the webhook was delivered 3 times: {results}")

        provider.post("/_control", json={"shipping": "create_then_timeout", "hang_seconds": 5})
        worker = start("app.shipping.worker")
        wait_until("the shipment", lambda: provider.get("/_shipping_ledger").json()["shipments"])
        kill(worker)
        step(f"shipment created, shipping worker KILLED before the answer; order is still {status()}")

        provider.post("/_control", json={})
        start("app.shipping.worker")
        wait_until("the order to be shipped", lambda: status() == "shipped")
        ledger = wait_until(
            "the notification",
            lambda: (data := provider.get("/_shipping_ledger").json())["notifications"] and data,
        )
        provider.post("/_webhook", json={**webhook, "copies": 1})
        step("a second shipping worker found the shipment: order is shipped; webhook redelivered once more")

        stock = stock_and_movements()
        charges = provider.get("/_ledger").json()
        totals = {
            "charges": len(charges["charged"]),
            "charge calls": charges["charge_calls"],
            "shipments": len(ledger["shipments"]),
            "create calls": ledger["create_calls"],
            "notifications": len(ledger["notifications"]),
            "stock": stock[0],
            "stock movements": stock[1],
        }
        expected = {"charges": 1, "charge calls": 1, "shipments": 1, "create calls": 1, "notifications": 1,
                    "stock": 8, "stock movements": [10, -2]}
        for name, value in totals.items():
            print(f"    {name:16} {value}")
        assert status() == "shipped", status()
        assert totals == expected, f"expected {expected}"
        print("DEMO PASSED")
    finally:
        for process in running:  # only what this script started
            if process.poll() is None:
                kill(process)


def stock_and_movements():
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.auth import models as _auth  # noqa: F401
    from app.catalog import models as _catalog  # noqa: F401
    from app.db import engine
    from app.inventory.models import Stock, StockMovement
    from app.orders import models as _orders  # noqa: F401

    with Session(engine) as db:
        return db.scalar(select(Stock.quantity)), list(db.scalars(select(StockMovement.change).order_by(StockMovement.id)))


if __name__ == "__main__":
    main()
