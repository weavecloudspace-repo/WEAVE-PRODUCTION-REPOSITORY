"""Exercise the web rotation decision tree without a Redis or database process."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.security import hash_refresh_token
from app.core.exceptions import AppException, UnauthorizedException
from app.modules.auth import session_service
from app.modules.auth.models import AuthRefreshToken, AuthSession, AuthSessionActorType
from app.modules.auth.repository import AuthRefreshTokenRepository, AuthSessionRepository
from app.modules.auth.session_service import AuthSessionService
from app.modules.teachers.repository import TeacherMembershipRepository


@pytest.fixture
def rotation(monkeypatch):
    now = datetime.now(timezone.utc)
    session = AuthSession(
        id=uuid4(),
        actor_id=uuid4(),
        actor_type=AuthSessionActorType.SUPERADMIN,
        session_jti=uuid4().hex,
        expires_at=now + timedelta(days=1),
    )
    old = AuthRefreshToken(
        id=uuid4(),
        session_id=session.id,
        token_hash=hash_refresh_token("old-token"),
        expires_at=session.expires_at,
        token_jti=uuid4().hex,
    )
    replacement = AuthRefreshToken(
        id=uuid4(),
        session_id=session.id,
        token_hash=hash_refresh_token("replacement-token"),
        expires_at=session.expires_at,
        token_jti=uuid4().hex,
    )
    db = AsyncMock(spec=AsyncSession)
    monkeypatch.setattr(
        AuthSessionService, "_lock_refresh_session", AsyncMock(return_value=(session, old))
    )
    monkeypatch.setattr(
        session_service.SecurityResponseService, "enforce_actor_ip_allowed", AsyncMock()
    )
    monkeypatch.setattr(
        session_service.PlatformControlService, "enforce_actor_allowed", AsyncMock()
    )
    monkeypatch.setattr(
        AuthSessionService, "_claims_from_session", AsyncMock(return_value={"sub": "actor"})
    )
    monkeypatch.setattr(AuthSessionService, "_announce_revocation", AsyncMock())
    monkeypatch.setattr(session_service.SecurityAlertService, "notify_refresh_token_reuse", Mock())
    monkeypatch.setattr(AuthSessionRepository, "touch_session", AsyncMock())
    monkeypatch.setattr(AuthSessionRepository, "mark_session_compromised", AsyncMock())
    monkeypatch.setattr(AuthRefreshTokenRepository, "mark_reuse_detected", AsyncMock())
    monkeypatch.setattr(AuthRefreshTokenRepository, "revoke_tokens_for_session", AsyncMock())
    monkeypatch.setattr(
        AuthRefreshTokenRepository, "get_by_hash", AsyncMock(return_value=replacement)
    )
    monkeypatch.setattr(AuthRefreshTokenRepository, "get_predecessor", AsyncMock(return_value=None))
    monkeypatch.setattr(
        AuthRefreshTokenRepository, "create_refresh_token", AsyncMock(return_value=replacement)
    )
    monkeypatch.setattr(AuthRefreshTokenRepository, "mark_used", AsyncMock())
    monkeypatch.setattr(session_service, "generate_refresh_token", lambda: "replacement-token")
    monkeypatch.setattr(session_service, "create_access_token", lambda *a, **kw: "access-token")
    monkeypatch.setattr(session_service, "store_refresh_token", AsyncMock())
    monkeypatch.setattr(
        session_service, "recover_refresh_token", AsyncMock(return_value="replacement-token")
    )
    return db, session, old, replacement


@pytest.mark.asyncio
async def test_matching_operation_recovers_without_another_rotation(rotation):
    db, _, old, replacement = rotation
    operation = uuid4()
    old.used_at = datetime.now(timezone.utc)
    old.refresh_operation_id = operation
    old.replaced_by_token_id = replacement.id

    pair = await AuthSessionService.rotate_refresh_token(
        db, background_tasks=BackgroundTasks(), refresh_token="old-token", idempotency_key=operation
    )

    assert pair.refresh_token == "replacement-token"
    AuthRefreshTokenRepository.create_refresh_token.assert_not_awaited()
    AuthRefreshTokenRepository.mark_reuse_detected.assert_not_awaited()
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("missing_key", [True, False])
async def test_mismatched_operation_preserves_family_reuse_detection(
    rotation, missing_key, monkeypatch
):
    db, _, old, replacement = rotation
    old.used_at = datetime.now(timezone.utc)
    old.refresh_operation_id = uuid4()
    old.replaced_by_token_id = replacement.id
    warning = Mock()
    monkeypatch.setattr(session_service.logger, "warning", warning)

    with pytest.raises(UnauthorizedException):
        await AuthSessionService.rotate_refresh_token(
            db,
            background_tasks=BackgroundTasks(),
            refresh_token="old-token",
            idempotency_key=None if missing_key else uuid4(),
            refresh_trigger="unauthorized",
            refresh_is_retry=False,
        )

    AuthRefreshTokenRepository.mark_reuse_detected.assert_awaited_once()
    AuthSessionRepository.mark_session_compromised.assert_awaited_once()
    AuthRefreshTokenRepository.revoke_tokens_for_session.assert_awaited_once()
    db.commit.assert_awaited_once()
    fields = warning.call_args.kwargs["extra"]
    assert fields["refresh_trigger"] == "unauthorized"
    assert fields["refresh_is_retry"] is False
    assert fields["key_present"] is not missing_key
    assert fields["stored_key_present"] is True
    assert fields["key_matches"] is False
    assert fields["token_already_used"] is True
    assert fields["refresh_token_ref"] == str(old.id)
    assert fields["replacement_token_ref"] == str(replacement.id)
    assert str(old.refresh_operation_id) not in str(fields)
    assert "old-token" not in str(fields)


@pytest.mark.asyncio
async def test_redis_failure_does_not_consume_original_token(rotation, monkeypatch):
    db, _, old, _ = rotation
    monkeypatch.setattr(
        session_service, "store_refresh_token", AsyncMock(side_effect=AppException(503, "offline"))
    )
    with pytest.raises(AppException) as error:
        await AuthSessionService.rotate_refresh_token(
            db,
            background_tasks=BackgroundTasks(),
            refresh_token="old-token",
            idempotency_key=uuid4(),
        )
    assert error.value.status_code == 503
    assert old.refresh_operation_id is None
    AuthRefreshTokenRepository.mark_used.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_recovery_cannot_return_consumed_replacement(rotation):
    db, _, old, replacement = rotation
    operation = uuid4()
    old.used_at = datetime.now(timezone.utc)
    old.refresh_operation_id = operation
    old.replaced_by_token_id = replacement.id
    replacement.used_at = old.used_at

    with pytest.raises(UnauthorizedException):
        await AuthSessionService.rotate_refresh_token(
            db,
            background_tasks=BackgroundTasks(),
            refresh_token="old-token",
            idempotency_key=operation,
        )

    AuthRefreshTokenRepository.create_refresh_token.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_replacement_cookie_acknowledges_pending_operation(rotation, monkeypatch):
    db, session, old, replacement = rotation
    operation = uuid4()
    old.used_at = datetime.now(timezone.utc)
    old.refresh_operation_id = operation
    old.replaced_by_token_id = replacement.id
    monkeypatch.setattr(
        AuthSessionService, "_lock_refresh_session", AsyncMock(return_value=(session, replacement))
    )
    monkeypatch.setattr(AuthRefreshTokenRepository, "get_predecessor", AsyncMock(return_value=old))

    pair = await AuthSessionService.rotate_refresh_token(
        db,
        background_tasks=BackgroundTasks(),
        refresh_token="replacement-token",
        idempotency_key=operation,
    )

    assert pair.refresh_token == "replacement-token"
    AuthRefreshTokenRepository.create_refresh_token.assert_not_awaited()
    AuthRefreshTokenRepository.mark_used.assert_not_awaited()
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_legacy_client_rotates_without_redis(rotation):
    db, _, old, _ = rotation
    pair = await AuthSessionService.rotate_refresh_token(
        db, background_tasks=BackgroundTasks(), refresh_token="old-token"
    )

    assert pair.refresh_token == "replacement-token"
    assert old.refresh_operation_id is None
    AuthRefreshTokenRepository.mark_used.assert_awaited_once()
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("actor_type", list(AuthSessionActorType))
async def test_refresh_lookup_locks_family_before_token_in_two_queries(actor_type):
    session = AuthSession(id=uuid4(), actor_type=actor_type)
    token = AuthRefreshToken(id=uuid4(), session_id=session.id)
    db = AsyncMock(spec=AsyncSession)
    db.execute.side_effect = [
        Mock(scalar_one_or_none=Mock(return_value=session)),
        Mock(scalar_one_or_none=Mock(return_value=token)),
    ]

    actual = await AuthSessionService._lock_refresh_session(db, "test-hash")

    assert actual == (session, token)
    assert db.execute.await_count == 2
    first, second = db.execute.await_args_list
    family_sql = str(first.args[0].compile(dialect=postgresql.dialect()))
    token_sql = str(second.args[0].compile(dialect=postgresql.dialect()))
    assert "JOIN public.auth_refresh_tokens" in family_sql
    assert family_sql.rstrip().endswith("FOR UPDATE OF auth_sessions")
    assert "FROM public.auth_refresh_tokens" in token_sql
    assert token_sql.rstrip().endswith("FOR UPDATE")


@pytest.mark.asyncio
async def test_unknown_refresh_hash_does_not_lock_token():
    db = AsyncMock(spec=AsyncSession)
    db.execute.return_value = Mock(scalar_one_or_none=Mock(return_value=None))

    assert await AuthSessionService._lock_refresh_session(db, "unknown") == (None, None)
    assert db.execute.await_count == 1


@pytest.mark.asyncio
async def test_teacher_refresh_can_load_account_in_membership_query():
    db = AsyncMock(spec=AsyncSession)
    db.execute.return_value = Mock(scalar_one_or_none=Mock(return_value=None))

    await TeacherMembershipRepository.get_by_id(db, uuid4(), tenant_id=uuid4(), join_account=True)

    db.execute.assert_awaited_once()
    query = db.execute.await_args.args[0]
    sql = str(query.compile(dialect=postgresql.dialect()))
    assert "JOIN" in sql
    assert "FOR UPDATE" not in sql
