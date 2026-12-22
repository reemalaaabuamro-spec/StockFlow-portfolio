from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class PaymentAttempt(Base):
    """One try to charge one order. The row is also the work queue for the payment worker.

    pending: nobody has called the provider, safe to charge.
    sent:    a call MAY have reached the provider: ask it, never charge again.
    """

    __tablename__ = "payment_attempts"
    __table_args__ = (
        UniqueConstraint("reference", name="uq_payment_attempts_reference"),
        CheckConstraint(
            "status IN ('pending', 'sent', 'succeeded', 'declined', 'voided', 'needs_review')",
            name="ck_payment_attempts_status",
        ),
        ForeignKeyConstraint(["organization_id", "order_id"], ["orders.organization_id", "orders.id"]),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    order_id: Mapped[int]
    reference: Mapped[str] = mapped_column(String(64))
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    payment_token: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    tries: Mapped[int] = mapped_column(default=0)
    claim_number: Mapped[int] = mapped_column(default=0)  # fencing token
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PaymentCircuit(Base):
    """Health of the payment provider, shared by the API and every worker. A single row (id 1).

    closed: opened_at is NULL.  open: opened_at is set; nobody calls until open_until, then ONE probe.
    """

    __tablename__ = "payment_circuit"

    id: Mapped[int] = mapped_column(primary_key=True)
    failures: Mapped[int] = mapped_column(default=0)  # consecutive calls with no usable answer
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    open_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WebhookEvent(Base):
    """Every processed provider event. The primary key is what makes a redelivery harmless."""

    __tablename__ = "webhook_events"

    event_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    reference: Mapped[str] = mapped_column(String(64))
    outcome: Mapped[str] = mapped_column(String(20))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PaymentConflict(Base):
    """The provider contradicts what we settled. A person has to look; nothing is moved automatically."""

    __tablename__ = "payment_conflicts"
    __table_args__ = (
        UniqueConstraint("attempt_id", "reason", name="uq_payment_conflicts_attempt_reason"),
        ForeignKeyConstraint(["organization_id", "order_id"], ["orders.organization_id", "orders.id"]),
        CheckConstraint("decision IS NULL OR decision IN ('continue', 'cancel')", name="ck_payment_conflicts_decision"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    order_id: Mapped[int]
    attempt_id: Mapped[int] = mapped_column(ForeignKey("payment_attempts.id"))
    reason: Mapped[str] = mapped_column(String(40))
    claimed_outcome: Mapped[str] = mapped_column(String(20))
    claimed_amount: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # What the admin decided for the order it held (ADR 0020). None: an amount mismatch, or closed before decisions.
    decision: Mapped[str | None] = mapped_column(String(20))
