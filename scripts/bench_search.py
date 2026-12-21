"""Searching products by name or SKU: which index, if any? Measurement only, no schema change.

    python -m scripts.bench_search

The data of bench_seed is no use here: every product is called "Product 123" with SKU "SKU-123", so a
search matches everything or nothing. This script builds its own database <name>_search_seed with realistic
names ("Premium Stapler Black 12 mm", SKU "STA-PRE-004512") and the same company sizes as bench_seed
(20,000 / 5 x 5,000 / 94 x 500 products). Every variant runs on a fresh copy, so all start from the same pages.
Both databases are dropped at the end. Reads: the statement the API would send, straight to the database
(what an index changes is the plan, not the HTTP layer). Writes: bulk insert, single inserts, single renames.
Writes docs/perf/product-search.md.
"""

import os
import re
import statistics
import time
from datetime import datetime
from pathlib import Path

from sqlalchemy.engine import make_url

url = make_url(os.environ["DATABASE_URL"])
name = url.database.removesuffix("_bench").removesuffix("_test")
seed_db, run_db = f"{name}_search_seed", f"{name}_search_run"
url = url.set(database=run_db)
os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)  # before any app import

from sqlalchemy import create_engine, text  # noqa: E402

TIERS = [(1, 1, 20_000), (2, 6, 5_000), (7, 100, 500)]  # first company, last company, products each
GIANT, MEDIUM, SMALL = 1, 2, 7
ADJECTIVES = ["Premium", "Basic", "Compact", "Heavy Duty", "Portable", "Classic", "Smart", "Mini", "Pro", "Eco",
              "Wireless", "Industrial", "Deluxe", "Slim", "Rugged", "Silent", "Folding", "Magnetic", "Digital", "Manual"]
NOUNS = ["Stapler", "Laptop", "Mouse", "Keyboard", "Monitor", "Desk", "Chair", "Lamp", "Cable", "Charger", "Printer",
         "Scanner", "Notebook", "Pen", "Marker", "Folder", "Binder", "Shelf", "Drawer", "Cabinet", "Router", "Switch",
         "Speaker", "Headset", "Webcam", "Tablet", "Dock", "Adapter", "Battery", "Fan", "Heater", "Kettle", "Bottle",
         "Mug", "Bag", "Backpack", "Tape", "Scissors", "Ruler", "Clock", "Calendar", "Whiteboard", "Projector",
         "Screen", "Stand", "Mat", "Hub", "Tray", "Box", "Label"]
COLOURS = ["Black", "White", "Grey", "Blue", "Red", "Green", "Silver", "Orange", "Yellow", "Brown"]
VARIANTS = {
    "none": [],
    "trigram, two indexes": [
        "CREATE EXTENSION IF NOT EXISTS pg_trgm",
        "CREATE INDEX ix_bench_name ON products USING gin (name gin_trgm_ops)",
        "CREATE INDEX ix_bench_sku ON products USING gin (sku gin_trgm_ops)",
    ],
    "trigram, one index": [
        "CREATE EXTENSION IF NOT EXISTS pg_trgm",
        "CREATE INDEX ix_bench_both ON products USING gin ((sku || ' ' || name) gin_trgm_ops)",
    ],
    "prefix only": [
        "CREATE INDEX ix_bench_name ON products (organization_id, lower(name) text_pattern_ops)",
        "CREATE INDEX ix_bench_sku ON products (organization_id, lower(sku) text_pattern_ops)",
    ],
}
ORDER = ["none", "trigram, two indexes", "trigram, one index", "prefix only", "trigram, one index", "none"]
# (family, term): "contains" looks for %term% anywhere, "prefix" for term% at the start.
CASES = [("contains", t) for t in ("black", "stapler", "000451", "zzzz")] + [("prefix", t) for t in ("premium", "sta", "zzzz")]
REQUESTS, WARMUP = 30, 5
WRITE_ROWS = 500


