"""Does turning off prepared statements (prepare_threshold=None) cost the API anything? Measured for ADR 0017; the answer was yes, so it was not kept.

    python -m scripts.bench_prepare run --label off --out result-off.json     # the code as it is
    python -m scripts.bench_prepare run --label on  --out result-on.json      # with the default
    python -m scripts.bench_prepare report result-off.json result-on.json ...

`run` works on a throwaway copy of <name>_bench (see bench_seed.py), starts the API in a subprocess and measures
through HTTP: GET /orders, first page, giant and small company; POST /orders, giant company. Which setting is
measured is decided by the app/db.py that the API imports; the caller chooses it (the benchmark does not
change the application's code). `report` writes docs/perf/prepared-statements.md from the result files.
"""

import argparse
import json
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
name = base_url.database.removesuffix("_bench").removesuffix("_test")
source, copy = f"{name}_bench", f"{name}_prep_bench"
os.environ["DATABASE_URL"] = base_url.set(database=copy).render_as_string(hide_password=False)  # before any app import

import httpx  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from app.auth.security import create_token  # noqa: E402

PASSES, REQUESTS, WARMUP = 3, 100, 10
POSTS, POST_WARMUP = 300, 30


def percentile(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, round(q / 100 * (len(values) - 1)))]


def run(label: str, out: str):
    admin = create_engine(base_url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as db:
        db.execute(text(f'DROP DATABASE IF EXISTS "{copy}" WITH (FORCE)'))
        db.execute(text(f'CREATE DATABASE "{copy}" TEMPLATE "{source}"'))
    engine = create_engine(base_url.set(database=copy))
    try:
        result = measure(label, engine)
    finally:
        engine.dispose()
        with admin.connect() as db:
            db.execute(text(f'DROP DATABASE IF EXISTS "{copy}" WITH (FORCE)'))
    Path(out).write_text(json.dumps(result), encoding="utf-8")
    print(json.dumps(result))


def measure(label, engine):
    with engine.begin() as db:
        user = db.scalar(text("SELECT user_id FROM memberships WHERE organization_id = 1 AND role = 'admin'"))
        small = db.scalar(text("SELECT user_id FROM memberships WHERE organization_id = 7 AND role = 'admin'"))
        product = db.scalar(text("SELECT min(id) FROM products WHERE organization_id = 1"))
        db.execute(text("INSERT INTO stock (organization_id, warehouse_id, product_id, quantity)"
                        " SELECT 1, 1, id, 1000000 FROM products WHERE organization_id = 1 AND id < :p + 20"), {"p": product})
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        db.execute(text("VACUUM ANALYZE"))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port),
                               "--log-level", "warning", "--no-access-log"])
    cases = {"GET /orders, giant, first page": [], "GET /orders, small, first page": [], "POST /orders, giant": []}
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(200):
            try:
                httpx.get(f"{base}/docs", trust_env=False)
                break
            except httpx.HTTPError:
                time.sleep(0.1)
        busy = os.getloadavg()[0]  # 1-minute load average before the run (the container has no psutil)
        for case, token in (("GET /orders, giant, first page", create_token(user, 1)), ("GET /orders, small, first page", create_token(small, 7))):
            with httpx.Client(base_url=base, timeout=60, trust_env=False, headers={"Authorization": f"Bearer {token}"}) as client:
                for _ in range(PASSES):
                    times = []
                    for i in range(WARMUP + REQUESTS):
                        start = time.perf_counter()
                        response = client.get("/orders?limit=50")
                        assert response.status_code == 200, response.text[:500]
                        if i >= WARMUP:
                            times.append((time.perf_counter() - start) * 1000)
                    cases[case].append((percentile(times, 50), percentile(times, 95)))
        with httpx.Client(base_url=base, timeout=60, trust_env=False,
                          headers={"Authorization": f"Bearer {create_token(user, 1)}"}) as client:
            for _ in range(PASSES):
                times = []
                for i in range(POST_WARMUP + POSTS):
                    body = {"warehouse_id": 1, "payment_token": "tok_ok",
                            "items": [{"product_id": product + i % 20, "quantity": 1}]}
                    start = time.perf_counter()
                    response = client.post("/orders", json=body, headers={"Idempotency-Key": uuid.uuid4().hex})
                    assert response.status_code == 201, response.text
                    if i >= POST_WARMUP:
                        times.append((time.perf_counter() - start) * 1000)
                cases["POST /orders, giant"].append((percentile(times, 50), percentile(times, 95)))
    finally:
        server.kill()
        server.wait()
    return {"label": label, "load": busy, "cases": cases}


def report(files):
    results = [json.loads(Path(f).read_text(encoding="utf-8")) for f in files]
    lines = [
        "# Prepared statements off or on: what the API pays",
        "",
        f"{datetime.now():%Y-%m-%d %H:%M}. Generated by `python -m scripts.bench_prepare`. Copy of the benchmark database"
        " (about 1 million orders), one uvicorn process, API and PostgreSQL on the same laptop, so read the numbers against each other.",
        f"`on` = psycopg's default (a statement is prepared after 5 runs), `off` = `prepare_threshold=None`, tried for ADR 0017 and not kept.",
        f"GET: {PASSES} passes of {REQUESTS} requests after {WARMUP} warm-up. POST: {PASSES} passes of {POSTS} after {POST_WARMUP}, one user.",
        "Each cell is p50 / p95 in ms of one pass. Runs alternate; each is a fresh copy.",
        "",
        "| run | setting | case | pass 1 | pass 2 | pass 3 |",
        "|---|---|---|---|---|---|",
    ]
    for number, result in enumerate(results, 1):
        for case, passes in result["cases"].items():
            lines.append(f"| {number} | {result['label']} | {case} | " + " | ".join(f"{a:.1f} / {b:.1f}" for a, b in passes) + " |")
    Path("docs/perf/prepared-statements.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    runner = sub.add_parser("run")
    runner.add_argument("--label", required=True)
    runner.add_argument("--out", required=True)
    rep = sub.add_parser("report")
    rep.add_argument("files", nargs="+")
    args = parser.parse_args()
    run(args.label, args.out) if args.command == "run" else report(args.files)
