"""Stock movement history: which index, if any? Measurement only, no schema change.

    python -m scripts.bench_movements

bench_seed has no stock movements, so this script builds its own database <name>_moves_seed with the same company
sizes (1 giant: 20,000 products in 5 warehouses, each product in 2 of them; 5 medium: 5,000 products, 2 warehouses;
94 small: 500 products, 1 warehouse) and 6 movements per stock row, ids interleaved between companies as in life.
Every variant runs on a fresh copy of it. Both databases are dropped at the end.
Reads: the statement the API would send (movements joined to stock for the product or warehouse filter), straight
to the database. Writes: what an order adds, 3 movement rows in one transaction, committed.
Writes docs/perf/stock-movements.md.
"""

import os
import statistics
import time
from datetime import datetime
from pathlib import Path

from sqlalchemy.engine import make_url

url = make_url(os.environ["DATABASE_URL"])
name = url.database.removesuffix("_bench").removesuffix("_test")
seed_db, run_db = f"{name}_moves_seed", f"{name}_moves_run"
url = url.set(database=run_db)
os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)  # before any app import

from sqlalchemy import create_engine, text  # noqa: E402

# first company, last company, products, warehouses, warehouses per product
TIERS = [(1, 1, 20_000, 5, 2), (2, 6, 5_000, 2, 2), (7, 100, 500, 1, 1)]
GIANT, MEDIUM, SMALL = 1, 2, 7
PER_STOCK = 6
VARIANTS = {
    "none": [],
    "(org, stock, id desc)": ["CREATE INDEX ix_bench_a ON stock_movements (organization_id, stock_id, id DESC)"],
    "(org, id desc)": ["CREATE INDEX ix_bench_b ON stock_movements (organization_id, id DESC)"],
    "both": [
        "CREATE INDEX ix_bench_a ON stock_movements (organization_id, stock_id, id DESC)",
        "CREATE INDEX ix_bench_b ON stock_movements (organization_id, id DESC)",
    ],
    "(org, stock, id desc) + stock (org, product)": [
        "CREATE INDEX ix_bench_a ON stock_movements (organization_id, stock_id, id DESC)",
        "CREATE INDEX ix_bench_s ON stock (organization_id, product_id)",
    ],
    "(org, stock, id desc) + stock (org, product), no prepared statements": [
        "CREATE INDEX ix_bench_a ON stock_movements (organization_id, stock_id, id DESC)",
        "CREATE INDEX ix_bench_s ON stock (organization_id, product_id)",
    ],
    "(org, stock, id desc) + stock (org, product), custom plans (SET plan_cache_mode)": [
        "CREATE INDEX ix_bench_a ON stock_movements (organization_id, stock_id, id DESC)",
        "CREATE INDEX ix_bench_s ON stock (organization_id, product_id)",
    ],
    "stock (org, product) only": ["CREATE INDEX ix_bench_s ON stock (organization_id, product_id)"],
    "(org, id desc) + stock (org, product)": [
        "CREATE INDEX ix_bench_b ON stock_movements (organization_id, id DESC)",
        "CREATE INDEX ix_bench_s ON stock (organization_id, product_id)",
    ],
}
ORDER = ["none", "(org, stock, id desc)", "(org, id desc)", "both", "(org, stock, id desc) + stock (org, product)",
         "stock (org, product) only", "(org, stock, id desc) + stock (org, product), no prepared statements",
         "(org, stock, id desc) + stock (org, product), custom plans (SET plan_cache_mode)", "none",
         "(org, stock, id desc) + stock (org, product)",
         "(org, stock, id desc) + stock (org, product), custom plans (SET plan_cache_mode)"]
REQUESTS, WARMUP = 30, 5
WRITE_ORDERS = 200

SELECT = (
    "SELECT m.id, m.stock_id, s.product_id, s.warehouse_id, m.change, m.reason, m.order_id, m.created_at"
    " FROM stock_movements m JOIN stock s ON s.organization_id = m.organization_id AND s.id = m.stock_id"
    " WHERE m.organization_id = :o AND {filter}{cursor} ORDER BY m.id DESC LIMIT 51"
)


def percentile(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, round(q * (len(values) - 1)))]


