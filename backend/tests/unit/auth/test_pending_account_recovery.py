"""Defensive unit coverage for registration and email-authorized recovery."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from app.config.security import hash_auth_secret, hash_otp, verify_password
from app.core.exceptions import BadRequestException, NotFoundException, TooManyRequestsException
from app.modules.auth.login_service import AuthService
from app.modules.auth.models import AuthPurpose
from app.modules.auth.otp_service import OTPService
from app.modules.auth.schemas import RequestOTP, UpdatePassword, VerifyOTP
from app.modules.parents.models import ParentAccount, ParentAccountStatus
from app.modules.parents.service import ParentAccountService
from app.modules.teachers import registration_service as teacher
from app.tenant_management import registration_service as tenant_reg

EMAIL = "pending@example.com"


@pytest.mark.asyncio
async def test_pending_tenant_registration_preserves_existing_account(monkeypatch):
    tenant_id = uuid4()
    admin = SimpleNamespace(
        id=uuid4(),
        tenant_id=tenant_id,
        account_status=tenant_reg.TenantAdminStatus.PENDING,
        is_verified=False,
        is_active=True,
        password_hash="existing-hash",
    )
    tenant = SimpleNamespace(
        id=tenant_id,
        school_name="Sandbox School",
        is_deleted=False,
        verification_status=tenant_reg.TenantVerificationStatus.PENDING_VERIFICATION,
        feature_flags={"initial_plan_intent": "plus"},
    )
    db = AsyncMock()
    monkeypatch.setattr(tenant_reg.AccountEmailGuard, "ensure_not_superadmin_email", AsyncMock())
    monkeypatch.setattr(
        tenant_reg.TenantRepository, "get_by_school_name", AsyncMock(return_value=tenant)
    )
    monkeypatch.setattr(
        tenant_reg.TenantRepository,
        "get_by_email_including_deleted",
        AsyncMock(return_value=tenant),
    )
    monkeypatch.setattr(
        tenant_reg.TenantAdminRepository, "get_by_email", AsyncMock(return_value=admin)
    )
    monkeypatch.setattr(tenant_reg.TenantRepository, "save", AsyncMock())
    monkeypatch.setattr(tenant_reg.TenantAdminRepository, "save", AsyncMock())
    monkeypatch.setattr(OTPService, "generate_otp", AsyncMock())
    monkeypatch.setattr(tenant_reg.AuthIdentityService, "invalidate_after_commit", AsyncMock())

    result = await tenant_reg.TenantRegistrationService.register_tenant(
        db,
        SimpleNamespace(
            school_name=tenant.school_name,
            email=EMAIL,
            password=uuid4().hex,
            initial_plan_intent=None,
        ),
    )

    assert result["redirect_to"] == "/recover-account"
    assert result["created"] is False
    assert admin.password_hash == "existing-hash"
    assert tenant.feature_flags == {"initial_plan_intent": "plus"}
    tenant_reg.TenantRepository.save.assert_not_awaited()
    tenant_reg.TenantAdminRepository.save.assert_not_awaited()
    OTPService.generate_otp.assert_not_awaited()


@pytest.mark.asyncio
async def test_pending_teacher_registration_preserves_existing_credential(monkeypatch):
    account = SimpleNamespace(
        id=uuid4(),
        email=EMAIL,
        password_hash="existing-hash",
        account_status=teacher.TeacherAccountStatus.PENDING,
        is_active=True,
        is_verified=False,
    )
    monkeypatch.setattr(teacher.AccountEmailGuard, "ensure_not_superadmin_email", AsyncMock())
    monkeypatch.setattr(
        teacher.TeacherAccountRepository, "get_by_email", AsyncMock(return_value=account)
    )
    monkeypatch.setattr(
        teacher.AuthIdentityRepository, "get_by_identifier", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(teacher.TeacherAccountRepository, "save", AsyncMock())
    monkeypatch.setattr(teacher.AuthIdentityService, "invalidate_after_commit", AsyncMock())
    monkeypatch.setattr(OTPService, "generate_otp", AsyncMock())

    result = await teacher.TeacherRegistrationService.register_account(
        AsyncMock(), SimpleNamespace(email=EMAIL, password=uuid4().hex)
    )
    assert result["redirect_to"] == "/recover-account"
    assert account.password_hash == "existing-hash"
    teacher.TeacherAccountRepository.save.assert_not_awaited()
    OTPService.generate_otp.assert_not_awaited()


@pytest.mark.asyncio
async def test_pending_parent_registration_preserves_existing_credential(monkeypatch):
    from app.modules.parents import service as parent

    account = ParentAccount(
        id=uuid4(),
        email=EMAIL,
        password_hash="existing-hash",
        account_status=ParentAccountStatus.PENDING,
        is_active=True,
        is_verified=False,
    )
    monkeypatch.setattr(
        parent.AccountEmailGuard, "ensure_not_superadmin_email", AsyncMock(return_value=EMAIL)
    )
    monkeypatch.setattr(
        parent.AuthIdentityRepository,
        "get_by_identifier",
        AsyncMock(
            return_value=SimpleNamespace(
                actor_id=account.id, actor_type=parent.ActorType.PARENT_ACCOUNT
            )
        ),
    )
    monkeypatch.setattr(
        parent.ParentAccountRepository, "get_by_id", AsyncMock(return_value=account)
    )
    monkeypatch.setattr(parent.ParentAccountRepository, "save", AsyncMock())
    monkeypatch.setattr(OTPService, "generate_otp", AsyncMock())

    result = await ParentAccountService.register_account(
        AsyncMock(), SimpleNamespace(email=EMAIL, password=uuid4().hex)
    )
    assert result["created"] is False
    assert result["redirect_to"] == "/recover-account"
    assert account.password_hash == "existing-hash"
    parent.ParentAccountRepository.save.assert_not_awaited()
    OTPService.generate_otp.assert_not_awaited()


def pending_parent():
    return ParentAccount(
        id=uuid4(),
        email=EMAIL,
        password_hash="old-hash",
        is_active=True,
        is_verified=False,
        account_status=ParentAccountStatus.PENDING,
    )


@pytest.mark.asyncio
async def test_recovery_otp_does_not_activate_pending_account(monkeypatch):
    code = f"{uuid4().int % 1_000_000:06d}"
    account = pending_parent()
    db = AsyncMock()
    db.add = Mock()
    otp = SimpleNamespace(hashed_value=hash_otp(code), is_used=False)
    db.execute.return_value = SimpleNamespace(scalar_one_or_none=lambda: otp)
    monkeypatch.setattr(
        AuthService,
        "resolve_email_owner",
        AsyncMock(return_value=(account, SimpleNamespace(tenant_id=None))),
    )

    result = await OTPService.verify_otp(
        db, VerifyOTP(email=EMAIL, code=code, purpose="password_reset")
    )
    authorization = db.add.call_args.args[0]
    assert otp.is_used is True
    assert authorization.hashed_value == hash_auth_secret(result["reset_token"])
    assert not account.is_verified
    assert account.account_status == ParentAccountStatus.PENDING
    assert account.password_hash == "old-hash"
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_completed_recovery_activates_and_revokes_sessions(monkeypatch):
    from app.modules.auth.login_service import ParentAccountRepository

    account = pending_parent()
    token, password = uuid4().hex, uuid4().hex
    db = AsyncMock()
    record = SimpleNamespace(hashed_value=hash_auth_secret(token))
    db.execute.return_value = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [record]))
    monkeypatch.setattr(
        AuthService,
        "resolve_email_owner",
        AsyncMock(return_value=(account, SimpleNamespace(tenant_id=None))),
    )
    monkeypatch.setattr(ParentAccountRepository, "list_memberships", AsyncMock(return_value=[]))

    await AuthService.reset_password(
        db, UpdatePassword(email=EMAIL, reset_token=token, new_password=password)
    )

    assert account.account_status == ParentAccountStatus.ACTIVE
    assert account.is_verified
    assert verify_password(password, account.password_hash)
    assert "is_used" in str(db.execute.await_args_list[1].args[0])
    assert "revoked_at" in str(db.execute.await_args_list[2].args[0])
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_invalid_or_unavailable_authorization_leaves_pending_account_unchanged(monkeypatch):
    account = pending_parent()
    monkeypatch.setattr(
        AuthService,
        "resolve_email_owner",
        AsyncMock(return_value=(account, SimpleNamespace(tenant_id=None))),
    )
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))

    with pytest.raises(BadRequestException, match="invalid or expired"):
        await AuthService.reset_password(
            db,
            UpdatePassword(
                email=EMAIL,
                reset_token=uuid4().hex,
                new_password=uuid4().hex,
            ),
        )

    assert (
        "auth_sha256$"
        in db.execute.await_args.args[0]
        .compile()
        .params[
            next(
                key
                for key in db.execute.await_args.args[0].compile().params
                if "hashed_value" in key
            )
        ]
    )
    assert account.password_hash == "old-hash"
    assert account.account_status == ParentAccountStatus.PENDING
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_recovery_request_is_neutral_and_rate_limited_for_unknown_or_blocked_email(
    monkeypatch,
):
    from app.modules.auth import otp_service

    requested = RequestOTP(email=EMAIL, purpose=AuthPurpose.PASSWORD_RESET.value)
    db = AsyncMock()
    db.add = Mock()
    resolver = AsyncMock(side_effect=NotFoundException("Account not found."))
    monkeypatch.setattr(AuthService, "resolve_email_owner", resolver)
    limiter = Mock(return_value=(True, 0))
    monkeypatch.setattr(otp_service.OTPRateLimiter, "is_allowed", limiter)

    unknown = await OTPService.generate_otp(db, requested)
    account = pending_parent()
    account.account_status = ParentAccountStatus.LOCKED
    resolver.side_effect = None
    resolver.return_value = (account, SimpleNamespace(tenant_id=None))
    blocked = await OTPService.generate_otp(db, requested)
    assert blocked == unknown
    db.add.assert_not_called()
    db.commit.assert_not_awaited()

    limiter.return_value = (False, 30)
    resolver.reset_mock()
    with pytest.raises(TooManyRequestsException):
        await OTPService.generate_otp(db, requested)
    resolver.assert_not_awaited()
