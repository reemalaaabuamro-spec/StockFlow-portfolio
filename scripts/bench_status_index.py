"""An index for the status filter: none, composite or partial? Measurement only, no schema change.

    python -m scripts.bench_status_index

Every run takes a fresh copy of <name>_bench (<name>_status_bench, dropped afterwards), so all
runs start from the same pages. Reads: GET /orders?status=... through the API, giant company.
Writes: new orders walk payment_pending -> paid -> shipping_pending -> shipped, one UPDATE per
transaction. Writes docs/perf/status-index.md.
"""

import os
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import make_url

load_dotenv()
base_url = make_url(os.environ["DATABASE_URL"])
name = base_url.database.removesuffix("_bench")
source, copy = f"{name}_bench", f"{name}_status_bench"
url = base_url.set(database=copy)
os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)  # before any app import

import httpx  # noqa: E402
import psutil  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from app.auth.security import create_token  # noqa: E402
from scripts.bench_single import percentile  # noqa: E402

INDEX = "ix_bench_status"
RARE = "('payment_conflict', 'payment_review', 'shipping_review')"
VARIANTS = {
    "none": None,
    "composite": f"CREATE INDEX {INDEX} ON orders (organization_id, status, created_at, id)",
    "partial": f"CREATE INDEX {INDEX} ON orders (organization_id, status, created_at, id) WHERE status IN {RARE}",
}
ORDER = ["none", "composite", "partial", "partial", "composite", "none"]
FILTERS = ["payment_conflict", "paid"]
REQUESTS, WARMUP, ORDERS = 50, 10, 2_000
STEPS = ["paid", "shipping_pending", "shipped"]


def main():
    server_db = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    reads, writes, plans, sizes = [], [], {}, {}
    conditions = f"CPU {psutil.cpu_percent(interval=2):.0f} % busy, {psutil.virtual_memory().available / 1e9:.1f} GB RAM free"
    for number, variant in enumerate(ORDER, 1):
        with server_db.connect() as db:
            db.execute(text(f'CREATE DATABASE "{copy}" TEMPLATE "{source}"'))  # fails if it exists
        try:
            run(number, variant, reads, writes, plans, sizes)
        finally:
            with server_db.connect() as db:
                db.execute(text(f'DROP DATABASE "{copy}" WITH (FORCE)'))
    report(conditions, reads, writes, plans, sizes)


