"""Cryptographic receipt isolation and transient failure behavior."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.exceptions import AppException
from app.modules.auth import refresh_recovery


@pytest.mark.asyncio
async def test_receipt_round_trip_and_operation_isolation(monkeypatch):
    values = {}
    redis = AsyncMock()

    async def set_value(key, value, **kwargs):
        assert kwargs["ex"] == 900
        values[key] = value
        return True

    async def get_value(key):
        return values.get(key)

    redis.set.side_effect = set_value
    redis.get.side_effect = get_value
    monkeypatch.setattr(refresh_recovery, "get_runtime_redis", lambda: redis)
    session, operation = uuid4(), uuid4()
    args = {"session_id": session, "token_hash": "old-hash", "operation_id": operation}
    await refresh_recovery.store_refresh_token(
        **args, replacement="replacement-secret", ttl_seconds=900
    )
    assert "replacement-secret" not in next(iter(values.values()))
    assert await refresh_recovery.recover_refresh_token(**args) == "replacement-secret"
    assert await refresh_recovery.recover_refresh_token(
        **{**args, "operation_id": uuid4()}
    ) is None
    assert await refresh_recovery.recover_refresh_token(
        **{**args, "session_id": uuid4()}
    ) is None


@pytest.mark.asyncio
async def test_redis_unavailable_is_retryable(monkeypatch):
    monkeypatch.setattr(refresh_recovery, "get_runtime_redis", lambda: None)
    with pytest.raises(AppException) as error:
        await refresh_recovery.recover_refresh_token(
            session_id=uuid4(), token_hash="old-hash", operation_id=uuid4()
        )
    assert error.value.status_code == 503
