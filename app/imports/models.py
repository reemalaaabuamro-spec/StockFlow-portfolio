from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class ImportJob(Base):
    """One CSV import. The row is both the work queue and the progress record."""

    __tablename__ = "import_jobs"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_import_jobs_org_id"),
        CheckConstraint("status IN ('queued', 'running', 'completed', 'failed')", name="ck_import_jobs_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    filename: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), default="queued")
    error_message: Mapped[str | None] = mapped_column(Text)
    total_rows: Mapped[int | None]
    rows_done: Mapped[int] = mapped_column(default=0)  # data rows fully processed = where to resume
    created_count: Mapped[int] = mapped_column(default=0)
    updated_count: Mapped[int] = mapped_column(default=0)
    unchanged_count: Mapped[int] = mapped_column(default=0)
    rejected_count: Mapped[int] = mapped_column(default=0)
    request_id: Mapped[str | None] = mapped_column(String(64))  # the upload, see app.observe
    claimed_by: Mapped[str | None] = mapped_column(String(100))
    heartbeat_at: Mapped[datetime | None]
    attempts: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]


class ImportRowError(Base):
    __tablename__ = "import_errors"
    __table_args__ = (
        # A replayed batch can never record the same bad line twice.
        UniqueConstraint("job_id", "line_number", name="uq_import_errors_job_line"),
        ForeignKeyConstraint(["organization_id", "job_id"], ["import_jobs.organization_id", "import_jobs.id"]),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    job_id: Mapped[int]
    line_number: Mapped[int]
    sku: Mapped[str | None] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    price: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)


class ImportSeenSku(Base):
    """SKUs accepted so far in a job, to reject a repeated SKU even from a later batch.
    Written in the batch transaction, deleted when the job completes."""

    __tablename__ = "import_seen_skus"

    job_id: Mapped[int] = mapped_column(ForeignKey("import_jobs.id", ondelete="CASCADE"), primary_key=True)
    sku: Mapped[str] = mapped_column(String(64), primary_key=True)
    line_number: Mapped[int]
