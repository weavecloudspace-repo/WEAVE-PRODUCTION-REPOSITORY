"""Verify the cleanup migration against the real migrated test database."""

import pytest
from sqlalchemy import text


@pytest.mark.asyncio
async def test_native_academic_schema_retains_only_approved_index(test_engine, _create_test_tables):
    async with test_engine.connect() as db:
        for table in ("academic_cache_epochs", "academic_cache_pending"):
            assert (
                await db.scalar(text("SELECT to_regclass(:name)"), {"name": f"public.{table}"})
                is None
            )
        for function in ("weave_fence_academic_cache()", "weave_apply_academic_cache_epochs()"):
            assert (
                await db.scalar(
                    text("SELECT to_regprocedure(:name)"), {"name": f"public.{function}"}
                )
                is None
            )
        assert (
            await db.scalar(
                text("""
            SELECT count(*) FROM pg_trigger
            WHERE tgname IN (
                'weave_academic_cache_insert', 'weave_academic_cache_update',
                'weave_academic_cache_delete', 'weave_apply_academic_cache_epochs'
            )
        """)
            )
            == 0
        )
        assert (
            await db.scalar(
                text("SELECT to_regclass('public.ix_report_cards_class_period_status')")
            )
            is not None
        )


@pytest.mark.asyncio
async def test_native_changes_publish_only_after_real_commit(
    tma_committed_world, test_engine, monkeypatch
):
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.core.cache.events import commit_with_cache_events
    from app.modules.academic_sync import delivery
    from app.modules.academic_sync.generations import generation_key
    from app.modules.student_academics.models import TeacherAssignment

    world = tma_committed_world
    assignment_id = world.teaching[0].id
    previous_teacher = world.teaching[0].teacher_membership_id
    next_teacher = world.teachers[1].id
    tenant_id = world.admin.tenant_id
    class_id = world.teaching[0].class_id
    observed = []

    async def invalidate(keys):
        assert generation_key(tenant_id, f"results:class:{class_id}") in keys
        assert generation_key(tenant_id, "results") not in keys
        observed.append("invalidated")
        return True

    async def publish(changes, *, origin):
        async with AsyncSession(bind=test_engine) as reader:
            current = await reader.get(TeacherAssignment, assignment_id)
            assert current.teacher_membership_id == next_teacher
        assert {change.teacher_id for change in changes} == {previous_teacher, next_teacher}
        assert {change.tenant_id for change in changes} == {tenant_id}
        observed.append("published")

    monkeypatch.setattr(delivery, "invalidate_generations", invalidate)
    monkeypatch.setattr(delivery, "publish_academic_changes", publish)

    async with AsyncSession(bind=test_engine, expire_on_commit=False) as db:
        assignment = await db.get(TeacherAssignment, assignment_id)
        assignment.teacher_membership_id = next_teacher
        await db.flush()
        assert delivery.has_pending_academic_changes(db)
        await db.rollback()
        assert not delivery.has_pending_academic_changes(db)
        assert observed == []

        assignment = await db.get(TeacherAssignment, assignment_id)
        assignment.teacher_membership_id = next_teacher
        await commit_with_cache_events(db)
        assert observed == ["invalidated", "published"]
