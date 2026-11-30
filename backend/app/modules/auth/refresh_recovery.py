"""Short-lived encrypted recovery receipts for web refresh-token rotations."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from functools import lru_cache
from uuid import UUID

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config.logging import get_logger
from app.config.settings import settings
from app.core.cache.redis import get_runtime_redis
from app.core.exceptions import AppException

RECOVERY_TTL_SECONDS = 900
logger = get_logger(__name__)


@lru_cache(maxsize=1)
def _keys() -> tuple[bytes, bytes]:
    material = HKDF(
        algorithm=hashes.SHA256(),
        length=64,
        salt=b"weave-web-refresh-recovery-v1",
        info=b"weave/web/auth/refresh-recovery",
    ).derive(settings.SECRET_KEY.encode("utf-8"))
    return material[:32], material[32:]


def _fingerprint(session_id: UUID, token_hash: str, operation_id: UUID) -> str:
    message = f"{session_id}|{token_hash}|{operation_id}".encode()
    return hmac.new(_keys()[1], message, hashlib.sha256).hexdigest()


def _unavailable() -> AppException:
    logger.warning("auth.refresh.recovery_unavailable")
    return AppException(
        status_code=503,
        detail="Session recovery is temporarily unavailable. Please retry.",
        headers={"Retry-After": "2"},
        payload={"retryable": True},
    )


async def store_refresh_token(
    *,
    session_id: UUID,
    token_hash: str,
    operation_id: UUID,
    replacement: str,
    ttl_seconds: int,
) -> None:
    redis = get_runtime_redis()
    if redis is None:
        raise _unavailable()
    fingerprint = _fingerprint(session_id, token_hash, operation_id)
    nonce = os.urandom(12)
    encrypted = AESGCM(_keys()[0]).encrypt(nonce, replacement.encode(), fingerprint.encode())
    try:
        stored = await redis.set(
            f"auth:web-refresh:v1:{fingerprint}",
            base64.urlsafe_b64encode(nonce + encrypted).decode("ascii"),
            ex=ttl_seconds,
        )
        if not stored:
            raise RuntimeError("Redis did not persist the recovery receipt")
    except Exception as exc:
        raise _unavailable() from exc


async def recover_refresh_token(
    *, session_id: UUID, token_hash: str, operation_id: UUID
) -> str | None:
    redis = get_runtime_redis()
    if redis is None:
        raise _unavailable()
    fingerprint = _fingerprint(session_id, token_hash, operation_id)
    try:
        encoded = await redis.get(f"auth:web-refresh:v1:{fingerprint}")
        if encoded is None:
            return None
        payload = base64.urlsafe_b64decode(encoded)
        return AESGCM(_keys()[0]).decrypt(payload[:12], payload[12:], fingerprint.encode()).decode()
    except Exception as exc:
        raise _unavailable() from exc