def escape(term: str) -> str:
    """% and _ typed by the user are letters, not wildcards."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def statement(variant: str, family: str) -> str:
    like = "LIKE" if variant == "prefix only" else "ILIKE"
    if variant == "trigram, one index":
        match = f"(sku || ' ' || name) {like} :p ESCAPE '\\'"
    elif variant == "prefix only":
        match = "(lower(name) LIKE :p ESCAPE '\\' OR lower(sku) LIKE :p ESCAPE '\\')"
    else:
        match = f"(name {like} :p ESCAPE '\\' OR sku {like} :p ESCAPE '\\')"
    return (
        "SELECT id, sku, name, price FROM products WHERE organization_id = :o AND deleted_at IS NULL"
        f" AND {match} ORDER BY id LIMIT 51"
    )


def pattern(variant: str, family: str, term: str) -> str:
    term = escape(term.lower() if variant == "prefix only" else term)
    return f"%{term}%" if family == "contains" else f"{term}%"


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
    arrays = {k: "ARRAY[" + ",".join(f"'{w}'" for w in v) + "]" for k, v in
              (("a", ADJECTIVES), ("n", NOUNS), ("c", COLOURS))}
    with engine.begin() as db:
        db.execute(text("SELECT setseed(0.42)"))
        db.execute(text("CREATE TEMP TABLE tier (org int, products int) ON COMMIT DROP"))
        for first, last, products in TIERS:
            db.execute(text("INSERT INTO tier SELECT g, :p FROM generate_series(CAST(:a AS int), CAST(:b AS int)) g"),
                       {"a": first, "b": last, "p": products})
        db.execute(text("INSERT INTO organizations (id, name) SELECT org, 'Company ' || org FROM tier"))
        db.execute(text(
            "INSERT INTO products (organization_id, sku, name, price)"
            " SELECT org, upper(left(noun, 3)) || '-' || upper(left(adj, 3)) || '-' || lpad(n::text, 6, '0'),"
            "        adj || ' ' || noun || ' ' || colour || CASE WHEN random() < 0.3 THEN ' ' || (1 + floor(random() * 40))::int || ' mm' ELSE '' END,"
            "        (1 + floor(random() * 50000)) / 100"
            " FROM (SELECT org, n,"
            f"   ({arrays['a']})[1 + floor(random() * {len(ADJECTIVES)})::int] AS adj,"
            f"   ({arrays['n']})[1 + floor(random() * {len(NOUNS)})::int] AS noun,"
            f"   ({arrays['c']})[1 + floor(random() * {len(COLOURS)})::int] AS colour"
            "   FROM tier, generate_series(1, products) n) p ORDER BY org, n"
        ))
        db.execute(text("UPDATE products SET deleted_at = now() WHERE id % 50 = 0"))  # 2 % deleted, as in life
    with engine.connect() as db:
        db.execution_options(isolation_level="AUTOCOMMIT").execute(text("VACUUM ANALYZE products"))
    engine.dispose()
    os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)


def plan_of(db, sql, params):
    plan = db.execute(text("EXPLAIN (FORMAT JSON) " + sql), params).scalar()[0]["Plan"]
    found = []

    def walk(node):
        if node["Node Type"] in ("Seq Scan", "Index Scan", "Bitmap Index Scan", "Index Only Scan"):
            found.append(f"{node['Node Type']}" + (f" ({node['Index Name']})" if "Index Name" in node else ""))
        for child in node.get("Plans", []):
            walk(child)

    walk(plan)
    return ", ".join(found)


def main():
    server = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    reads, writes, sizes, extra = [], [], {}, {}
    seed(server)
    with server.connect() as db:  # alembic leaves a connection behind, and a template must have none
        db.execute(text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :d AND pid <> pg_backend_pid()"),
                   {"d": seed_db})
    try:
        for number, variant in enumerate(ORDER, 1):
            with server.connect() as db:
                db.execute(text(f'DROP DATABASE IF EXISTS "{run_db}" WITH (FORCE)'))
                db.execute(text(f'CREATE DATABASE "{run_db}" TEMPLATE "{seed_db}"'))
            run(number, variant, reads, writes, sizes, extra)
    finally:
        with server.connect() as db:
            for database in (run_db, seed_db):
                db.execute(text(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)'))
    report(reads, writes, sizes, extra)


def run(number, variant, reads, writes, sizes, extra):
    engine = create_engine(url, isolation_level="AUTOCOMMIT")
    with engine.connect() as db:
        for sql in VARIANTS[variant]:
            db.execute(text(sql))
        sizes[variant] = float(db.scalar(text(
            "SELECT coalesce(sum(pg_relation_size(indexrelid)), 0) FROM pg_index WHERE indrelid = 'products'::regclass"
            " AND indexrelid::regclass::text LIKE 'ix_bench%'"))) / 1e6
        db.execute(text("VACUUM ANALYZE products"))
        extra["counts"] = db.execute(text(
            "SELECT organization_id, count(*) FROM products WHERE organization_id IN (1, 2, 7) GROUP BY 1 ORDER BY 1")).all()
        for company, label in ((GIANT, "giant"), (MEDIUM, "medium"), (SMALL, "small")):
            for family, term in CASES:
                sql = statement(variant, family)
                params = {"o": company, "p": pattern(variant, family, term)}
                times = []
                for i in range(WARMUP + REQUESTS):
                    started = time.perf_counter()
                    rows = db.execute(text(sql), params).all()
                    if i >= WARMUP:
                        times.append((time.perf_counter() - started) * 1000)
                reads.append((number, variant, label, family, term, len(rows),
                              statistics.median(times), percentile(times, 0.95),
                              plan_of(db, sql, params) if label == "giant" else ""))
        writes.append((number, variant, *measure_writes(db, variant)))
    engine.dispose()


def measure_writes(db, variant):
    """Bulk: 5,000 products into the giant company. Single: 500 inserts, 500 renames, one statement each."""
    started = time.perf_counter()
    db.execute(text(
        "INSERT INTO products (organization_id, sku, name, price)"
        " SELECT 1, 'NEW-' || n, 'Premium Stapler Black ' || n, 1 FROM generate_series(1, 5000) n"))
    bulk = (time.perf_counter() - started) * 1000
    started = time.perf_counter()
    for n in range(WRITE_ROWS):
        db.execute(text("INSERT INTO products (organization_id, sku, name, price) VALUES (1, :s, :n, 1)"),
                   {"s": f"ONE-{n}", "n": f"Basic Mouse Grey {n}"})
    single_insert = (time.perf_counter() - started) / WRITE_ROWS * 1e6
    started = time.perf_counter()
    for n in range(WRITE_ROWS):
        db.execute(text("UPDATE products SET name = :n WHERE organization_id = 1 AND sku = :s"),
                   {"s": f"ONE-{n}", "n": f"Classic Mouse Blue {n}"})
    rename = (time.perf_counter() - started) / WRITE_ROWS * 1e6
    return bulk, single_insert, rename


def report(reads, writes, sizes, extra):
    counts = ", ".join(f"company {o}: {n:,}" for o, n in extra["counts"])
    lines = [
        "# Searching products by name or SKU",
        "",
        f"{datetime.now():%Y-%m-%d %H:%M}. Generated by `python -m scripts.bench_search`. PostgreSQL in a container on a laptop,",
        f"so read the numbers against each other, not as absolute. Products at the start: {counts}. 2 % are deleted.",
        f"A fresh copy of the same data per run. Reads: {REQUESTS} timed executions after {WARMUP} warm-up, `LIMIT 51`.",
        "`contains` is `%term%`, `prefix` is `term%`. `zzzz` matches nothing: the worst case, every row of the company is read.",
        "In `trigram, one index` the index covers SKU and name together, so a prefix search looks at the start of the SKU:",
        "`premium` finds nothing there. That is the variant, not a fault of the index.",
        "The same configuration differs between runs by up to 2x at p95 (compare runs 1 and 6), so differences of a few ms mean nothing.",
        "",
        "## Reads, ms (p50 / p95), and rows returned",
        "",
        "| run | variant | company | search | term | rows | p50 | p95 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for number, variant, label, family, term, rows, p50, p95, _ in reads:
        lines.append(f"| {number} | {variant} | {label} | {family} | {term} | {rows} | {p50:.2f} | {p95:.2f} |")
    lines += ["", "## Plans, giant company (what the database did)", "", "| variant | search | term | plan |", "|---|---|---|---|"]
    seen = set()
    for number, variant, label, family, term, rows, p50, p95, plan in reads:
        if label == "giant" and (variant, family, term) not in seen:
            seen.add((variant, family, term))
            lines.append(f"| {variant} | {family} | {term} | {plan} |")
    lines += ["", "## Writes", "",
              "| run | variant | index size, MB | 5,000 products in one statement, ms | µs per single insert | µs per single rename |",
              "|---|---|---|---|---|---|"]
    for number, variant, bulk, single, rename in writes:
        lines.append(f"| {number} | {variant} | {sizes[variant]:.1f} | {bulk:.0f} | {single:.0f} | {rename:.0f} |")
    target = Path("docs/perf/product-search.md")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(target.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
