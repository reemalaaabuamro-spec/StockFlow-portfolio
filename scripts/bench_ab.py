"""Before against after under load, alternating in one session.

    python -m scripts.bench_ab            # 10 users with think time, 3 runs each
    python -m scripts.bench_ab --stress   # no think time, rising users, 2 runs each

before = an older commit (offset pages) with the database at its schema (no list indexes);
after = this code with all migrations. Each run is scripts.bench_load, which warms up first.
Changes the schema of <name>_bench back and forth and leaves it at head.
Writes docs/perf/ten-users-before-after.md (or stress-before-after.md).
"""

import os
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import make_url

OLD, OLD_SCHEMA = "c0b26a7", "0010"
ORDER = ["before", "after", "after", "before", "before", "after"]
STRESS = "--stress" in sys.argv[1:]
if STRESS:
    ORDER = ["before", "after", "after", "before"]
USERS, SECONDS = ([2, 5, 10], 30) if STRESS else ([10], 120)


def main():
    load_dotenv()
    url = make_url(os.environ["DATABASE_URL"])
    bench = url.set(database=url.database.removesuffix("_bench") + "_bench").render_as_string(hide_password=False)
    env = {**os.environ, "DATABASE_URL": bench}

    def schema(*command):
        subprocess.run([sys.executable, "-m", "alembic", *command], env=env, check=True)

    system, cases, errors = [], [], []
    started = datetime.now()
    with tempfile.TemporaryDirectory() as folder:
        old = str(Path(folder) / "old")
        subprocess.run(["git", "worktree", "add", "--quiet", "--detach", old, OLD], check=True)
        try:
            for number, side in enumerate(ORDER, 1):
                schema(*(["downgrade", OLD_SCHEMA] if side == "before" else ["upgrade", "head"]))
                app_dir, label = old if side == "before" else ".", f"ab-{number}-{side}"
                print(f"=== run {number} {side}", flush=True)
                subprocess.run(
                    [sys.executable, "-m", "scripts.bench_load", "--label", label, "--users", *map(str, USERS),
                     "--runs", "1", "--seconds", str(SECONDS), "--app-dir", app_dir,
                     *(["--stress"] if STRESS else [])],
                    env=env, check=True,
                )
                part = Path("docs/perf") / f"{label}-{'stress' if STRESS else 'load'}.md"
                for line in part.read_text(encoding="utf-8").splitlines():
                    cells = [c.strip() for c in line.split("|")[1:-1]]
                    if len(cells) == 8 and cells[0] == "1":
                        system.append([str(number), side, *cells[1:]])
                    elif len(cells) == 6 and cells[0] == "1":
                        cases.append([str(number), side, *cells[1:]])
                body = part.read_text(encoding="utf-8")
                if "## Errors" in body:
                    errors += [f"### run {number} {side}", "", body[body.index("## Errors") + 9:]]
                part.unlink()
        finally:
            schema("upgrade", "head")
            subprocess.run(["git", "worktree", "remove", "--force", old], check=True)

    table = lambda rows: ["| " + " | ".join(row) + " |" for row in rows]
    lines = [
        f"# {'Stress (no think time)' if STRESS else '10 users'}, before and after",
        "",
        f"{started:%Y-%m-%d %H:%M}. before = commit {OLD}, schema {OLD_SCHEMA}; after = head. {SECONDS} s per step",
        "after a warm-up, one uvicorn process, the load generator and database on the same 2-core laptop. Ms.",
        "",
        "## System",
        "",
        "| run | side | users | req/s | errors | CPU mean | time at 100 % | min free RAM GB | pool mean / max |",
        "|---|---|---|---|---|---|---|---|---|",
        *table(system),
        "",
        "## Cases",
        "",
        "| run | side | users | case | p50 | p95 | requests |",
        "|---|---|---|---|---|---|---|",
        *table(sorted(cases, key=lambda r: (r[3], int(r[2]), r[1], r[0]))),
        "",
        *(["## Errors", "", *errors] if errors else []),
    ]
    (Path("docs/perf") / (("stress" if STRESS else "ten-users") + "-before-after.md")).write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