def seed(server):
    with server.connect() as db:
        db.execute(text(f'DROP DATABASE IF EXISTS "{seed_db}" WITH (FORCE)'))
        db.execute(text(f'CREATE DATABASE "{seed_db}"'))
    from alembic import command
    from alembic.config import Config

    os.environ["DATABASE_URL"] = url.set(database=seed_db).render_as_string(hide_password=False)
    command.upgrade(Config("alembic.ini"), "head")
    engine = create_engine(url.set(database=seed_db))
    with engine.begin() as db:
        # Migration 0016 made the two indexes this script is about: start without them, the variants add them back.
        db.execute(text("DROP INDEX IF EXISTS ix_stock_org_product, ix_stock_movements_org_stock_id"))
        db.execute(text("SELECT setseed(0.42)"))
        db.execute(text("CREATE TEMP TABLE tier (org int, products int, whs int, per int) ON COMMIT DROP"))
        for first, last, products, whs, per in TIERS:
            db.execute(text("INSERT INTO tier SELECT g, :p, :w, :k FROM generate_series(CAST(:a AS int), CAST(:b AS int)) g"),
                       {"a": first, "b": last, "p": products, "w": whs, "k": per})
        db.execute(text("INSERT INTO organizations (id, name) SELECT org, 'Company ' || org FROM tier"))
        db.execute(text("INSERT INTO warehouses (organization_id, name)"
                        " SELECT org, 'Warehouse ' || w FROM tier, generate_series(1, whs) w ORDER BY org, w"))
        # +1 product per company that never gets stock: "a product nothing ever happened to"
        db.execute(text("INSERT INTO products (organization_id, sku, name, price)"
                        " SELECT org, 'SKU-' || n, 'Product ' || n, 1 FROM tier, generate_series(0, products) n ORDER BY org, n"))
        db.execute(text(
            "INSERT INTO stock (organization_id, warehouse_id, product_id, quantity)"
            " SELECT p.organization_id, w.id, p.id, 100"
            " FROM tier t"
            " JOIN products p ON p.organization_id = t.org AND p.sku <> 'SKU-0'"
            " JOIN LATERAL (SELECT id, row_number() OVER (ORDER BY id) AS pos FROM warehouses"
            "               WHERE organization_id = t.org) w"
            "   ON ((CAST(substring(p.sku from 5) AS int) + w.pos) % t.whs) < t.per"
            " ORDER BY p.id, w.id"))
        db.execute(text(
            "INSERT INTO stock_movements (organization_id, stock_id, change, reason, created_at)"
            " SELECT s.organization_id, s.id, CASE WHEN k % 3 = 0 THEN 10 ELSE -1 END,"
            "        CASE WHEN k % 3 = 0 THEN 'receipt' ELSE 'order' END,"
            "        now() - (random() * interval '365 days')"
            f" FROM stock s, generate_series(1, {PER_STOCK}) k ORDER BY random()"))
    with engine.connect() as db:
        db.execution_options(isolation_level="AUTOCOMMIT").execute(text("VACUUM ANALYZE"))
    engine.dispose()
    os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)


def plan_of(db, sql, params):
    plan = db.execute(text("EXPLAIN (FORMAT JSON) " + sql), params).scalar()[0]["Plan"]
    found = []

    def walk(node):
        if node["Node Type"] in ("Seq Scan", "Index Scan", "Bitmap Index Scan", "Index Only Scan", "Nested Loop",
                                 "Hash Join", "Merge Join", "Sort", "Incremental Sort", "Limit"):
            found.append(node['Node Type'] + (f" ({node['Index Name']})" if 'Index Name' in node else f" on {node.get('Relation Name', '')}"))
        for child in node.get("Plans", []):
            walk(child)

    walk(plan)
    return ", ".join(found)


