"""10 users, before against after, alternating in one session.

    python -m scripts.bench_ab

before = an older commit (offset pages) with the database at its schema (no list indexes);
after = this code with all migrations. Each run is scripts.bench_load, which warms up first.
Changes the schema of <name>_bench back and forth and leaves it at head.
Writes docs/perf/ten-users-before-after.md.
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
USERS, SECONDS = 10, 120


def main():
    load_dotenv()
    url = make_url(os.environ["DATABASE_URL"])
    bench = url.set(database=url.database.removesuffix("_bench") + "_bench").render_as_string(hide_password=False)
    env = {**os.environ, "DATABASE_URL": bench}

    def schema(*command):
        subprocess.run([sys.executable, "-m", "alembic", *command], env=env, check=True)

    system, cases = [], []
    started = datetime.now()
    with tempfile.TemporaryDirectory() as folder:
        old = str(Path(folder) / "old")
        subprocess.run(["git", "worktree", "add", "--quiet", "--detach", old, OLD], check=True)
        try:
            for number, side in enumerate(ORDER, 1):
                schema(*(["downgrade", OLD_SCHEMA] if side == "before" else ["upgrade", "head"]))
                where, label = old if side == "before" else ".", f"ab-{number}-{side}"
                print(f"=== run {number} {side}", flush=True)
                subprocess.run(
                    [sys.executable, "-m", "scripts.bench_load", "--label", label, "--users", str(USERS),
                     "--runs", "1", "--seconds", str(SECONDS)],
                    cwd=where, env=env, check=True,
                )
                part = Path(where) / "docs/perf" / f"{label}-load.md"
                for line in part.read_text(encoding="utf-8").splitlines():
                    cells = [c.strip() for c in line.split("|")[1:-1]]
                    if len(cells) == 8 and cells[0] == "1":
                        system.append([str(number), side, *cells[2:]])
                    elif len(cells) == 6 and cells[0] == "1":
                        cases.append([str(number), side, *cells[2:]])
                part.unlink()
        finally:
            schema("upgrade", "head")
            subprocess.run(["git", "worktree", "remove", "--force", old], check=True)

    table = lambda rows: ["| " + " | ".join(row) + " |" for row in rows]
    lines = [
        f"# {USERS} users, before and after",
        "",
        f"{started:%Y-%m-%d %H:%M}. before = commit {OLD}, schema {OLD_SCHEMA}; after = head. {SECONDS} s per run",
        "after a warm-up, think time 1-5 s, one uvicorn process, everything on one 2-core laptop. Ms.",
        "",
        "## System",
        "",
        "| run | side | req/s | errors | CPU mean | time at 100 % | min free RAM GB | pool mean / max |",
        "|---|---|---|---|---|---|---|---|",
        *table(system),
        "",
        "## Cases",
        "",
        "| run | side | case | p50 | p95 | requests |",
        "|---|---|---|---|---|---|",
        *table(sorted(cases, key=lambda r: (r[2], r[1], r[0]))),
        "",
    ]
    Path("docs/perf/ten-users-before-after.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
