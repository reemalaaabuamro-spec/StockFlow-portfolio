"""Stage A: one user, one request at a time, against <name>_bench (see bench_seed.py).

    python -m scripts.bench_single --label baseline

Writes docs/perf/<label>-single.md: p50/p95 of each case (3 passes of 50 requests), the number of
queries per request, and EXPLAIN (ANALYZE, BUFFERS) of the SQL the application really sends.
"""

import argparse
import os
import socket
import statistics
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import make_url

load_dotenv()
url = make_url(os.environ["DATABASE_URL"])
if not url.database.endswith("_bench"):
    url = url.set(database=f"{url.database}_bench")
os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)  # before any app import

import httpx  # noqa: E402
import psutil  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import event, text  # noqa: E402

from app.auth.security import create_token  # noqa: E402
from app.db import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.orders.cursor import Cursor  # noqa: E402

CASES = {  # name: (company, query string)
    "small, first page": (7, ""),
    "giant, first page": (1, ""),
    "giant, after 400000 orders": (1, None),  # the cursor is taken from the data, see main()
    "giant, payment_conflict": (1, "?status=payment_conflict"),
}
PASSES, REQUESTS, WARMUP = 3, 50, 5


def headers_for(org: int) -> dict:
    with engine.connect() as db:
        user = db.execute(
            text("SELECT user_id FROM memberships WHERE organization_id = :o AND role = 'admin'"), {"o": org}
        ).scalar_one()
    return {"Authorization": f"Bearer {create_token(user, org)}"}


def cursor_after(org: int, position: int) -> str:
    """The cursor a client would hold after reading `position` orders of this company."""
    with engine.connect() as db:
        at, order_id = db.execute(
            text("SELECT created_at, id FROM orders WHERE organization_id = :o"
                 " ORDER BY created_at DESC, id DESC LIMIT 1 OFFSET :skip"),
            {"o": org, "skip": position - 1},
        ).one()
    return Cursor(at=at, id=order_id, status=None).encode()


def statements_of(path: str, headers: dict) -> list[tuple[str, object]]:
    """The SQL one request sends, taken from the application itself."""
    seen = []

    def record(conn, cursor, statement, parameters, context, executemany):
        seen.append((statement, parameters))

    with TestClient(app) as client:
        event.listen(engine, "before_cursor_execute", record)
        try:
            assert client.get(path, headers=headers).status_code == 200
        finally:
            event.remove(engine, "before_cursor_execute", record)
    return seen


def explain(statement: str, parameters) -> str:
    with engine.connect() as db:
        rows = db.exec_driver_sql("EXPLAIN (ANALYZE, BUFFERS) " + statement, parameters)
        return "\n".join(row[0] for row in rows)


def percentile(values: list[float], p: int) -> float:
    return statistics.quantiles(values, n=100, method="inclusive")[p - 1]


def measure(base: str, path: str, headers: dict) -> list[float]:
    times = []
    with httpx.Client(base_url=base, headers=headers, timeout=60, trust_env=False) as client:
        for i in range(WARMUP + REQUESTS):
            start = time.perf_counter()
            response = client.get(path)
            elapsed = (time.perf_counter() - start) * 1000
            response.raise_for_status()
            if i >= WARMUP:
                times.append(elapsed)
    return times


def main(label: str):
    CASES["giant, after 400000 orders"] = (1, f"?cursor={cursor_after(1, 400_000)}")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning",
         "--no-access-log"],
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(200):
            try:
                httpx.get(f"{base}/docs", trust_env=False)
                break
            except httpx.HTTPError:
                time.sleep(0.1)
        headers = {name: headers_for(org) for name, (org, _) in CASES.items()}
        busy, free = psutil.cpu_percent(interval=2), psutil.virtual_memory().available / 1e9
        results = {name: [] for name in CASES}
        for number in range(1, PASSES + 1):
            for name, (_, query) in CASES.items():
                times = measure(base, f"/orders{query}", headers[name])
                results[name].append((percentile(times, 50), percentile(times, 95)))
                print(f"pass {number}  {name:26} p50 {results[name][-1][0]:7.1f}  p95 {results[name][-1][1]:7.1f} ms",
                      flush=True)
    finally:
        server.kill()
        server.wait()

    lines = [
        f"# {label}: one user",
        "",
        f"{datetime.now():%Y-%m-%d %H:%M}. Before the run: CPU {busy:.0f} % busy, {free:.1f} GB RAM free.",
        f"{PASSES} passes of {REQUESTS} requests per case after {WARMUP} warm-up requests (warm cache).",
        "One uvicorn process; API and PostgreSQL on the same 2-core laptop. Times in ms: p50 / p95.",
        "",
        "| Case | " + " | ".join(f"pass {n}" for n in range(1, PASSES + 1)) + " | queries |",
        "|---|" + "---|" * (PASSES + 1),
    ]
    plans = []
    for name, (_, query) in CASES.items():
        statements = statements_of(f"/orders{query}", headers[name])
        cells = " | ".join(f"{p50:.0f} / {p95:.0f}" for p50, p95 in results[name])
        lines.append(f"| {name} | {cells} | {len(statements)} |")
        statement, parameters = statements[-1]
        explain(statement, parameters)  # warm up
        plans += [f"## {name}", "", "```sql", statement, "```", "", "```", explain(statement, parameters), "```", ""]
    target = Path("docs/perf")
    target.mkdir(parents=True, exist_ok=True)
    (target / f"{label}-single.md").write_text("\n".join(lines + [""] + plans), encoding="utf-8")
    print("\n".join(lines[-len(CASES) - 2:]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True)
    main(parser.parse_args().label)
