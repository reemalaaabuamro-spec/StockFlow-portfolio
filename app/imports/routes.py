import csv
import io
import re
import unicodedata

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.models import Membership
from app.auth.security import current_membership, require_role
from app.db import engine, get_db
from app.imports import service
from app.imports.spreadsheet import escape
from app.imports.models import ImportJob, ImportRowError

router = APIRouter(prefix="/imports", tags=["imports"])

MAX_UPLOAD_BYTES = 20 * 1024 * 1024


def job_view(job: ImportJob) -> dict:
    if job.status == "completed":
        percent = 100.0
    elif job.total_rows:
        percent = round(100 * job.rows_done / job.total_rows, 1)
    else:
        percent = 0.0
    return {
        "id": job.id,
        "filename": job.filename,
        "status": job.status,
        "progress_percent": percent,
        "rows_done": job.rows_done,
        "total_rows": job.total_rows,
        "created": job.created_count,
        "updated": job.updated_count,
        "unchanged": job.unchanged_count,
        "rejected": job.rejected_count,
        "error_message": job.error_message,
    }


def safe_name(filename: str) -> str:
    """The name is only shown back (the file is stored as <job id>.csv): no path, no control characters."""
    name = re.split(r"[/\\]", filename)[-1]
    name = "".join(c for c in name if not unicodedata.category(c).startswith("C"))
    stem, dot, extension = name.rpartition(".")
    if not dot or extension.lower() != "csv":
        raise HTTPException(415, "Only .csv files are accepted")
    return f"{stem[:255 - 4]}.{extension}"


def find_job(db: Session, membership: Membership, job_id: int) -> ImportJob:
    job = db.scalar(
        select(ImportJob).where(ImportJob.id == job_id, ImportJob.organization_id == membership.organization_id)
    )
    if job is None:
        raise HTTPException(404, "Import not found")
    return job


@router.post("", status_code=202)
def upload(
    file: UploadFile,
    membership: Membership = Depends(require_role("admin", "manager")),
    db: Session = Depends(get_db),
):
    """Accepts the file and queues it. A separate worker process does the import."""
    try:
        job = service.save_upload(
            db, membership.organization_id, membership.user_id, safe_name(file.filename or ""),
            file.file, MAX_UPLOAD_BYTES,
        )
    except service.TooLarge:
        raise HTTPException(413, f"File is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
    except service.NotText:
        raise HTTPException(415, "This is not a CSV file (it holds binary data)")
    return job_view(job)


@router.get("/{job_id}")
def get_import(
    job_id: int,
    membership: Membership = Depends(current_membership),
    db: Session = Depends(get_db),
):
    return job_view(find_job(db, membership, job_id))


@router.get("/{job_id}/errors")
def list_errors(
    job_id: int,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    membership: Membership = Depends(current_membership),
    db: Session = Depends(get_db),
):
    find_job(db, membership, job_id)
    rows = db.scalars(
        select(ImportRowError)
        .where(ImportRowError.job_id == job_id, ImportRowError.organization_id == membership.organization_id)
        .order_by(ImportRowError.line_number)
        .limit(limit)
        .offset(offset)
    )
    return [{"line_number": e.line_number, "sku": e.sku, "name": e.name, "price": e.price, "reason": e.reason} for e in rows]


@router.get("/{job_id}/errors.csv")
def download_errors(
    job_id: int,
    membership: Membership = Depends(current_membership),
    db: Session = Depends(get_db),
):
    """The rejected rows as a CSV with the same sku,name,price columns: fix it and upload it again.
    The extra line_number and reason columns are ignored by the importer."""
    find_job(db, membership, job_id)
    organization_id = membership.organization_id

    def rows():
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["sku", "name", "price", "line_number", "reason"])
        yield buffer.getvalue()  # the header is sent even when there are no errors
        buffer.seek(0)
        buffer.truncate()
        with Session(engine) as stream_db:
            query = (
                select(ImportRowError)
                .where(ImportRowError.job_id == job_id, ImportRowError.organization_id == organization_id)
                .order_by(ImportRowError.line_number)
                .execution_options(yield_per=1000)
            )
            for e in stream_db.scalars(query):
                writer.writerow([escape(v) for v in (e.sku or "", e.name or "", e.price or "", e.line_number, e.reason)])
                yield buffer.getvalue()
                buffer.seek(0)
                buffer.truncate()

    return StreamingResponse(
        rows(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="import-{job_id}-errors.csv"'},
    )
