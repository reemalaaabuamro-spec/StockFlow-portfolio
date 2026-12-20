"""Stage B: load on the order list of <name>_bench.

    python -m scripts.bench_load --label baseline            # 1, 5, 10, 20 users, 2 min each, 3 times
    python -m scripts.bench_load --label baseline --stress   # no think time, short, once

Stops raising the load after errors or a full CPU, but always reaches 10 users unless there are errors.
Writes docs/perf/<label>-load.md (or -stress.md) after every step.
"""

import argparse
import csv
import json
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from scripts.bench_single import cursor_after, headers_for  # also points DATABASE_URL at the bench database

import httpx
import psutil

FULL_CPU = 95  # mean % over a step


def run_step(base: str, users: int, seconds: int, env: dict, folder: Path, app_dir: str = ".") -> dict:
    prefix = folder / f"u{users}_{time.time_ns()}"
    locust = subprocess.Popen(
        [sys.executable, "-m", "locust", "-f", str(Path(app_dir) / "scripts/locustfile.py"), "--headless", "--host", base,
         "-u", str(users), "-r", str(users), "--reset-stats", "-t", f"{seconds}s", "--csv", str(prefix),
         "--only-summary", "--loglevel", "WARNING"],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    cpu, ram, pool, unanswered = [], [], [], 0
    psutil.cpu_percent()
    with httpx.Client(base_url=base, trust_env=False, timeout=2) as client:
        while locust.poll() is None:
            time.sleep(1)
            cpu.append(psutil.cpu_percent())
            ram.append(psutil.virtual_memory().available / 1e9)
            try:
                pool.append(client.get("/_pool").json()["in_use"])
            except httpx.HTTPError:
                unanswered += 1
    with open(f"{prefix}_stats.csv", newline="") as file:
        rows = {r["Name"]: r for r in csv.DictReader(file)}
    total = rows.pop("Aggregated")
    with open(f"{prefix}_failures.csv", newline="") as file:
        failures = [(r["Name"], r["Error"], int(r["Occurrences"])) for r in csv.DictReader(file)]
    return {
        "users": users,
        "cases": {n: (int(r["Request Count"]), int(r["50%"]), int(r["95%"])) for n, r in rows.items()},
        "rps": float(total["Requests/s"]),
        "errors": int(total["Failure Count"]),
        "failures": failures,
        "cpu": statistics.mean(cpu),
        "cpu_full_share": sum(c >= 99 for c in cpu) / len(cpu),
        "ram": min(ram),
        "pool_mean": statistics.mean(pool) if pool else 0,
        "pool_max": max(pool, default=0),
        "unanswered": unanswered,
    }


def report(label: str, stress: bool, seconds: int, results: list[tuple[int, dict]]) -> str:
    kind = "STRESS TEST, no think time" if stress else "load, think time 1-5 s"
    lines = [
        f"# {label}: {kind}",
        "",
        f"{datetime.now():%Y-%m-%d %H:%M}. {seconds} s per step, warm cache, one uvicorn process (pool 5 + 10).",
        "Locust, the API and PostgreSQL share one 2-core laptop. Times in ms (Locust rounds them).",
        "Pool and CPU are sampled once a second.",
        "",
        "## System",
        "",
        "| run | users | req/s | errors | CPU mean | time at 100 % | min free RAM GB | pool mean / max |",
        "|---|---|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {run} | {r['users']} | {r['rps']:.1f} | {r['errors']} | {r['cpu']:.0f} % | "
        f"{r['cpu_full_share']:.0%} | {r['ram']:.1f} | {r['pool_mean']:.1f} / {r['pool_max']} |"
        for run, r in results
    ]
    lines += ["", "## Cases: p50 / p95 ms (requests)", "", "| run | users | case | p50 | p95 | requests |",
              "|---|---|---|---|---|---|"]
    lines += [
        f"| {run} | {r['users']} | {name} | {p50} | {p95} | {count} |"
        for run, r in results
        for name, (count, p50, p95) in sorted(r["cases"].items())
    ]
    failed = [f"| {run} | {r['users']} | {name} | {' '.join(error.split()).replace('|', '/')} | {count} |"
              for run, r in results for name, error, count in r["failures"]]
    if failed:
        lines += ["", "## Errors", "", "| run | users | case | error | times |", "|---|---|---|---|---|", *failed]
    return "\n".join(lines) + "\n"


def main(label: str, stress: bool, seconds: int, runs: int, steps: list[int], app_dir: str):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    env = {**os.environ, "BENCH_TOKENS": json.dumps(
        {org: headers_for(org)["Authorization"].split()[1] for org in range(1, 101)})}
    env["BENCH_FAR_CURSOR"] = cursor_after(1, 400_000)
    if stress:
        env["BENCH_NO_WAIT"] = "1"
    log = tempfile.TemporaryFile("w+", errors="replace")  # the server's side of any error
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "scripts.bench_app:app", "--port", str(port),
         "--log-level", "warning", "--no-access-log"], stdout=log, stderr=log, cwd=app_dir,
    )
    target = Path("docs/perf") / f"{label}-{'stress' if stress else 'load'}.md"
    results: list[tuple[int, dict]] = []
    try:
        for _ in range(200):
            try:
                httpx.get(f"{base}/_pool", trust_env=False)
                break
            except httpx.HTTPError:
                time.sleep(0.1)
        with tempfile.TemporaryDirectory() as folder:
            run_step(base, 3, 20, env, Path(folder), app_dir)  # warm-up, not reported
            for run in range(1, runs + 1):
                for users in steps:
                    result = run_step(base, users, seconds, env, Path(folder), app_dir)
                    results.append((run, result))
                    target.write_text(report(label, stress, seconds, results), encoding="utf-8")
                    worst = max((p95 for _, _, p95 in result["cases"].values()), default=0)
                    print(f"run {run} users {users:2} rps {result['rps']:5.1f} errors {result['errors']} "
                          f"cpu {result['cpu']:3.0f}% worst p95 {worst} ms", flush=True)
                    if result["errors"] or (result["cpu"] >= FULL_CPU and users >= 10):
                        break
    finally:
        server.kill()
        server.wait()
    if any(r["errors"] for _, r in results):
        log.seek(0)
        with target.open("a", encoding="utf-8") as file:
            file.write("\n## Server output (last 40 lines)\n\n```\n" + "".join(log.readlines()[-40:]) + "```\n")
    print(f"written: {target}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True)
    parser.add_argument("--stress", action="store_true")
    parser.add_argument("--seconds", type=int)
    parser.add_argument("--runs", type=int)
    parser.add_argument("--users", type=int, nargs="+", default=[1, 5, 10, 20])
    parser.add_argument("--app-dir", default=".", help="another checkout: its application and locustfile")
    args = parser.parse_args()
    main(args.label, args.stress, args.seconds or (45 if args.stress else 120),
         args.runs or (1 if args.stress else 3), args.users, args.app_dir)
