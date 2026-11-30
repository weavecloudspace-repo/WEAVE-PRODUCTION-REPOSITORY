"""Exercise refresh-family serialization using independent PostgreSQL transactions."""

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.security import hash_refresh_token
from app.modules.auth import session_service
from app.modules.auth.models import AuthRefreshToken, AuthSession, AuthSessionActorType
from app.modules.auth.session_service import AuthSessionService


@pytest.mark.asyncio
async def test_concurrent_refresh_commits_one_successor(
    _create_test_tables, test_engine, monkeypatch
):
    # The committed seed is visible to both independent transactions.
    assert test_engine.url.host in ("localhost", "127.0.0.1")
    assert "test" in (test_engine.url.database or "").lower()
    session_id = uuid4()
    original_id = uuid4()
    original = uuid4().hex
    operation = uuid4()
    expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
    async with AsyncSession(test_engine, expire_on_commit=False) as db:
        db.add(
            AuthSession(
                id=session_id,
                actor_type=AuthSessionActorType.SUPERADMIN,
                actor_id=uuid4(),
                session_jti=uuid4().hex,
                expires_at=expires_at,
            )
        )
        await db.flush()
        db.add(
            AuthRefreshToken(
                id=original_id,
                session_id=session_id,
                token_hash=hash_refresh_token(original),
                token_jti=uuid4().hex,
                expires_at=expires_at,
            )
        )
        await db.commit()

    # Isolate external policy checks and receipt storage, not the database
    # repositories or their SELECT FOR UPDATE implementation.
    monkeypatch.setattr(
        session_service.SecurityResponseService, "enforce_actor_ip_allowed", AsyncMock()
    )
    monkeypatch.setattr(
        session_service.PlatformControlService, "enforce_actor_allowed", AsyncMock()
    )
    monkeypatch.setattr(
        AuthSessionService, "_claims_from_session", AsyncMock(return_value={"sub": "actor"})
    )
    receipts = {}
    first_store = asyncio.Event()
    second_started = asyncio.Event()

    async def store(**kwargs):
        first_store.set()
        await second_started.wait()
        key = (kwargs["session_id"], kwargs["token_hash"], kwargs["operation_id"])
        receipts[key] = kwargs["replacement"]

    async def recover(**kwargs):
        key = (kwargs["session_id"], kwargs["token_hash"], kwargs["operation_id"])
        return receipts.get(key)

    monkeypatch.setattr(session_service, "store_refresh_token", store)
    monkeypatch.setattr(session_service, "recover_refresh_token", recover)

    async def rotate(*, second=False):
        async with AsyncSession(test_engine, expire_on_commit=False) as db:
            if second:
                await first_store.wait()
                second_started.set()
            return await AuthSessionService.rotate_refresh_token(
                db,
                background_tasks=BackgroundTasks(),
                refresh_token=original,
                idempotency_key=operation,
            )

    try:
        async with asyncio.timeout(10):
            async with asyncio.TaskGroup() as group:
                first = group.create_task(rotate())
                second = group.create_task(rotate(second=True))
        assert first.result().refresh_token == second.result().refresh_token

        async with AsyncSession(test_engine, expire_on_commit=False) as db:
            tokens = list(
                (
                    await db.scalars(
                        select(AuthRefreshToken).where(AuthRefreshToken.session_id == session_id)
                    )
                ).all()
            )
            session = await db.get(AuthSession, session_id)
            assert session is not None
            assert session.compromised_at is None
            assert session.revoked_at is None
            assert len(tokens) == 2
            old = next(token for token in tokens if token.id == original_id)
            replacement = next(token for token in tokens if token.id != original_id)
            assert old.used_at is not None
            assert old.refresh_operation_id == operation
            assert old.replaced_by_token_id == replacement.id
            assert replacement.token_hash == hash_refresh_token(first.result().refresh_token)
            assert replacement.used_at is None
            assert replacement.revoked_at is None
    finally:
        async with AsyncSession(test_engine) as db:
            await db.execute(delete(AuthSession).where(AuthSession.id == session_id))
            await db.commit()
