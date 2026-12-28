"""Offset pages (an older commit) against cursor pages (this code), one user, in one session.

    python -m scripts.bench_cursor

Starts both versions of the application on <name>_bench and alternates between them, and checks
that they return the same orders. Writes docs/perf/cursor-vs-offset.md.
"""

import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import httpx
import psutil

from scripts.bench_single import (  # also points DATABASE_URL at the bench database
    cursor_after,
    explain,
    headers_for,
    percentile,
    statements_of,
)

OLD = "1c2c205"  # the last commit with offset pagination
ORDER = ["offset", "cursor", "cursor", "offset", "offset", "cursor"]
REQUESTS, WARMUP = 50, 5


def serve(folder: str):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning",
         "--no-access-log"],
        cwd=folder,
    )
    client = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=60, trust_env=False)
    for _ in range(200):
        try:
            client.get("/docs")
            break
        except httpx.HTTPError:
            time.sleep(0.1)
    return process, client


def main():
    far = cursor_after(1, 400_000)
    cases = {  # name: (company, old query, new query)
        "small, first page": (7, "", ""),
        "giant, first page": (1, "", ""),
        "giant, after 400000 orders": (1, "?offset=400000", f"?cursor={far}"),
        "giant, payment_conflict": (1, "?status=payment_conflict", "?status=payment_conflict"),
    }
    headers = {name: headers_for(org) for name, (org, _, _) in cases.items()}
    with tempfile.TemporaryDirectory() as folder:
        old = str(Path(folder) / "old")
        subprocess.run(["git", "worktree", "add", "--quiet", "--detach", old, OLD], check=True)
        servers = {}
        try:
            servers["offset"], servers["cursor"] = serve(old), serve(".")
            conditions = (f"CPU {psutil.cpu_percent(interval=2):.0f} % busy, "
                          f"{psutil.virtual_memory().available / 1e9:.1f} GB RAM free")
            results = []
            for number, side in enumerate(ORDER, 1):
                client = servers[side][1]
                for name, (_, old_query, new_query) in cases.items():
                    path = "/orders" + (old_query if side == "offset" else new_query)
                    times = []
                    for i in range(WARMUP + REQUESTS):
                        start = time.perf_counter()
                        response = client.get(path, headers=headers[name])
                        elapsed = (time.perf_counter() - start) * 1000
                        response.raise_for_status()
                        if i >= WARMUP:
                            times.append(elapsed)
                    results.append((number, side, name, percentile(times, 50), percentile(times, 95)))
                    print("run %d %-6s %-28s p50 %6.1f  p95 %6.1f ms" % results[-1], flush=True)
            for name, (_, old_query, new_query) in cases.items():
                before = servers["offset"][1].get("/orders" + old_query, headers=headers[name]).json()
                after = servers["cursor"][1].get("/orders" + new_query, headers=headers[name]).json()
                assert before == after["items"] and before, f"{name}: the two versions disagree"
        finally:
            for process, client in servers.values():
                client.close()
                process.kill()
                process.wait()
            subprocess.run(["git", "worktree", "remove", "--force", old], check=True)

    statement, parameters = statements_of(f"/orders?cursor={far}", headers["giant, after 400000 orders"])[-1]
    lines = [
        "# Offset pages against cursor pages, one user",
        "",
        f"{datetime.now():%Y-%m-%d %H:%M}. Before the run: {conditions}. Same database, same index.",
        f"offset = commit {OLD}. Runs in the order shown, {REQUESTS} requests per case after {WARMUP} warm-up.",
        "Both versions returned the same orders for every case. Times in ms.",
        "",
        "| run | version | case | p50 | p95 |",
        "|---|---|---|---|---|",
        *[f"| {n} | {side} | {name} | {p50:.1f} | {p95:.1f} |" for n, side, name, p50, p95 in results],
        "",
        "## Plan of the far page with a cursor",
        "",
        "```",
        explain(statement, parameters),
        "```",
        "",
    ]
    Path("docs/perf/cursor-vs-offset.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines[-len(cases) * 3:]))


if __name__ == "__main__":
    main()
