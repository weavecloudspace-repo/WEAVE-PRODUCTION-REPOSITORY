"""Durable cache namespace fences, independent of Redis health."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import BigInteger, Column, ForeignKey, String, Table, Uuid, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.base_model import Base

# Operational state; no ORM object is required.
_epochs = Table(
    "academic_cache_epochs",
    Base.metadata,
    Column("tenant_id", Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True),
    Column("scope", String(90), primary_key=True),
    Column("generation", Uuid, nullable=False),
)


# Holds one in-flight scope bundle per writing transaction. The deferred
# migration trigger consumes it before the transaction can commit.
_pending = Table(
    "academic_cache_pending",
    Base.metadata,
    Column("transaction_id", BigInteger, primary_key=True, autoincrement=False),
    Column("scopes", JSONB, nullable=False),
)


async def read_epochs(
    db: AsyncSession, tenant_id: UUID, scopes: tuple[str, ...]
) -> tuple[str, ...]:
    """Capture all requested namespaces in one indexed PostgreSQL lookup."""
    rows = await db.execute(
        select(_epochs.c.scope, _epochs.c.generation).where(
            _epochs.c.tenant_id == tenant_id, _epochs.c.scope.in_(scopes)
        )
    )
    generations = {scope: generation.hex for scope, generation in rows}
    return tuple(generations.get(scope, "initial") for scope in scopes)
