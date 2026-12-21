"""Measure the CSV import on synthetic data. ERASES the test database (TEST_DATABASE_URL).

    python -m scripts.bench_import --rows 100000

Run once per size, each in its own process, so peak memory numbers do not mix.
"""

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import make_url

load_dotenv()
test_url = os.environ["TEST_DATABASE_URL"]
if not make_url(test_url).database.endswith("_test"):
    sys.exit("Refusing to run: the database name must end with _test")
os.environ["DATABASE_URL"] = test_url

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.auth.models import Membership, Organization, User  # noqa: E402
from app.catalog.models import Product  # noqa: E402
from app.db import engine  # noqa: E402
from app.imports import service  # noqa: E402
from app.imports.models import ImportJob  # noqa: E402


def peak_memory_mb() -> float:
    """Peak resident memory of this process, in MB."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

        kernel32, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            raise OSError("GetProcessMemoryInfo failed")
        return counters.PeakWorkingSetSize / 1024 / 1024
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss  # KB on Linux, bytes on macOS
    return peak / 1024 / (1024 if sys.platform == "darwin" else 1)


def make_file(path: Path, rows: int):
    """1 in 100 rows has a bad price, 1 in 250 repeats an earlier SKU."""
    with open(path, "w", newline="") as out:
        out.write("sku,name,price\n")
        for i in range(rows):
            if i % 100 == 99:
                out.write(f"SKU-{i},Bad {i},-1\n")
            elif i % 250 == 249:
                out.write(f"SKU-{i - 200},Repeat {i},5\n")
            else:
                out.write(f"SKU-{i},Product number {i},{(i % 997) + 0.5:.2f}\n")


def run_import(path: Path, org_id: int, user_id: int) -> dict:
    with open(path, "rb") as source, Session(engine) as db:
        job = service.save_upload(db, org_id, user_id, path.name, source, 200 * 1024 * 1024)
        job_id = job.id
    started = last = time.perf_counter()
    batch_times = []

    def record(_batch_number):
        nonlocal last
        now = time.perf_counter()
        batch_times.append(now - last)
        last = now

    service.run_pending(after_batch=record)
    seconds = time.perf_counter() - started
    with Session(engine) as db:
        job = db.get(ImportJob, job_id)
        return {
            "status": job.status, "seconds": round(seconds, 2), "longest_batch_ms": round(1000 * max(batch_times)),
            "created": job.created_count,
            "updated": job.updated_count, "unchanged": job.unchanged_count, "rejected": job.rejected_count,
        }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, required=True)
    parser.add_argument("--batch-size", type=int, help="overrides IMPORT_BATCH_SIZE")
    args = parser.parse_args()
    rows = args.rows
    if args.batch_size:
        os.environ["IMPORT_BATCH_SIZE"] = str(args.batch_size)

    config = Config("alembic.ini")
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    workdir = Path(tempfile.mkdtemp(prefix="bench-import-"))
    os.environ["IMPORT_DIR"] = str(workdir / "imports")
    with Session(engine) as db:
        org, user = Organization(name="Bench"), User(email="bench@example.com", name="Bench", password_hash="x")
        db.add_all([org, user])
        db.flush()
        db.add(Membership(organization_id=org.id, user_id=user.id, role="admin"))
        db.commit()
        org_id, user_id = org.id, user.id

    path = workdir / "products.csv"
    make_file(path, rows)
    baseline = peak_memory_mb()  # after imports, before any row is processed
    print(f"rows={rows} batch_size={service.batch_size()} file={path.stat().st_size / 1024 / 1024:.1f} MB")
    print(f"peak memory before import: {baseline:.0f} MB")
    first = run_import(path, org_id, user_id)
    print("first import :", first)
    print(f"peak memory after first import: {peak_memory_mb():.0f} MB")
    second = run_import(path, org_id, user_id)
    print("second import:", second)
    print(f"peak memory after second import: {peak_memory_mb():.0f} MB")
    with Session(engine) as db:
        total = db.scalar(select(func.count()).select_from(Product))
    print(f"products in database: {total} (distinct SKUs accepted by the first import: {first['created']})")


if __name__ == "__main__":
    main()
