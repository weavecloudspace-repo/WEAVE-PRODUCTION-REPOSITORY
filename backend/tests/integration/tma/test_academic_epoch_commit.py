"""Exercise the migrated PostgreSQL triggers, not mock cache rotation."""

import pytest
from sqlalchemy import text, update

from app.modules.academic_sync.epochs import read_epochs
from app.modules.academic_sync.events import collect_academic_changes
from app.modules.student_academics.models import TeacherAssignment


@pytest.mark.asyncio
async def test_bulk_dml_and_rollback_invalidate_only_affected_tenant(tma_world):
    w = tma_world
    tenant_id = w.admin.tenant_id
    scopes = ("results", "broadsheet", "report_cards")
    await w.db.execute(text("SET CONSTRAINTS weave_apply_academic_cache_epochs IMMEDIATE"))
    await w.db.execute(text("SET CONSTRAINTS weave_apply_academic_cache_epochs DEFERRED"))
    before = await read_epochs(w.db, tenant_id, scopes)
    assignment = w.teaching[0]
    previous_teacher = assignment.teacher_membership_id
    new_teacher = w.teachers[1].id
    class_id = assignment.class_id

    async with w.db.begin_nested() as savepoint:
        await w.db.execute(
            update(TeacherAssignment)
            .where(TeacherAssignment.id == assignment.id)
            .values(teacher_membership_id=new_teacher)
        )
        assert await read_epochs(w.db, tenant_id, scopes) == before
        await w.db.execute(text("SET CONSTRAINTS weave_apply_academic_cache_epochs IMMEDIATE"))
        results, broadsheet, report_cards = await read_epochs(w.db, tenant_id, scopes)
        assert results != before[0] and broadsheet != before[1]
        assert report_cards == before[2]
        changes = await collect_academic_changes(w.db)
        assert any(c.class_id == class_id and c.teacher_id == previous_teacher for c in changes)
        assert any(c.class_id == class_id and c.teacher_id == new_teacher for c in changes)
        await savepoint.rollback()

    assert await read_epochs(w.db, tenant_id, scopes) == before
    assert not any(
        c.class_id == class_id and c.teacher_id == new_teacher
        for c in await collect_academic_changes(w.db)
    )


@pytest.mark.asyncio
async def test_commit_publishes_after_epoch_rotation_and_rollback_does_not_publish(
    test_engine, _create_test_tables, monkeypatch
):
    from uuid import uuid4

    from sqlalchemy import delete
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.academic_sync import events
    from app.modules.academic_sync.session import AcademicAsyncSession
    from app.modules.subjects.models import Subject
    from app.tenant_management.models import Tenant, TenantStatus, TenantVerificationStatus

    scope = ("results", "broadsheet", "readiness")
    suffix = uuid4().hex[:8]
    tenant_id = uuid4()
    tenant = Tenant(
        id=tenant_id,
        school_name=f"Cache test {suffix}",
        slug=f"cache-test-{suffix}",
        email=f"cache-{suffix}@example.com",
        status=TenantStatus.ACTIVE,
        verification_status=TenantVerificationStatus.ACTIVE,
    )
    observed = []

    async def publish(changes):
        async with AsyncSession(bind=test_engine) as reader:
            observed.append((changes, await read_epochs(reader, tenant_id, scope)))

    monkeypatch.setattr(events, "publish_academic_changes", publish)
    try:
        async with AcademicAsyncSession(bind=test_engine, expire_on_commit=False) as db:
            db.add(tenant)
            await db.commit()
            before = await read_epochs(db, tenant_id, scope)
            subject = Subject(
                tenant_id=tenant_id,
                name="Literature",
                normalized_name="literature",
                code="LIT",
                normalized_code="lit",
            )
            db.add(subject)
            await db.flush()
            assert await read_epochs(db, tenant_id, scope) == before
            await db.commit()
            assert len(observed) == 1
            assert all(generation != "initial" for generation in observed[0][1])
            assert {change.tenant_id for change in observed[0][0]} == {tenant_id}
            subject.name = "Other name"
            await db.flush()
            await db.rollback()
            await db.commit()
            assert len(observed) == 1
    finally:
        async with AsyncSession(bind=test_engine) as db:
            await db.execute(delete(Subject).where(Subject.tenant_id == tenant_id))
            await db.execute(delete(Tenant).where(Tenant.id == tenant_id))
            await db.commit()
