"""What does the dashboard cost the database? Measured on the benchmark companies (see bench_seed.py), before it is accepted.

    python -m scripts.bench_dashboard

Works on a throwaway copy of <name>_bench (about 1 million orders), brought to the current schema. bench_seed makes no
stock, so this script adds some: one row per live product in the company's warehouse, about 15 % of them under 10 pieces.
Measured in the same process, without HTTP (so: the application's code and the database, not the network):
GET /dashboard for the giant, a medium and a small company, with every statement it sends timed one by one; and
GET /orders for the two tabs that have no count. The low stock count is measured without and with a partial index.
Writes docs/perf/dashboard.md. Read the numbers against each other: laptop, one process.
"""

import os
import statistics
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from sqlalchemy.engine import make_url

url = make_url(os.environ["DATABASE_URL"])
name = url.database.removesuffix("_bench").removesuffix("_test")
source, copy = f"{name}_bench", f"{name}_dash_bench"
os.environ["DATABASE_URL"] = url.set(database=copy).render_as_string(hide_password=False)  # before any app import

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event, text  # noqa: E402

from app.auth.security import create_token  # noqa: E402
from app.db import engine  # noqa: E402
from app.main import app  # noqa: E402

COMPANIES = [(1, "giant"), (2, "medium"), (7, "small")]
VARIANTS = {"no index": [], "partial index on low stock": [
    "CREATE INDEX ix_bench_low ON stock (organization_id) WHERE quantity < 10"]}
REQUESTS, WARMUP = 100, 10
TABS = {
    "Active": "?status=payment_pending&status=paid&status=shipping_pending&limit=50",
    "Shipped": "?status=shipped&limit=50",
    "Needs attention": "?status=payment_review&status=shipping_review&status=payment_conflict&limit=50",
}


def percentile(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, round(q * (len(values) - 1)))]


def short(statement: str) -> str:
    """The start of the statement, and the table it reads, enough to tell them apart."""
    statement = " ".join(statement.split())
    table = statement.split(" FROM ")[1].split()[0] if " FROM " in statement else ""
    return f"{statement[:50]} … FROM {table}" if table else statement[:70]


def main():
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as db:
        db.execute(text(f'DROP DATABASE IF EXISTS "{copy}" WITH (FORCE)'))
        db.execute(text(f'CREATE DATABASE "{copy}" TEMPLATE "{source}"'))
    try:
        command.upgrade(Config("alembic.ini"), "head")
        results = run()
    finally:
        engine.dispose()
        with admin.connect() as db:
            db.execute(text(f'DROP DATABASE IF EXISTS "{copy}" WITH (FORCE)'))
    report(results)


def run():
    with engine.begin() as db:
        for company, _ in COMPANIES:
            db.execute(text(
                "INSERT INTO stock (organization_id, warehouse_id, product_id, quantity)"
                " SELECT organization_id, :w, id, CASE WHEN random() < 0.15 THEN floor(random() * 10) ELSE 10 + floor(random() * 500) END"
                " FROM products WHERE organization_id = :o ON CONFLICT DO NOTHING"), {"o": company, "w": company})
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        db.execute(text("VACUUM ANALYZE"))
        sizes = dict(db.execute(text("SELECT organization_id, count(*) FROM stock WHERE organization_id IN (1, 2, 7) GROUP BY 1")).all())
    timings = defaultdict(list)  # statement -> milliseconds, of the request being measured

    @event.listens_for(engine, "before_cursor_execute")
    def start(conn, cursor, statement, parameters, context, executemany):
        context._t = time.perf_counter()

    @event.listens_for(engine, "after_cursor_execute")
    def stop(conn, cursor, statement, parameters, context, executemany):
        timings[short(statement)].append((time.perf_counter() - context._t) * 1000)

    client = TestClient(app)
    results = {"sizes": sizes, "dashboard": [], "statements": [], "tabs": []}
    for variant, statements in VARIANTS.items():
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
            for sql in statements:
                db.execute(text(sql))
            db.execute(text("VACUUM ANALYZE stock"))
        for company, label in COMPANIES:
            with engine.connect() as db:
                user = db.scalar(text("SELECT user_id FROM memberships WHERE organization_id = :o AND role = 'admin'"), {"o": company})
            headers = {"Authorization": f"Bearer {create_token(user, company)}"}
            times = []
            timings.clear()
            for i in range(WARMUP + REQUESTS):
                start_ = time.perf_counter()
                response = client.get("/dashboard", headers=headers)
                assert response.status_code == 200, response.text
                if i == WARMUP - 1:
                    timings.clear()
                if i >= WARMUP:
                    times.append((time.perf_counter() - start_) * 1000)
            results["dashboard"].append((variant, label, statistics.median(times), percentile(times, 0.95), response.json()["low_stock"]["count"]))
            for statement, values in timings.items():
                results["statements"].append((variant, label, statement, statistics.median(values), percentile(values, 0.95)))
            if variant == "no index":
                for tab, query in TABS.items():
                    times = []
                    for i in range(WARMUP + REQUESTS):
                        start_ = time.perf_counter()
                        assert client.get(f"/orders{query}", headers=headers).status_code == 200
                        if i >= WARMUP:
                            times.append((time.perf_counter() - start_) * 1000)
                    results["tabs"].append((label, tab, statistics.median(times), percentile(times, 0.95)))
    return results


def report(results):
    sizes = results["sizes"]
    lines = [
        "# The dashboard, measured",
        "",
        f"{datetime.now():%Y-%m-%d %H:%M}. Generated by `python -m scripts.bench_dashboard`. A copy of the benchmark database (about 1 million orders:",
        "giant 500,000, medium 50,000, small 2,700). bench_seed has no stock, so one row per live product was added, about 15 % under 10 pieces:",
        f"stock rows: giant {sizes[1]:,}, medium {sizes[2]:,}, small {sizes[7]:,}. In one process, without HTTP: the code and the database, not the network.",
        f"{REQUESTS} requests after {WARMUP} warm-up, p50 / p95 in ms. Laptop, so read the numbers against each other.",
        "",
        "## GET /dashboard, the whole endpoint",
        "",
        "| low stock | company | p50 | p95 | low stock rows |",
        "|---|---|---|---|---|",
        *[f"| {v} | {c} | {p50:.1f} | {p95:.1f} | {n:,} |" for v, c, p50, p95, n in results["dashboard"]],
        "",
        "## Each statement of it (p50 / p95)",
        "",
        "| low stock | company | statement | p50 | p95 |",
        "|---|---|---|---|---|",
        *[f"| {v} | {c} | `{s}` | {p50:.2f} | {p95:.2f} |" for v, c, s, p50, p95 in results["statements"]],
        "",
        "## GET /orders for the tabs without a count, first page of 50",
        "",
        "| company | tab | p50 | p95 |",
        "|---|---|---|---|",
        *[f"| {c} | {t} | {p50:.1f} | {p95:.1f} |" for c, t, p50, p95 in results["tabs"]],
        "",
    ]
    target = Path("docs/perf/dashboard.md")
    target.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
