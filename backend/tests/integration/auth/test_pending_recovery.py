"""Database-backed registration and recovery checks using disposable identities."""

import asyncio
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.security import verify_password
from app.core.exceptions import AccountNotVerifiedException, BadRequestException
from app.modules.auth import otp_service
from app.modules.auth.login_service import AuthService
from app.modules.auth.otp_service import OTPService
from app.modules.auth.schemas import LoginRequest, RequestOTP, UpdatePassword, VerifyOTP
from app.modules.parents.schemas import ParentAccountRegisterRequest
from app.modules.parents.service import ParentAccountService
from app.modules.teachers.registration_service import TeacherRegistrationService
from app.modules.teachers.schemas import TeacherAccountRegisterRequest
from app.tenant_management.registration_service import TenantRegistrationService
from app.tenant_management.schemas import TenantRegisterRequest


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["tenant_admin", "teacher", "parent"])
async def test_pending_recovery_is_atomic_and_single_use(
    role, _create_test_tables, test_engine, monkeypatch
):
    assert test_engine.url.host in ("127.0.0.1", "localhost")
    assert "test" in (test_engine.url.database or "").lower()
    email = f"recovery-{uuid4().hex}@example.com"
    password, replacement = (f"A9!{uuid4().hex}" for _ in range(2))
    delivered = []

    async def capture_mail(_to, _subject, body, *_args, **_kwargs):
        delivered.append(body)

    monkeypatch.setattr(otp_service, "send_email", capture_mail)
    monkeypatch.setattr(otp_service, "get_otp_email_html", lambda code, *_: code)

    async with AsyncSession(test_engine, expire_on_commit=False) as db:
        if role == "tenant_admin":
            payload = TenantRegisterRequest(
                school_name=f"Sandbox {uuid4().hex}", email=email, password=password
            )
            registration = await TenantRegistrationService.register_tenant(db, payload)
        elif role == "teacher":
            payload = TeacherAccountRegisterRequest(email=email, password=password)
            registration = await TeacherRegistrationService.register_account(db, payload)
        else:
            payload = ParentAccountRegisterRequest(email=email, password=password)
            registration = await ParentAccountService.register_account(db, payload)

        assert registration["created"] is True
        assert registration["redirect_to"] == "/verify-otp"
        assert len(delivered) == 1

        with pytest.raises(AccountNotVerifiedException):
            await AuthService.authenticate_actor(
                db, LoginRequest(identifier=email, password=password)
            )
        await OTPService.generate_otp(db, RequestOTP(email=email, purpose="password_reset"))
        assert len(delivered) == 2
        result = await OTPService.verify_otp(
            db, VerifyOTP(email=email, purpose="password_reset", code=delivered[-1])
        )
        account, _ = await AuthService.resolve_email_owner(db, email=email)
        assert not account.is_verified
        assert verify_password(password, account.password_hash)

    async def complete():
        async with AsyncSession(test_engine, expire_on_commit=False) as db:
            try:
                await AuthService.reset_password(
                    db,
                    UpdatePassword(
                        email=email, reset_token=result["reset_token"], new_password=replacement
                    ),
                )
            except BadRequestException:
                return False
            return True

    async with asyncio.timeout(10):
        outcomes = await asyncio.gather(complete(), complete())
    assert sorted(outcomes) == [False, True]

    async with AsyncSession(test_engine) as db:
        account, _ = await AuthService.resolve_email_owner(db, email=email)
        assert account.is_verified
        assert account.account_status.value == "active"
        assert verify_password(replacement, account.password_hash)
        assert not verify_password(password, account.password_hash)
        authenticated = await AuthService.authenticate_actor(
            db, LoginRequest(identifier=email, password=replacement)
        )
        assert authenticated.actor_id == account.id