def run(number, variant, reads, writes, plans, sizes):
    engine = create_engine(url, isolation_level="AUTOCOMMIT")
    with engine.connect() as db:
        if VARIANTS[variant]:
            db.execute(text(VARIANTS[variant]))
            sizes[variant] = db.scalar(text(f"SELECT pg_relation_size('{INDEX}')")) / 1e6
        db.execute(text("VACUUM ANALYZE orders"))
        user = db.scalar(text("SELECT user_id FROM memberships WHERE organization_id = 1 AND role = 'admin'"))
    engine.dispose()

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning",
         "--no-access-log"],
    )
    try:
        client = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=60, trust_env=False,
                              headers={"Authorization": f"Bearer {create_token(user, 1)}"})
        for _ in range(200):
            try:
                client.get("/docs")
                break
            except httpx.HTTPError:
                time.sleep(0.1)
        for status in FILTERS:
            times = []
            for i in range(WARMUP + REQUESTS):
                start = time.perf_counter()
                client.get("/orders", params={"status": status}).raise_for_status()
                if i >= WARMUP:
                    times.append((time.perf_counter() - start) * 1000)
            reads.append((number, variant, status, percentile(times, 50), percentile(times, 95)))
            print("read  run %d %-9s %-16s p50 %6.1f  p95 %6.1f ms" % reads[-1], flush=True)
    finally:
        server.kill()
        server.wait()

    engine = create_engine(url, isolation_level="AUTOCOMMIT")
    counters = text("SELECT n_tup_upd, n_tup_hot_upd FROM pg_stat_user_tables WHERE relname = 'orders'")
    with engine.connect() as db:
        time.sleep(1.5)  # statistics arrive a moment late
        index_scans = db.scalar(text("SELECT idx_scan FROM pg_stat_user_indexes WHERE indexrelname = :i"),
                                {"i": INDEX})
        # The app sends the status as a parameter; EXPLAIN here with a value shows the plan for it.
        plans[variant] = "\n".join(db.execute(text(
            "EXPLAIN (ANALYZE, BUFFERS) SELECT id, status, total_amount, item_count, created_by, created_at"
            " FROM orders WHERE organization_id = 1 AND status = 'payment_conflict'"
            " ORDER BY created_at DESC, id DESC LIMIT 51")).scalars())
        ids = list(db.execute(text(
            "INSERT INTO orders (organization_id, warehouse_id, status, created_by, total_amount, item_count)"
            " SELECT 1, 1, 'payment_pending', :u, 10, 1 FROM generate_series(1, :n) RETURNING id"),
            {"u": user, "n": ORDERS}).scalars())
    engine.dispose()
    time.sleep(1.5)

    engine = create_engine(url, isolation_level="AUTOCOMMIT")
    with engine.connect() as db:
        db.execute(text("SET synchronous_commit = off"))  # disk flushes would drown the difference
        before = db.execute(counters).one()
        wal = db.scalar(text("SELECT pg_current_wal_lsn()"))
        change = text("UPDATE orders SET status = :s WHERE id = :id")
        start = time.perf_counter()
        for status in STEPS:
            for order_id in ids:
                db.execute(change, {"s": status, "id": order_id})
        elapsed = time.perf_counter() - start
        wal_bytes = db.scalar(text("SELECT pg_wal_lsn_diff(pg_current_wal_lsn(), :w)"), {"w": wal})
    engine.dispose()  # a closing session hands over its statistics
    time.sleep(1.5)
    engine = create_engine(url)
    with engine.connect() as db:
        after = db.execute(counters).one()
    engine.dispose()
    updates, hot = after[0] - before[0], after[1] - before[1]
    assert updates == ORDERS * len(STEPS), f"statistics not complete: {updates}"
    writes.append((number, variant, elapsed * 1e6 / updates, hot / updates, float(wal_bytes) / updates,
                   index_scans))
    print("write run %d %-9s %.0f us per update, HOT %.0f%%, WAL %.0f bytes" %
          (number, variant, writes[-1][2], writes[-1][3] * 100, writes[-1][4]), flush=True)


def report(conditions, reads, writes, plans, sizes):
    lines = [
        "# Index for the status filter: none, composite, partial",
        "",
        f"{datetime.now():%Y-%m-%d %H:%M}. Before the first run: {conditions}. A fresh database copy per run.",
        "composite: (organization_id, status, created_at, id). partial: the same, only for",
        f"status IN {RARE}. All runs also have the list index (organization_id, created_at, id).",
        f"Reads: giant company, {REQUESTS} requests after {WARMUP} warm-up. Writes: {ORDERS:,} new orders,"
        f" {len(STEPS)} status changes each,",
        "one transaction per change, synchronous_commit off. WAL is server-wide, so other activity would add to it.",
        "",
        "## Reads, ms",
        "",
        "| run | index | status filter | p50 | p95 |",
        "|---|---|---|---|---|",
        *[f"| {n} | {v} | {s} | {a:.1f} | {b:.1f} |" for n, v, s, a, b in reads],
        "",
        "## Status changes",
        "",
        "| run | index | µs per update | HOT updates | WAL bytes per update | scans of the index by the reads |",
        "|---|---|---|---|---|---|",
        *[f"| {n} | {v} | {us:.0f} | {hot:.0%} | {wal:.0f} | {'-' if scans is None else scans} |"
          for n, v, us, hot, wal, scans in writes],
        "",
        "Index size: " + ", ".join(f"{v} {mb:.1f} MB" for v, mb in sizes.items()) + ".",
        "",
    ]
    for variant, plan in plans.items():
        lines += [f"## Plan for payment_conflict: {variant}", "", "```", plan, "```", ""]
    Path("docs/perf/status-index.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
