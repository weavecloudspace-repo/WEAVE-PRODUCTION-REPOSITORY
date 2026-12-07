"""Database-backed catch-up ownership, suppression and retry-version checks."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.modules.academic_jobs.models import AcademicJob
from app.modules.bulk_imports.models import (
    ImportFileType,
    ImportJob,
    ImportJobStatus,
    ImportResourceType,
)
from app.modules.job_outcomes import service
from app.modules.job_outcomes.models import JobOutcomeReceipt
from app.modules.job_outcomes.schemas import OutcomeKey
from app.modules.subscriptions.subscription_enums import FeatureCode
from app.modules.tenant_admins.models import TenantAdmin, TenantAdminStatus
from app.tenant_management.models import (
    SubscriptionPlan,
    Tenant,
    TenantStatus,
    TenantVerificationStatus,
)

_TEST_NOW = datetime(2026, 12, 9, 12, 0, 0, 234567, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def allowed_and_stable_time(monkeypatch):
    class StableTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return _TEST_NOW.astimezone(tz)

    monkeypatch.setattr(service, "datetime", StableTime)
    monkeypatch.setattr(
        service.SubscriptionFeatureService,
        "check_feature",
        AsyncMock(return_value=SimpleNamespace(allowed=True)),
    )


async def _admin(db, tenant_id):
    actor = TenantAdmin(
        tenant_id=tenant_id,
        email=f"{uuid4()}@example.test",
        password_hash="unused test fixture",
        account_status=TenantAdminStatus.ACTIVE,
        is_verified=True,
    )
    db.add(actor)
    await db.flush()
    return actor


def _academic(actor, *, completed=_TEST_NOW, status="completed", skipped=0, tenant_id=None):
    return AcademicJob(
        tenant_id=tenant_id or actor.tenant_id,
        requested_by_id=actor.id,
        actor_id=actor.id,
        request_id=uuid4(),
        kind="result.transition",
        payload={"target_status": "submitted"},
        class_id=uuid4(),
        academic_session_id=uuid4(),
        academic_term_id=uuid4(),
        class_name="JSS1 A",
        session_name="2026/2027",
        term_name="First term",
        total=2,
        processed=0,
        skipped=skipped,
        status=status,
        finished_at=completed,
    )


def _import(actor, *, status=ImportJobStatus.COMPLETED, confirmed=True, recorded=True):
    return ImportJob(
        tenant_id=actor.tenant_id,
        created_by_admin_id=actor.id,
        resource_type=ImportResourceType.STUDENTS,
        file_type=ImportFileType.CSV,
        status=status,
        original_filename="test.csv",
        confirmed_fingerprint=uuid4().hex if confirmed else None,
        metadata_json={"outcome_actor_id": str(actor.id)} if recorded else {},
        completed_at=_TEST_NOW,
    )


@pytest.mark.asyncio
async def test_catchup_only_current_confirmed_and_owned_outcomes(db_session, tenant):
    actor = await _admin(db_session, tenant.id)
    other = await _admin(db_session, tenant.id)
    foreign_tenant = Tenant(
        school_name="Other tenant",
        slug=f"other-{uuid4()}",
        email=f"{uuid4()}@example.test",
        status=TenantStatus.ACTIVE,
        plan=SubscriptionPlan.FREE,
        verification_status=TenantVerificationStatus.ACTIVE,
        country="Nigeria",
        timezone="Africa/Lagos",
        language="en",
    )
    db_session.add(foreign_tenant)
    await db_session.flush()
    success = _academic(actor)
    failed = _academic(actor, status="failed", completed=_TEST_NOW - timedelta(minutes=5))
    imported = _import(actor)
    # Even if corrupt ownership metadata points to this actor on a different
    # tenant, the tenant boundary remains independent of the ownership condition.
    forbidden = _academic(actor, tenant_id=foreign_tenant.id)
    unconfirmed = _import(actor, confirmed=False)
    legacy = _import(actor, recorded=False)
    old = _academic(actor, completed=service._CUTOVER - timedelta(microseconds=1))
    cleared = _academic(actor)
    cleared.history_cleared_at = _TEST_NOW
    db_session.add_all(
        [
            success,
            failed,
            imported,
            forbidden,
            unconfirmed,
            legacy,
            old,
            cleared,
            _academic(other),
            _import(other),
            _academic(actor, status="running", completed=None),
        ]
    )
    await db_session.flush()

    unseen = await service.list_unseen(db_session, actor)
    assert unseen.total == 3
    assert unseen.items[0].job_id == failed.id
    assert {item.job_id for item in unseen.items} == {failed.id, success.id, imported.id}
    assert next(row for row in unseen.items if row.job_id == imported.id).job.kind == "import"

    wrong = [
        OutcomeKey(source="academic", job_id=forbidden.id, finished_at=_TEST_NOW),
        OutcomeKey(source="import", job_id=unconfirmed.id, finished_at=_TEST_NOW),
        OutcomeKey(source="import", job_id=legacy.id, finished_at=_TEST_NOW),
    ]
    assert await service.acknowledge(db_session, actor, wrong) == 0
    assert await service.acknowledge(db_session, other, unseen.items) == 0


@pytest.mark.asyncio
async def test_seen_receipt_is_idempotent_and_retry_timestamp_is_a_new_outcome(db_session, tenant):
    actor = await _admin(db_session, tenant.id)
    retrying_admin = await _admin(db_session, tenant.id)
    old_time = _TEST_NOW - timedelta(seconds=3)
    report = _academic(actor, status="failed", completed=old_time)
    db_session.add(report)
    await db_session.flush()
    key = OutcomeKey(source="academic", job_id=report.id, finished_at=old_time)

    assert await service.acknowledge(db_session, actor, [key, key]) == 1
    assert await service.acknowledge(db_session, actor, [key]) == 1
    assert (
        await db_session.scalar(
            select(func.count())
            .select_from(JobOutcomeReceipt)
            .where(JobOutcomeReceipt.admin_id == actor.id)
        )
        == 1
    )
    assert (await service.list_unseen(db_session, actor)).total == 0

    report.actor_id = retrying_admin.id
    report.attempt = 2
    report.finished_at = _TEST_NOW
    report.status = "completed"
    await db_session.flush()
    assert await service.acknowledge(db_session, retrying_admin, [key]) == 0
    assert (await service.list_unseen(db_session, actor)).total == 0
    current = (await service.list_unseen(db_session, retrying_admin)).items[0]
    assert current.finished_at == _TEST_NOW
    assert await service.acknowledge(db_session, retrying_admin, [current]) == 1


@pytest.mark.asyncio
async def test_catchup_cap_and_entitlement_are_applied_before_return(
    db_session, tenant, monkeypatch
):
    actor = await _admin(db_session, tenant.id)
    db_session.add_all([_academic(actor) for _ in range(24)] + [_import(actor)])
    await db_session.flush()

    async def check(_db, _tenant, feature):
        return SimpleNamespace(allowed=feature == FeatureCode.BULK_ACADEMIC_OPERATIONS)

    monkeypatch.setattr(service.SubscriptionFeatureService, "check_feature", check)
    unseen = await service.list_unseen(db_session, actor)
    assert unseen.total == 24
    assert len(unseen.items) == 20
    assert {item.source for item in unseen.items} == {"academic"}
