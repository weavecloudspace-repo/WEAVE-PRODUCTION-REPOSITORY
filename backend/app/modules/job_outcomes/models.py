"""Per-admin receipts for a particular terminal job outcome."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.base_model import Base, PUBLIC_SCHEMA


class JobOutcomeReceipt(Base):
    __tablename__ = "job_outcome_receipts"
    __table_args__ = (
        CheckConstraint("source IN ('academic', 'import')", name="ck_job_outcome_receipts_source"),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{PUBLIC_SCHEMA}.tenants.id", ondelete="CASCADE"), primary_key=True
    )
    admin_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{PUBLIC_SCHEMA}.tenant_admins.id", ondelete="CASCADE"), primary_key=True
    )
    source: Mapped[str] = mapped_column(String(8), primary_key=True)
    job_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TeacherJobOutcomeReceipt(Base):
    """Per-membership acknowledgements, isolated from administrator receipts."""

    __tablename__ = "teacher_job_outcome_receipts"

    tenant_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    teacher_membership_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    job_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{PUBLIC_SCHEMA}.academic_jobs.id", ondelete="CASCADE"), primary_key=True
    )
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "teacher_membership_id"],
            [
                f"{PUBLIC_SCHEMA}.teacher_memberships.tenant_id",
                f"{PUBLIC_SCHEMA}.teacher_memberships.id",
            ],
            ondelete="CASCADE",
            name="fk_teacher_job_outcome_receipts_teacher",
        ),
    )