def main():
    server = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    reads, writes, sizes, counts, details = [], [], {}, {}, {}
    seed(server)
    with server.connect() as db:  # alembic leaves a connection behind, and a template must have none
        db.execute(text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :d AND pid <> pg_backend_pid()"),
                   {"d": seed_db})
    try:
        for number, variant in enumerate(ORDER, 1):
            with server.connect() as db:
                db.execute(text(f'DROP DATABASE IF EXISTS "{run_db}" WITH (FORCE)'))
                db.execute(text(f'CREATE DATABASE "{run_db}" TEMPLATE "{seed_db}"'))
            run(number, variant, reads, writes, sizes, counts, details)
    finally:
        with server.connect() as db:
            for database in (run_db, seed_db):
                db.execute(text(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)'))
    report(reads, writes, sizes, counts, details)


def run(number, variant, reads, writes, sizes, counts, details):
    # psycopg 3 prepares a statement after 5 executions of it (prepare_threshold); None turns that off
    options = {"connect_args": {"prepare_threshold": None}} if "no prepared" in variant else {}
    engine = create_engine(url, isolation_level="AUTOCOMMIT", **options)
    with engine.connect() as db:
        for sql in VARIANTS[variant]:
            db.execute(text(sql))
        if "SET plan_cache_mode" in variant:  # what the endpoint does for its own transaction (ADR 0017)
            db.execute(text("SET plan_cache_mode = force_custom_plan"))
        sizes[variant] = float(db.scalar(text(
            "SELECT coalesce(sum(pg_relation_size(indexrelid)), 0) FROM pg_index"
            " WHERE indexrelid::regclass::text LIKE 'ix_bench%'"))) / 1e6
        db.execute(text("VACUUM ANALYZE stock_movements"))
        db.execute(text("VACUUM ANALYZE stock"))
        counts.update({o: n for o, n in db.execute(text(
            "SELECT organization_id, count(*) FROM stock_movements WHERE organization_id IN (1, 2, 7) GROUP BY 1")).all()})
        for company, label in ((GIANT, "giant"), (MEDIUM, "medium"), (SMALL, "small")):
            product = db.scalar(text("SELECT product_id FROM stock WHERE organization_id = :o ORDER BY id LIMIT 1"), {"o": company})
            unused = db.scalar(text("SELECT id FROM products WHERE organization_id = :o AND sku = 'SKU-0'"), {"o": company})
            warehouse = db.scalar(text("SELECT id FROM warehouses WHERE organization_id = :o ORDER BY id LIMIT 1"), {"o": company})
            oldest = db.scalar(text("SELECT min(id) + 200 FROM stock_movements WHERE organization_id = :o"), {"o": company})
            cases = [
                ("product, first page", "s.product_id = :f", "", product),
                ("product that never moved", "s.product_id = :f", "", unused),
                ("warehouse, first page", "s.warehouse_id = :f", "", warehouse),
                ("warehouse, near the oldest", "s.warehouse_id = :f", " AND m.id < :c", warehouse),
            ]
            for case, filt, cursor, value in cases:
                sql = SELECT.format(filter=filt, cursor=cursor)
                params = {"o": company, "f": value, **({"c": oldest} if cursor else {})}
                times = []
                for i in range(WARMUP + REQUESTS):
                    started = time.perf_counter()
                    rows = db.execute(text(sql), params).all()
                    if i >= WARMUP:
                        times.append((time.perf_counter() - started) * 1000)
                reads.append((number, variant, label, case, len(rows), statistics.median(times),
                              percentile(times, 0.95), plan_of(db, sql, params) if label == "giant" else ""))
        # psycopg 3 prepares a statement after 5 executions and PostgreSQL may then switch to one generic plan
        # that ignores the parameter values: this is the plan the API gets on a warm connection.
        warehouse = db.scalar(text("SELECT id FROM warehouses WHERE organization_id = 1 ORDER BY id LIMIT 1"))
        db.execute(text("SET plan_cache_mode = force_generic_plan"))
        db.execute(text("PREPARE q(int, int) AS " + SELECT.format(filter="s.warehouse_id = $2", cursor="").replace(":o", "$1")))
        details[variant] = "\n".join(r[0] for r in db.execute(
            text(f"EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF) EXECUTE q(1, {warehouse})")))
        db.execute(text("DEALLOCATE q"))
        db.execute(text("RESET plan_cache_mode"))
        writes.append((number, variant, *measure_writes(db)))
    engine.dispose()


def measure_writes(db):
    """(1) What an order adds: 3 movement rows in one committed transaction, median of 5 passes of 200 orders.
    (2) The index cost without the disk flush of a commit: 20,000 single inserts in one transaction, rolled back."""
    stock_ids = [r[0] for r in db.execute(text("SELECT id FROM stock WHERE organization_id = 1 ORDER BY id LIMIT 3000")).all()]
    raw = db.connection.driver_connection  # psycopg connection: autocommit off for one transaction at a time
    passes = []
    for _ in range(5):
        started = time.perf_counter()
        for n in range(WRITE_ORDERS):
            with _tx(raw) as cur:
                for k in range(3):
                    cur.execute("INSERT INTO stock_movements (organization_id, stock_id, change, reason)"
                                " VALUES (1, %s, -1, 'order')", (stock_ids[(n * 3 + k) % len(stock_ids)],))
        passes.append((time.perf_counter() - started) / WRITE_ORDERS * 1e6)
    raw.autocommit = False
    cur = raw.cursor()
    started = time.perf_counter()
    for n in range(20_000):
        cur.execute("INSERT INTO stock_movements (organization_id, stock_id, change, reason) VALUES (1, %s, -1, 'order')",
                    (stock_ids[n % len(stock_ids)],))
    per_row = (time.perf_counter() - started) / 20_000 * 1e6
    raw.rollback()
    raw.autocommit = True
    return statistics.median(passes), per_row


class _tx:
    def __init__(self, raw):
        self.raw = raw

    def __enter__(self):
        self.raw.autocommit = False
        self.cur = self.raw.cursor()
        return self.cur

    def __exit__(self, kind, value, trace):
        self.cur.close()
        (self.raw.rollback if kind else self.raw.commit)()
        self.raw.autocommit = True


def report(reads, writes, sizes, counts, details):
    lines = [
        "# Stock movement history",
        "",
        f"{datetime.now():%Y-%m-%d %H:%M}. Generated by `python -m scripts.bench_movements`. PostgreSQL in a container on a laptop,",
        f"so read the numbers against each other, not as absolute. Movements at the start: giant company {counts[1]:,},",
        f"each medium {counts[2]:,}, each small {counts[7]:,} (6 per stock row, ids interleaved between companies).",
        f"A fresh copy of the same data per run. Reads: {REQUESTS} timed executions after {WARMUP} warm-up, `LIMIT 51`,",
        "straight to the database (not HTTP), joined to `stock` for the product or warehouse filter.",
        "`product that never moved` has no stock row at all: the worst case for a plan that walks the company's history newest first.",
        "`warehouse, near the oldest` asks for the page after id = (smallest id of the company + 200): the cursor deep in history.",
        "Differences of a factor 2 at p95 between runs of the same configuration happen (compare the two `none` runs).",
        "",
        "## Reads, ms (p50 / p95), and rows returned",
        "",
        "| run | variant | company | case | rows | p50 | p95 |",
        "|---|---|---|---|---|---|---|",
    ]
    for number, variant, label, case, rows, p50, p95, _ in reads:
        lines.append(f"| {number} | {variant} | {label} | {case} | {rows} | {p50:.2f} | {p95:.2f} |")
    lines += ["", "## Plans, giant company (what the database did)", "", "| variant | case | plan |", "|---|---|---|"]
    seen = set()
    for number, variant, label, case, rows, p50, p95, plan in reads:
        if label == "giant" and (variant, case) not in seen:
            seen.add((variant, case))
            lines.append(f"| {variant} | {case} | {plan} |")
    lines += ["", "## Writes: one order = 3 movement rows in one committed transaction (median of 5 passes of 200), and the bare row cost", "",
              "| run | variant | index size, MB | µs per order (commit included) | µs per row, no commit |", "|---|---|---|---|---|"]
    for number, variant, micro, per_row in writes:
        lines.append(f"| {number} | {variant} | {sizes[variant]:.1f} | {micro:.0f} | {per_row:.0f} |")
    lines += ["", "## The giant company's warehouse query, with a generic plan, as a warm connection runs it (EXPLAIN ANALYZE, last run of each variant)", ""]
    for variant, text_ in details.items():
        lines += [f"### {variant}", "", "```", text_, "```", ""]
    target = Path("docs/perf/stock-movements.md")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(target.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
