"""What does the order list index cost on writes? Works on a throwaway copy of <name>_bench.

    python -m scripts.bench_write

Two measurements, alternating without / with ix_orders_org_created_id:
POST /orders through the API (one user), and a bare INSERT of many orders rows, rolled back.
The copy (<name>_write_bench) is dropped at the end. Writes docs/perf/index-write-cost.md.
"""

import os
import socket
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import make_url

load_dotenv()
base_url = make_url(os.environ["DATABASE_URL"])
name = base_url.database.removesuffix("_bench")
source, copy = f"{name}_bench", f"{name}_write_bench"
url = base_url.set(database=copy)
os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)  # before any app import

import httpx  # noqa: E402
import psutil  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from app.auth.security import create_token  # noqa: E402
from scripts.bench_single import percentile  # noqa: E402  (imported after DATABASE_URL: it keeps *_bench)

ORDER = ["without", "with", "with", "without", "without", "with"]
REQUESTS, WARMUP, ROWS, ROW_PASSES = 300, 30, 20_000, 5
INDEX = "ix_orders_org_created_id"


def main():
    server_db = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with server_db.connect() as db:
        db.execute(text(f'CREATE DATABASE "{copy}" TEMPLATE "{source}"'))  # fails if it already exists
    try:
        measure()
    finally:
        with server_db.connect() as db:
            db.execute(text(f'DROP DATABASE "{copy}" WITH (FORCE)'))


def measure():
    engine = create_engine(url)
    with engine.begin() as db:
        user = db.scalar(text("SELECT user_id FROM memberships WHERE organization_id = 1 AND role = 'admin'"))
        product = db.scalar(text("SELECT min(id) FROM products WHERE organization_id = 1"))
        db.execute(
            text("INSERT INTO stock (organization_id, warehouse_id, product_id, quantity)"
                 " SELECT 1, 1, id, 1000000 FROM products WHERE organization_id = 1 AND id < :p + 20"),
            {"p": product},
        )
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning",
         "--no-access-log"],
    )
    api, rows = [], []
    try:
        client = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=60, trust_env=False,
                              headers={"Authorization": f"Bearer {create_token(user, 1)}"})
        for _ in range(200):
            try:
                client.get("/docs")
                break
            except httpx.HTTPError:
                time.sleep(0.1)
        conditions = f"CPU {psutil.cpu_percent(interval=2):.0f} % busy, {psutil.virtual_memory().available / 1e9:.1f} GB RAM free"
        sent = 0
        for number, side in enumerate(ORDER, 1):
            with engine.begin() as db:
                db.execute(text(f"DROP INDEX IF EXISTS {INDEX}"))
                if side == "with":
                    db.execute(text(f"CREATE INDEX {INDEX} ON orders (organization_id, created_at, id)"))
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
                db.execute(text("VACUUM ANALYZE orders"))
            times = []
            for i in range(WARMUP + REQUESTS):
                sent += 1
                body = {"warehouse_id": 1, "payment_token": "tok_ok",
                        "items": [{"product_id": product + sent % 20, "quantity": 1}]}
                start = time.perf_counter()
                response = client.post("/orders", json=body, headers={"Idempotency-Key": uuid.uuid4().hex})
                elapsed = (time.perf_counter() - start) * 1000
                assert response.status_code == 201, response.text
                if i >= WARMUP:
                    times.append(elapsed)
            api.append((number, side, percentile(times, 50), percentile(times, 95)))
            print("POST  run %d %-8s p50 %.1f  p95 %.1f ms" % api[-1], flush=True)

            inserts = []
            for _ in range(ROW_PASSES):
                with engine.connect() as db:  # never committed
                    start = time.perf_counter()
                    db.execute(
                        text("INSERT INTO orders (organization_id, warehouse_id, status, created_by,"
                             " total_amount, item_count)"
                             " SELECT 1, 1, 'paid', :u, 10, 1 FROM generate_series(1, :n)"),
                        {"u": user, "n": ROWS},
                    )
                    inserts.append((time.perf_counter() - start) * 1e6 / ROWS)
                    db.rollback()
            rows.append((number, side, sorted(inserts)[ROW_PASSES // 2]))
            print("rows  run %d %-8s %.1f us per row" % rows[-1], flush=True)
    finally:
        server.kill()
        server.wait()
        engine.dispose()

    lines = [
        "# What the order list index costs on writes",
        "",
        f"{datetime.now():%Y-%m-%d %H:%M}. Before the run: {conditions}.",
        "Throwaway copy of the benchmark database (about 1 million orders). Runs in the order shown.",
        f"POST /orders: one user, {REQUESTS} requests after {WARMUP} warm-up, one product per order, giant company.",
        f"Bare insert: {ROWS:,} orders rows in one statement, rolled back, median of {ROW_PASSES};",
        "it includes the other indexes and foreign key checks of the table.",
        "",
        "| run | index | POST p50 ms | POST p95 ms | insert, µs per row |",
        "|---|---|---|---|---|",
        *[f"| {n} | {side} | {p50:.1f} | {p95:.1f} | {us:.1f} |"
          for (n, side, p50, p95), (_, _, us) in zip(api, rows)],
        "",
        "Not measured: many users writing at once, and disk growth over time.",
        "Updates of status are not affected by this index: none of its columns ever changes.",
        "",
    ]
    Path("docs/perf/index-write-cost.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
