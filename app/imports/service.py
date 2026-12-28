"""CSV import: a queue in the database, a worker that can die at any moment, batches that are safe to repeat.

Why it survives a crash: every batch is ONE transaction that writes the products, the rejected
lines, the seen SKUs and the job's progress (rows_done) together. After a crash the database holds
either the whole batch or none of it, so the next worker simply continues from rows_done.
"""

import csv
import hashlib
import logging
import os
import time
import uuid
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import func, literal_column, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.catalog.models import Product
from app.catalog.routes import ProductIn
from app.db import engine
from app.imports.models import ImportJob, ImportRowError, ImportSeenSku
from app.imports.spreadsheet import unescape
from app.observe import following, request_id

log = logging.getLogger("stockflow.imports")

REQUIRED_COLUMNS = ("sku", "name", "price")
MAX_ATTEMPTS = 3  # a job that crashes its worker this many times without finishing a batch is marked failed (poison job)


def import_dir() -> Path:
    path = Path(os.environ.get("IMPORT_DIR", "data/imports"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def lease_seconds() -> float:
    return float(os.environ.get("IMPORT_LEASE_SECONDS", "60"))


def batch_size() -> int:
    return int(os.environ.get("IMPORT_BATCH_SIZE", "1000"))


def file_path(job_id: int) -> Path:
    return import_dir() / f"{job_id}.csv"


class LostLease(Exception):
    """Another worker owns the job now (or it finished): stop without writing anything."""


def save_upload(db: Session, organization_id: int, user_id: int, filename: str, source, max_bytes: int):
    """Stream the upload to disk (never in memory), hash it, and queue the job. Returns the job.

    The file is kept so a resumed worker reads exactly the same bytes: resuming from a row number
    only makes sense if the file cannot change underneath it.
    """
    job = ImportJob(
        organization_id=organization_id,
        created_by=user_id,
        filename=filename[:255],
        sha256="",
        status="queued",
        request_id=request_id.get(),
    )
    db.add(job)
    db.flush()
    path = file_path(job.id)
    digest, size = hashlib.sha256(), 0
    try:
        with open(path, "wb") as out:
            while chunk := source.read(64 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    raise TooLarge()
                if b"\x00" in chunk:  # a text file never holds one; also the database refuses it
                    raise NotText()
                digest.update(chunk)
                out.write(chunk)
        job.sha256 = digest.hexdigest()
        db.commit()
    except BaseException:
        db.rollback()
        path.unlink(missing_ok=True)
        raise
    return job


class TooLarge(Exception):
    pass


class NotText(Exception):
    pass


# ---------------------------------------------------------------- queue

def claim_next(worker_id: str) -> int | None:
    """Take one job: a queued one, or a running one whose worker stopped sending heartbeats.

    FOR UPDATE SKIP LOCKED: concurrent workers never wait for each other and never take the same row.
    """
    with Session(engine) as db:
        while True:
            job = db.scalar(
                select(ImportJob)
                .where(
                    or_(
                        ImportJob.status == "queued",
                        (ImportJob.status == "running")
                        & (ImportJob.heartbeat_at < func.now() - func.make_interval(0, 0, 0, 0, 0, 0, lease_seconds())),
                    )
                )
                .order_by(ImportJob.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if job is None:
                db.rollback()
                return None
            if job.attempts >= MAX_ATTEMPTS:
                job.status = "failed"
                job.error_message = f"Gave up after {job.attempts} attempts without progress (the worker kept dying)"
                job.finished_at = func.now()
                db.commit()
                continue
            job.status = "running"
            job.claimed_by = worker_id
            job.heartbeat_at = func.now()
            job.attempts += 1
            db.commit()
            return job.id


def new_worker_id() -> str:
    return f"{os.getpid()}-{uuid.uuid4().hex[:8]}"


# ---------------------------------------------------------------- one job

def process_job(job_id: int, worker_id: str, after_batch=None):
    """Run a claimed job to the end. after_batch(n) is a test hook that may raise to simulate a crash."""
    with Session(engine) as db:
        origin = db.scalar(select(ImportJob.request_id).where(ImportJob.id == job_id))
    with following(origin):
        _process_safely(job_id, worker_id, after_batch)


def _process_safely(job_id: int, worker_id: str, after_batch):
    try:
        _process(job_id, worker_id, after_batch)
        log.info("job %s processed", job_id)
    except LostLease:
        log.warning("job %s: lease lost, stopping", job_id)
    except (UnicodeDecodeError, csv.Error) as error:
        # The file itself is broken: retrying cannot help. Rows before the break stay imported.
        try:
            _fail(job_id, worker_id, f"Unreadable file: {error}")
        except LostLease:
            pass


def _fence(db: Session, job_id: int, worker_id: str) -> ImportJob:
    """Lock the job row and check we still own it. Held until the batch commits."""
    job = db.scalar(
        select(ImportJob)
        .where(ImportJob.id == job_id, ImportJob.claimed_by == worker_id, ImportJob.status == "running")
        .with_for_update()
    )
    if job is None:
        raise LostLease()
    return job


def _fail(job_id: int, worker_id: str, message: str):
    with Session(engine) as db:
        job = _fence(db, job_id, worker_id)
        job.status = "failed"
        job.error_message = message
        job.finished_at = func.now()
        db.commit()


def _process(job_id: int, worker_id: str, after_batch):
    with Session(engine) as db:
        job = db.get(ImportJob, job_id)
        organization_id, rows_done, total_rows = job.organization_id, job.rows_done, job.total_rows
        db.rollback()

    path = file_path(job_id)
    if not path.exists():
        return _fail(job_id, worker_id, "Uploaded file is missing")

    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        try:
            fields = reader.fieldnames or []
        except csv.Error as error:
            return _fail(job_id, worker_id, f"Not a readable CSV file: {error}")
        missing = [c for c in REQUIRED_COLUMNS if c not in fields]
        if missing:
            return _fail(job_id, worker_id, f"Missing columns: {', '.join(missing)}")

        if total_rows is None:
            # Count the same way we read (DictReader skips blank lines), so progress adds up to 100%.
            with open(path, newline="", encoding="utf-8-sig") as counting:
                total_rows = sum(1 for _ in csv.DictReader(counting))
            with Session(engine) as db:
                _fence(db, job_id, worker_id).total_rows = total_rows
                db.commit()

        for _ in range(rows_done):  # resume: skip what an earlier worker already committed
            next(reader, None)

        batch_number = 0
        while True:
            batch = []
            for row in reader:
                batch.append((reader.line_num, row))
                if len(batch) >= batch_size():
                    break
            if not batch:
                break
            _run_batch(job_id, worker_id, organization_id, batch)
            batch_number += 1
            if after_batch:
                after_batch(batch_number)

    with Session(engine) as db:
        job = _fence(db, job_id, worker_id)
        db.execute(text("DELETE FROM import_seen_skus WHERE job_id = :id"), {"id": job_id})
        job.status = "completed"
        job.finished_at = func.now()
        db.commit()


def _validate(row: dict) -> tuple[dict | None, str | None]:
    """Same rules as the products API. Returns (clean values, None) or (None, reason)."""
    if None in row:
        return None, "too many columns"
    if any(row.get(c) is None for c in REQUIRED_COLUMNS):
        return None, "too few columns"
    try:
        product = ProductIn.model_validate({c: unescape(row[c]) for c in REQUIRED_COLUMNS})
    except ValidationError as error:
        first = error.errors()[0]
        return None, f"{'.'.join(map(str, first['loc']))}: {first['msg']}"
    return product.model_dump(), None


def _run_batch(job_id: int, worker_id: str, organization_id: int, batch: list):
    with Session(engine) as db:
        job = _fence(db, job_id, worker_id)  # raises LostLease, and keeps the job row locked

        valid, errors = [], []  # valid: (line, clean); errors: (line, row, reason)
        for line, row in batch:
            clean, reason = _validate(row)
            if reason:
                errors.append((line, row, reason))
            else:
                valid.append((line, clean))

        # A SKU already accepted earlier in this file (maybe in an earlier batch) is a contradiction.
        accepted_lines = set()
        if valid:
            # Rows go in as parameters, not .values([...]): one statement shape, built and cached once.
            inserted = db.execute(
                insert(ImportSeenSku).on_conflict_do_nothing().returning(ImportSeenSku.line_number),
                [{"job_id": job_id, "sku": c["sku"], "line_number": line} for line, c in valid],
            )
            accepted_lines = {r[0] for r in inserted}
        rejected_dupes = [(line, c) for line, c in valid if line not in accepted_lines]
        if rejected_dupes:
            first_seen = dict(
                db.execute(
                    select(ImportSeenSku.sku, ImportSeenSku.line_number).where(
                        ImportSeenSku.job_id == job_id, ImportSeenSku.sku.in_([c["sku"] for _, c in rejected_dupes])
                    )
                ).all()
            )
            for line, c in rejected_dupes:
                row = {"sku": c["sku"], "name": c["name"], "price": str(c["price"])}
                errors.append((line, row, f"duplicate SKU in this file, first seen on line {first_seen[c['sku']]}"))
        # In SKU order, so two imports of one company lock shared products in the same order (no deadlock).
        to_write = sorted((c for line, c in valid if line in accepted_lines), key=lambda c: c["sku"])

        created = updated = 0
        if to_write:
            statement = insert(Product)
            statement = statement.on_conflict_do_update(
                index_elements=["organization_id", "sku"],
                index_where=Product.deleted_at.is_(None),  # SKU is unique among live products only
                set_={"name": statement.excluded.name, "price": statement.excluded.price},
                # Skip identical rows: no write, and they are reported as "unchanged".
                where=or_(Product.name != statement.excluded.name, Product.price != statement.excluded.price),
            ).returning(literal_column("(products.xmax = 0)"))
            flags = [r[0] for r in db.execute(statement, [{**c, "organization_id": organization_id} for c in to_write])]
            created = sum(flags)
            updated = len(flags) - created
        unchanged = len(to_write) - created - updated

        if errors:
            db.execute(
                insert(ImportRowError).on_conflict_do_nothing(constraint="uq_import_errors_job_line"),
                [
                    {
                        "organization_id": organization_id,
                        "job_id": job_id,
                        "line_number": line,
                        "sku": _clip(row.get("sku")),
                        "name": _clip(row.get("name")),
                        "price": _clip(row.get("price")),
                        "reason": reason,
                    }
                    for line, row, reason in errors
                ],
            )

        # Progress and heartbeat in the same transaction as the data: they cannot disagree.
        job.rows_done += len(batch)
        job.created_count += created
        job.updated_count += updated
        job.unchanged_count += unchanged
        job.rejected_count += len(errors)
        job.heartbeat_at = func.now()
        job.attempts = 1  # it moved forward: only attempts stuck at the same place count towards MAX_ATTEMPTS
        db.commit()


def _clip(value, limit=500):
    if value is None:
        return None
    return str(value)[:limit]


# ---------------------------------------------------------------- worker loop

def run_forever(poll_seconds: float = 1.0):
    worker_id = new_worker_id()
    log.info("worker %s started", worker_id)
    while True:
        job_id = None
        try:
            job_id = claim_next(worker_id)
            if job_id is None:
                time.sleep(poll_seconds)
            else:
                process_job(job_id, worker_id)
        except Exception:
            # Leave the job as it is: after the lease expires it is retried, up to MAX_ATTEMPTS.
            # Without a job the database did not answer: wait for it, as the other workers do.
            log.exception("job %s crashed", job_id)
            time.sleep(poll_seconds)


def run_pending(worker_id: str | None = None, after_batch=None) -> int:
    """Process every claimable job once, then return how many were run (used by tests and scripts)."""
    worker_id = worker_id or new_worker_id()
    count = 0
    while (job_id := claim_next(worker_id)) is not None:
        process_job(job_id, worker_id, after_batch)
        count += 1
    return count
