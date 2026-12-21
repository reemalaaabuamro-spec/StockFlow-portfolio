"""Synthetic data for performance work. RECREATES the database <name>_bench.

    python -m scripts.bench_seed --scale 0.01     # 1 % of the full size

Full size: 100 companies, 1,003,800 orders over two years. Company 1 has 500,000, companies 2-6 have
50,000 each, the other 94 have 2,700 each. The same scale always produces the same data.
Only what the measured screens read is filled: no payment attempts, shipments or stock movements,
so never run the workers against this database.

Login: admin@org<N>.example.com / bench-pass-123
"""

import argparse
import os
import sys
import time

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

load_dotenv()
url = make_url(os.environ["DATABASE_URL"])
if not url.database.endswith("_bench"):
    url = url.set(database=f"{url.database}_bench")
os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)  # before any app import

STATUSES = [  # cumulative share of each company's orders
    ("shipped", 0.90), ("paid", 0.95), ("payment_failed", 0.98), ("shipping_pending", 0.995),
    ("payment_pending", 0.998), ("shipping_review", 0.999), ("payment_review", 0.9997), ("payment_conflict", 1.0),
]
TIERS = [  # first org, last org, orders each, products each, users each
    (1, 1, 500_000, 20_000, 50),
    (2, 6, 50_000, 5_000, 20),
    (7, 100, 2_700, 500, 3),
]


