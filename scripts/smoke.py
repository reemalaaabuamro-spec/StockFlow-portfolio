"""Against a running `docker compose up`: an order gets shipped, a CSV gets imported, no secret is logged.

    python scripts/smoke.py          (needs httpx; uses the demo data)
"""

import subprocess
import sys
import time
import uuid

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"


def wait_for(what: str, check, seconds: float = 90):
    deadline = time.monotonic() + seconds
    while True:
        try:
            if value := check():
                return value
        except httpx.HTTPError:
            pass
        if time.monotonic() > deadline:
            sys.exit(f"FAILED: {what}")
        time.sleep(1)


def compose(*args) -> str:
    return subprocess.run(["docker", "compose", *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=True).stdout


def main():
    with httpx.Client(base_url=BASE, timeout=10, trust_env=False) as client:
        wait_for("the API is ready", lambda: client.get("/ready").status_code == 200)
        login = client.post("/auth/login", json={"email": "admin@noor.example.com", "password": "demo-pass-123"})
        login.raise_for_status()
        client.headers["Authorization"] = f"Bearer {login.json()['access_token']}"

        products = client.get("/products").json()
        order = client.post("/orders", headers={"Idempotency-Key": uuid.uuid4().hex}, json={
            "warehouse_id": 1, "payment_token": "tok_ok", "items": [{"product_id": products[0]["id"], "quantity": 1}]})
        assert order.status_code == 201, order.text
        url = f"/orders/{order.json()['id']}"
        wait_for("the order is paid and shipped", lambda: client.get(url).json()["status"] == "shipped")
        print("OK: order shipped (API, payment worker, shipping worker, fake provider)")

        csv = f"sku,name,price\nSMOKE-{uuid.uuid4().hex[:8]},Smoke,1.00\n".encode()
        job = client.post("/imports", files={"file": ("smoke.csv", csv)})
        assert job.status_code == 202, job.text
        wait_for("the import completes",
                 lambda: client.get(f"/imports/{job.json()['id']}").json()["status"] == "completed")
        print("OK: import completed (the API and the worker share the uploaded file)")

    logs = compose("logs", "--no-color")
    leaked = [name for name in ("secret_key", "webhook_secret", "db_password")
              if compose("exec", "-T", "api", "cat", f"/secrets/{name}").strip() in logs]
    if leaked:
        sys.exit(f"FAILED: found in the logs: {leaked}")  # names only, never the values
    print("OK: no generated secret appears in the logs")


if __name__ == "__main__":
    main()
