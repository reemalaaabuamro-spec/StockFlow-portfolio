from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Shipment(Base):
    """One per paid order. The row is also the work queue for the shipping worker.

    pending: not at the provider as far as we know. sent: may be there, look it up first.
    cancelled: its order was cancelled when a payment conflict was closed (ADR 0020); never sent.
    """

    __tablename__ = "shipments"
    __table_args__ = (
        UniqueConstraint("order_id", name="uq_shipments_order"),
        UniqueConstraint("reference", name="uq_shipments_reference"),
        CheckConstraint("status IN ('pending', 'sent', 'created', 'needs_review', 'cancelled')", name="ck_shipments_status"),
        ForeignKeyConstraint(["organization_id", "order_id"], ["orders.organization_id", "orders.id"]),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    order_id: Mapped[int]
    reference: Mapped[str] = mapped_column(String(64))  # one per order, also the idempotency key
    status: Mapped[str] = mapped_column(String(20), default="pending")
    tracking_number: Mapped[str | None] = mapped_column(String(100))
    tries: Mapped[int] = mapped_column(default=0)
    claim_number: Mapped[int] = mapped_column(default=0)  # fencing token
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    queued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())  # time limit
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OutboxMessage(Base):
    """A notification that must be sent, written in the same transaction as the fact it announces."""

    __tablename__ = "outbox"
    __table_args__ = (
        UniqueConstraint("order_id", "kind", name="uq_outbox_order_kind"),
        ForeignKeyConstraint(["organization_id", "order_id"], ["orders.organization_id", "orders.id"]),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    order_id: Mapped[int]
    kind: Mapped[str] = mapped_column(String(40))
    queued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    tries: Mapped[int] = mapped_column(default=0)
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Failed too often: no longer tried until an admin asks for it again.
    gave_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