def recreate_database():
    assert url.database.endswith("_bench")
    server = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with server.connect() as db:
        db.execute(text(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)'))
        db.execute(text(f'CREATE DATABASE "{url.database}"'))
    server.dispose()


def seed(scale: float):
    from alembic import command
    from alembic.config import Config

    from app.auth.security import hash_password
    from app.db import engine

    command.upgrade(Config("alembic.ini"), "head")
    started = last = time.perf_counter()

    def done(what: str):
        nonlocal last
        print(f"  {what:12} {time.perf_counter() - last:7.1f} s", flush=True)
        last = time.perf_counter()

    with engine.begin() as db:
        run = lambda sql, **values: db.execute(text(sql), values)  # noqa: E731
        run("SELECT setseed(0.42)")
        run("CREATE TEMP TABLE tier (org int, orders int, products int, users int) ON COMMIT DROP")
        for first, last_org, orders, products, users in TIERS:
            run(
                "INSERT INTO tier SELECT g, :o, :p, :u FROM generate_series(CAST(:a AS int), CAST(:b AS int)) g",
                a=first, b=last_org, u=users,
                o=max(round(orders * scale), 1), p=max(round(products * scale), 5),
            )
        run("INSERT INTO organizations (id, name) SELECT org, 'Company ' || org FROM tier ORDER BY org")
        run("INSERT INTO warehouses (id, organization_id, name) SELECT org, org, 'Main' FROM tier ORDER BY org")
        run(
            "INSERT INTO users (email, name, password_hash, confirmed_at) SELECT"
            " CASE WHEN n = 1 THEN 'admin' ELSE 'user' || n END || '@org' || org || '.example.com', 'User ' || n, :hash, now()"
            " FROM tier, generate_series(1, users) n ORDER BY org, n",
            hash=hash_password("bench-pass-123"),
        )
        run(
            "INSERT INTO memberships (organization_id, user_id, role)"
            " SELECT split_part(split_part(email, '@org', 2), '.', 1)::int, id,"
            " CASE WHEN email LIKE 'admin@%' THEN 'admin' ELSE 'employee' END FROM users"
        )
        run(
            "INSERT INTO products (organization_id, sku, name, price)"
            " SELECT org, 'SKU-' || n, 'Product ' || n, (1 + floor(random() * 50000)) / 100"
            " FROM tier, generate_series(1, products) n ORDER BY org, n"
        )
        done("companies")

        # Orders of all companies are mixed in time, as they would arrive in real life.
        # r is drawn AFTER the shuffle. In one SELECT, ORDER BY random() is the same value as
        # random() AS r, which would sort the orders, and so their statuses, by time.
        run(
            "CREATE TEMP TABLE plan ON COMMIT DROP AS"
            " SELECT row_number() OVER ()::int AS id, org, random() AS r FROM"
            " (SELECT org FROM tier, generate_series(1, orders) ORDER BY random() OFFSET 0) AS mixed"
        )
        run(
            "CREATE TEMP TABLE first_product ON COMMIT DROP AS"
            " SELECT organization_id AS org, min(id) AS id, count(*)::int AS n FROM products GROUP BY 1"
        )
        run(
            "CREATE TEMP TABLE item ON COMMIT DROP AS"
            " SELECT plan.id AS order_id, plan.org, p.id AS product_id, 1 + (plan.id + k) % 5 AS quantity,"
            "        p.price, p.sku, p.name"
            " FROM plan JOIN first_product f USING (org)"
            " CROSS JOIN LATERAL generate_series(0, plan.id % 4) k"  # 1 to 4 lines
            " JOIN products p ON p.id = f.id + (plan.id::bigint * 7 + k) % f.n"
        )
        done("plan")

        cases = " ".join(f"WHEN r < {share} THEN '{status}'" for status, share in STATUSES)
        total = db.execute(text("SELECT count(*) FROM plan")).scalar()
        run(
            "INSERT INTO orders (id, organization_id, warehouse_id, status, created_by, created_at,"
            "                    total_amount, item_count)"
            f" SELECT plan.id, plan.org, plan.org, CASE {cases} END,"
            "  members.ids[1 + plan.id % array_length(members.ids, 1)],"
            "  timestamp '2024-12-01' + (plan.id::float / :total) * interval '730 days',"
            "  t.total, t.pieces"
            " FROM plan"
            " JOIN (SELECT order_id, sum(price * quantity) AS total, sum(quantity) AS pieces"
            "       FROM item GROUP BY order_id) t ON t.order_id = plan.id"
            " JOIN (SELECT organization_id AS org, array_agg(user_id) AS ids FROM memberships GROUP BY 1) members"
            "   USING (org)"
            " ORDER BY plan.id",
            total=total,
        )
        done("orders")
        # Every status must be spread over the whole period: the newest tenth looks like all of it.
        newest_shipped = db.execute(text(
            "SELECT avg((status = 'shipped')::int) FROM orders WHERE id > :total * 9 / 10"), {"total": total}
        ).scalar()
        assert abs(float(newest_shipped) - STATUSES[0][1]) < 0.05, f"statuses follow time: {newest_shipped}"
        run(
            "INSERT INTO order_items (order_id, product_id, organization_id, quantity, unit_price,"
            " product_sku, product_name)"
            " SELECT order_id, product_id, org, quantity, price, sku, name FROM item ORDER BY order_id"
        )
        done("order items")
        for table in ("organizations", "warehouses", "orders"):
            run(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), (SELECT max(id) FROM {table}))")

    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        db.execute(text("VACUUM ANALYZE"))
        done("vacuum")
        print(f"  total        {time.perf_counter() - started:7.1f} s")
        for table in ("products", "orders", "order_items"):
            rows = db.execute(text(f"SELECT count(*) FROM {table}")).scalar()
            size = db.execute(text(f"SELECT pg_total_relation_size('{table}')")).scalar()
            print(f"  {table:12} {rows:>10,} rows  {size / 1e6:8.1f} MB (with indexes)")
        size = db.execute(text("SELECT pg_database_size(current_database())")).scalar()
        print(f"  database     {size / 1e6:8.1f} MB")
        for org in (1, 2, 7):
            row = db.execute(
                text("SELECT count(*), count(*) FILTER (WHERE status = 'payment_conflict') FROM orders"
                     " WHERE organization_id = :org"), {"org": org},
            ).one()
            print(f"  company {org}: {row[0]:,} orders, {row[1]} payment_conflict")
    engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scale", type=float, required=True)
    scale = parser.parse_args().scale
    if not 0 < scale <= 1:
        sys.exit("scale must be above 0 and at most 1")
    print(f"database {url.database}, scale {scale}")
    recreate_database()
    seed(scale)
