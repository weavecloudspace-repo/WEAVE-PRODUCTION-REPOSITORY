"""Durable, tenant-owned academic workflow batches."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy import UniqueConstraint, Uuid, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.base_model import Base, PUBLIC_SCHEMA
from app.shared.mixins import TimestampMixin


class AcademicJob(TimestampMixin, Base):
    __tablename__ = "academic_jobs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "request_id", name="uq_academic_jobs_tenant_request"),
        CheckConstraint(
            "status IN ('queued','running','completed','failed','cancelled')",
            name="ck_academic_jobs_status",
        ),
        CheckConstraint(
            "total >= 0 AND processed >= 0 AND skipped >= 0 AND processed + skipped <= total",
            name="ck_academic_jobs_counts",
        ),
        CheckConstraint(
            "NOT targets_pending OR (status IN ('queued','failed') AND total = 0)",
            name="ck_academic_jobs_pending_targets",
        ),
        CheckConstraint(
            "undoable_processed >= 0 AND undoable_processed <= processed",
            name="ck_academic_jobs_undoable_counts",
        ),
        CheckConstraint(
            "refreshed IS NULL OR (refreshed >= 0 AND refreshed <= processed)",
            name="ck_academic_jobs_refreshed_count",
        ),
        Index("ix_academic_jobs_tenant_created", "tenant_id", "created_at"),
        Index("ix_academic_jobs_dispatch", "status", "created_at", "id"),
        Index(
            "ix_academic_jobs_scope",
            "tenant_id",
            "class_id",
            "academic_session_id",
            "academic_term_id",
            "status",
        ),
        Index(
            "uq_academic_jobs_running_scope",
            "tenant_id",
            "class_id",
            "academic_session_id",
            "academic_term_id",
            unique=True,
            postgresql_where=text("status = 'running'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey(f"{PUBLIC_SCHEMA}.tenants.id"))
    requested_by_id: Mapped[UUID] = mapped_column(Uuid)
    actor_id: Mapped[UUID] = mapped_column(Uuid)
    request_id: Mapped[UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(String(32))
    stamp_snapshot: Mapped[dict | None] = mapped_column(JSONB)
    payload: Mapped[dict] = mapped_column(JSONB)
    class_id: Mapped[UUID] = mapped_column(Uuid)
    academic_session_id: Mapped[UUID] = mapped_column(Uuid)
    academic_term_id: Mapped[UUID] = mapped_column(Uuid)
    class_name: Mapped[str] = mapped_column(String(121))
    session_name: Mapped[str] = mapped_column(String(150))
    term_name: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="queued", server_default="queued")
    targets_pending: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    total: Mapped[int] = mapped_column(Integer)
    processed: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    refreshed: Mapped[int | None] = mapped_column(Integer)
    skipped: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(String(500))
    retryable: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    attempt: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Every committed execution step advances this fencing token.
    revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    undoable_processed: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cancelled_by_id: Mapped[UUID | None] = mapped_column(Uuid)
    cancelled_by_actor_type: Mapped[str | None] = mapped_column(String(16))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    history_cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AcademicJobItem(Base):
    __tablename__ = "academic_job_items"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','processed','skipped')", name="ck_academic_job_items_status"
        ),
        Index("ix_academic_job_items_pending", "job_id", "status", "target_id"),
    )

    job_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{PUBLIC_SCHEMA}.academic_jobs.id", ondelete="CASCADE"), primary_key=True
    )
    target_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", server_default="pending")
    reason: Mapped[str | None] = mapped_column(String(500))
    undo_evidence: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
