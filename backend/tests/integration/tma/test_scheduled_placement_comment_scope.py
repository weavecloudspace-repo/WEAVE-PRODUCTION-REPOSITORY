"""Deferred cross-level placement invalidates only old, open-term evidence."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.modules.report_cards.cache import ReportReadinessCache
from app.modules.report_cards.comment_models import StudentTermTeacherComment, TeacherCommentStatus
from app.modules.report_cards.models import ReportCard, ReportCardStatus
from app.modules.student_academics.models import (
    AcademicLifecycleAudit,
    AcademicTerm,
    AcademicTermName,
    AcademicTermStatus,
)
from app.modules.students.models import StudentEnrollment, StudentEnrollmentOutcome
from app.modules.students.scheduled_result_continuity import (
    PENDING_ACTION,
    ScheduledResultContinuityService,
)


@pytest.mark.asyncio
async def test_activation_reconciles_old_open_term_but_preserves_new_and_history(
    tma_world, monkeypatch
):
    w = tma_world
    student, old = await w.student()
    today = date.today()
    old.ended_on = today - timedelta(days=1)
    old.exit_outcome = StudentEnrollmentOutcome.LEVEL_REASSIGNED
    old.exit_reason = "Scheduled test reassignment"
    old.ended_by_admin_id = w.admin.id
    await w.db.flush()
    new = await w.add(
        StudentEnrollment(
            tenant_id=w.tenant.id,
            student_id=student.id,
            class_id=w.rooms[1].id,
            academic_level_id=w.level.id,
            academic_session_id=w.session.id,
            started_on=today,
            entry_outcome=StudentEnrollmentOutcome.LEVEL_REASSIGNED,
        )
    )
    historic = await w.add(
        AcademicTerm(
            tenant_id=w.tenant.id,
            academic_session_id=w.session.id,
            name=AcademicTermName.SECOND_TERM,
            status=AcademicTermStatus.CLOSED,
            opened_at=datetime.now(timezone.utc) - timedelta(days=40),
            closing_started_at=datetime.now(timezone.utc) - timedelta(days=31),
            closed_at=datetime.now(timezone.utc) - timedelta(days=30),
            opened_by_admin_id=w.admin.id,
            closed_by_admin_id=w.admin.id,
            is_current=False,
        )
    )

    async def comment(placement, term):
        return await w.add(
            StudentTermTeacherComment(
                tenant_id=w.tenant.id,
                student_id=student.id,
                student_enrollment_id=placement.id,
                class_id=placement.class_id,
                academic_session_id=w.session.id,
                academic_term_id=term.id,
                teacher_membership_id=w.teachers[0].id,
                average_snapshot=Decimal("75"),
                grade_snapshot="A",
                comment_text="Teacher academic evidence",
                status=TeacherCommentStatus.SUBMITTED,
                submitted_at=datetime.now(timezone.utc),
            )
        )

    async def card(term):
        return await w.add(
            ReportCard(
                tenant_id=w.tenant.id,
                student_id=student.id,
                class_id=old.class_id,
                academic_level_id=old.academic_level_id,
                academic_session_id=w.session.id,
                academic_term_id=term.id,
                total_score=Decimal("75"),
                average_score=Decimal("75"),
                class_teacher_comment="Stored report snapshot",
                status=ReportCardStatus.PUBLISHED,
                generated_by_actor_type="tenant_admin",
                generated_by_actor_id=w.admin.id,
                published_at=datetime.now(timezone.utc),
                published_by=w.admin.id,
            )
        )

    stale = await comment(old, w.term)
    fresh = await comment(new, w.term)
    historical = await comment(old, historic)
    outdated, preserved = await card(w.term), await card(historic)
    marker = await w.add(
        AcademicLifecycleAudit(
            tenant_id=w.tenant.id,
            entity_type="student_enrollment",
            entity_id=new.id,
            action=PENDING_ACTION,
            acting_admin_id=w.admin.id,
            reason="Test already-effective scheduled move",
            metadata_json={"academic_session_id": str(w.session.id)},
        )
    )

    async def no_redis(**_kwargs):
        pass

    monkeypatch.setattr(ReportReadinessCache, "invalidate_student_session", no_redis)
    await w.db.commit()
    assert await ScheduledResultContinuityService.activate_one(w.db, marker.id) == 0
    assert await ScheduledResultContinuityService.activate_one(w.db, marker.id) is None
    for evidence in (stale, fresh, historical, outdated, preserved):
        await w.db.refresh(evidence)
    assert stale.status == TeacherCommentStatus.NEEDS_REVIEW
    assert fresh.status == historical.status == TeacherCommentStatus.SUBMITTED
    assert outdated.is_outdated and not preserved.is_outdated
    assert (
        outdated.class_teacher_comment
        == preserved.class_teacher_comment
        == "Stored report snapshot"
    )
    assert outdated.status == preserved.status == ReportCardStatus.PUBLISHED
