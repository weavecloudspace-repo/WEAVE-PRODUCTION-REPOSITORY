"""Completed job history must not erase request IDs, outcomes or work in progress."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks, Response
from sqlalchemy import select

from app.modules.academic_jobs import router
from app.modules.academic_jobs.models import AcademicJob, AcademicJobItem
from app.modules.student_academics.models import StudentSubjectResult
from app.modules.students.models import Student
from tests.integration.tma.test_comment_authoritative_transactions import seed_locked
from tests.fixtures.tenants import tenant as tenant_fixture


@pytest.mark.asyncio
async def test_completed_history_is_cleared_per_tenant_and_category(
    db_session, tenant, monkeypatch
):
    other_tenant = await tenant_fixture.__wrapped__(db_session)
    actor = SimpleNamespace(id=uuid4(), tenant_id=tenant.id)
    other_actor = SimpleNamespace(id=uuid4(), tenant_id=other_tenant.id)
    monkeypatch.setattr(router.operations, "ensure_entitlement", AsyncMock())

    def seed(kind, status, owner=actor):
        job = AcademicJob(
            id=uuid4(),
            tenant_id=owner.tenant_id,
            actor_id=owner.id,
            requested_by_id=owner.id,
            request_id=uuid4(),
            kind=kind,
            status=status,
            payload={},
            class_id=uuid4(),
            academic_session_id=uuid4(),
            academic_term_id=uuid4(),
            class_name="JSS 1 A",
            session_name="2026/2027",
            term_name="Second term",
            total=1,
            processed=int(status == "completed"),
            retryable=status == "failed",
            finished_at=datetime.now(timezone.utc) if status == "completed" else None,
        )
        db_session.add(job)
        return job

    completed = seed("result.reopen", "completed")
    queued = seed("result.reopen", "queued")
    running = seed("result.reopen", "running")
    failed = seed("result.reopen", "failed")
    report = seed("report.generate", "completed")
    other = seed("result.reopen", "completed", other_actor)
    await db_session.flush()
    target_id = uuid4()
    original_request_id = completed.request_id
    db_session.add(AcademicJobItem(job_id=completed.id, target_id=target_id, status="processed"))
    await db_session.commit()

    first = await router.clear_completed_history(db_session, actor, "results", BackgroundTasks())
    second = await router.clear_completed_history(db_session, actor, "results", BackgroundTasks())
    assert (first.cleared, second.cleared) == (1, 0)

    async def jobs(owner, category, *, active=False):
        page = await router.list_jobs(
            db_session, owner, Response(), category, active, status_filter=None, offset=0, limit=25
        )
        assert page.total == len(page.items)
        return {row.id for row in page.items}

    assert await jobs(actor, "results") == {queued.id, running.id, failed.id}
    assert await jobs(actor, "results", active=True) == {queued.id, running.id}
    assert await jobs(actor, "reports") == {report.id}
    assert await jobs(other_actor, "results") == {other.id}
    detail = await router.get_job(completed.id, db_session, actor, Response(), offset=0, limit=25)
    assert [item.target_id for item in detail.outcomes] == [target_id]
    await db_session.refresh(completed)
    assert completed.request_id == original_request_id
    assert completed.history_cleared_at is not None


@pytest.mark.asyncio
async def test_scoped_outcome_labels_and_filtered_pages(tma_world, monkeypatch):
    w = tma_world
    student, _, _ = await seed_locked(w)
    student.first_name, student.last_name = "Ada", "Okafor"
    result = await w.db.scalar(
        select(StudentSubjectResult).where(StudentSubjectResult.student_id == student.id)
    )
    assert result is not None
    monkeypatch.setattr(router.operations, "ensure_entitlement", AsyncMock())

    job = await w.add(
        AcademicJob(
            tenant_id=w.tenant.id,
            actor_id=w.admin.id,
            requested_by_id=w.admin.id,
            request_id=uuid4(),
            kind="result.transition",
            status="completed",
            payload={},
            class_id=w.rooms[0].id,
            academic_session_id=w.session.id,
            academic_term_id=w.term.id,
            class_name="JSS 1 A",
            session_name="2026/2027",
            term_name="Second term",
            total=2,
            processed=1,
            skipped=1,
        )
    )
    await w.add(
        AcademicJobItem(
            job_id=job.id,
            target_id=result.id,
            status="skipped",
            reason="Every configured assessment component must be complete.",
        )
    )
    missing = uuid4()
    await w.add(AcademicJobItem(job_id=job.id, target_id=missing, status="processed"))

    skipped = await router.get_job(job.id, w.db, w.admin, Response(), 0, 1, "skipped")
    assert skipped.outcomes_total == 1
    assert skipped.outcomes[0].student_name == "Ada Okafor"
    assert skipped.outcomes[0].subject_name == w.subject.name
    assert skipped.outcomes[0].admission_number == student.admission_number
    successful = await router.get_job(job.id, w.db, w.admin, Response(), 0, 1, "processed")
    assert successful.outcomes_total == 1
    assert successful.outcomes[0].target_id == missing
    assert successful.outcomes[0].student_name is None

    foreign_tenant = await tenant_fixture.__wrapped__(w.db)
    foreign_student = await w.add(
        Student(
            tenant_id=foreign_tenant.id,
            admission_number="FOREIGN",
            first_name="Must not be exposed",
        )
    )
    report = await w.add(
        AcademicJob(
            tenant_id=w.tenant.id,
            actor_id=w.admin.id,
            requested_by_id=w.admin.id,
            request_id=uuid4(),
            kind="report.generate",
            status="completed",
            payload={},
            class_id=w.rooms[0].id,
            academic_session_id=w.session.id,
            academic_term_id=w.term.id,
            class_name="JSS 1 A",
            session_name="2026/2027",
            term_name="Second term",
            total=2,
            processed=2,
        )
    )
    for student_id in [student.id, foreign_student.id]:
        await w.add(AcademicJobItem(job_id=report.id, target_id=student_id, status="processed"))
    generated = await router.get_job(report.id, w.db, w.admin, Response(), 0, 25, "processed")
    outcomes = {item.target_id: item for item in generated.outcomes}
    assert outcomes[student.id].student_name == "Ada Okafor"
    assert outcomes[foreign_student.id].student_name is None
    assert outcomes[foreign_student.id].admission_number is None
