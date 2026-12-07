"""Use the academic graph to exercise real SQL for teacher comment reads."""

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import event

from app.modules.report_cards.cache import ReportReadinessCache
from app.modules.report_cards.comment_models import (
    StudentTermTeacherComment,
    TeacherCommentOverride,
    TeacherCommentStatus,
)
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.report_cards.comment_summary_service import TeacherCommentSummaryService
from app.modules.student_academics.models import (
    AcademicResultStatus,
    AcademicTermStatus,
    GradingScale,
    StudentAssessmentScore,
    StudentSubjectResult,
)


@pytest.mark.parametrize("size", [2, 12])
@pytest.mark.asyncio
async def test_comment_reads_preserve_readiness_across_two_classes(
    tma_world, test_engine, monkeypatch, size
):
    w = tma_world
    teacher = w.teachers[0]
    for room in w.rooms:
        room.teacher_membership_id = teacher.id
    grade = await w.add(GradingScale(tenant_id=w.tenant.id, min_score=0, max_score=100, grade="A"))
    now = datetime.now(timezone.utc)
    first_comment = None
    for index in range(size):
        room = index % 2
        student, enrollment = await w.student(room)
        result = await w.add(
            StudentSubjectResult(
                tenant_id=w.tenant.id,
                student_id=student.id,
                class_id=w.rooms[room].id,
                subject_id=w.subject.id,
                teacher_membership_id=w.teachers[room].id,
                curriculum_subject_id=w.cs.id,
                teacher_assignment_id=w.teaching[room].id,
                student_enrollment_id=enrollment.id,
                academic_session_id=w.session.id,
                academic_term_id=w.term.id,
                assessment_scheme_id=w.scheme.id,
                grading_scale_id=grade.id,
                grade="A",
                total_score=Decimal("15"),
                status=AcademicResultStatus.LOCKED,
                recorded_by_actor_type="teacher",
                recorded_by_actor_id=w.teachers[room].id,
                submitted_at=now,
                submitted_by_actor_type="teacher",
                submitted_by_actor_id=w.teachers[room].id,
                approved_at=now,
                approved_by_admin_id=w.admin.id,
                locked_at=now,
                locked_by_admin_id=w.admin.id,
            )
        )
        await w.add(
            StudentAssessmentScore(
                tenant_id=w.tenant.id,
                student_subject_result_id=result.id,
                assessment_component_id=w.component.id,
                score=Decimal("15"),
            )
        )
        if index == 0:
            first_comment = await w.add(
                StudentTermTeacherComment(
                    tenant_id=w.tenant.id,
                    student_id=student.id,
                    student_enrollment_id=enrollment.id,
                    class_id=w.rooms[room].id,
                    academic_session_id=w.session.id,
                    academic_term_id=w.term.id,
                    teacher_membership_id=teacher.id,
                    average_snapshot=Decimal("75"),
                    grade_snapshot="A",
                    comment_text="Needs re-review after a score change.",
                    status=TeacherCommentStatus.SUBMITTED,
                    submitted_at=now,
                )
            )
    archived, _ = await w.student()
    archived.is_archived = True
    archived.archived_at = now
    archived.archive_reason = "Isolated readiness fixture"
    await w.db.flush()

    # Exercise cold/warm behavior through the existing cache boundary without a Redis service.
    cache = {}

    async def get_many(*, student_ids, **_scope):
        return {key: cache[key] for key in student_ids if key in cache}

    async def set_many(payloads, **_scope):
        cache.update(payloads)

    monkeypatch.setattr(ReportReadinessCache, "get_many", get_many)
    monkeypatch.setattr(ReportReadinessCache, "set_many", set_many)

    statements = []

    def count_queries(_conn, _cursor, sql, _params, _context, _executemany):
        statements.append(sql.lstrip().partition(" ")[0].upper())

    event.listen(test_engine.sync_engine, "before_cursor_execute", count_queries)
    try:
        cold = await TeacherCommentSummaryService.build(w.db, teacher=teacher)
        cold_count = statements.count("SELECT")
        assert cold.class_teacher_class_count == 2
        assert cold.students_requiring_comments == size - 1
        assert cold.needs_review_comments == 0
        assert first_comment.status == TeacherCommentStatus.SUBMITTED
        assert cold_count <= 18
        assert len(cache) == size

        await w.db.flush()
        statements.clear()
        warm = await TeacherCommentSummaryService.build(w.db, teacher=teacher)
        assert warm.model_dump() == cold.model_dump()
        assert statements == ["SELECT"] * 5

        statements.clear()
        roster = await ReportCommentService.list_teacher_students(
            w.db,
            teacher=teacher,
            class_id=w.rooms[0].id,
            academic_session_id=w.session.id,
            academic_term_id=w.term.id,
        )
        assert len(roster.items) == size // 2
        assert all(
            row.average == Decimal("75") and row.overall_grade is None for row in roster.items
        )
        assert statements == ["SELECT"] * 4

        # Simulate stale Redis repopulation after invalidation. It must not
        # invalidate a current submission.
        cache[first_comment.student_id]["performance_percentage"] = "74"
        corrected = await TeacherCommentSummaryService.build(w.db, teacher=teacher)
        assert corrected.model_dump() == cold.model_dump()
        assert first_comment.status == TeacherCommentStatus.SUBMITTED

        # A genuine stale submission still reconciles within the transaction.
        first_comment.average_snapshot = Decimal("73")
        await w.db.flush()
        reviewed = await TeacherCommentSummaryService.build(w.db, teacher=teacher)
        assert reviewed.needs_review_comments == 1
        assert first_comment.status == TeacherCommentStatus.NEEDS_REVIEW

        # The override applies to this placement only. Keep the underlying teacher
        # comment intact, so withdrawing it restores both actionable counts.
        override = await w.add(
            TeacherCommentOverride(
                tenant_id=w.tenant.id,
                student_id=first_comment.student_id,
                student_enrollment_id=first_comment.student_enrollment_id,
                class_id=w.rooms[0].id,
                academic_session_id=w.session.id,
                academic_term_id=w.term.id,
                admin_id=w.admin.id,
                comment_text="Admin's temporary override.",
                reason="Test override coverage",
            )
        )
        statements.clear()
        covered = await TeacherCommentSummaryService.build(w.db, teacher=teacher)
        assert covered.students_requiring_comments == size - 1
        assert covered.needs_review_comments == 0
        assert covered.submitted_comments == 0
        assert covered.comment_completion_percent == Decimal("0.00")
        assert statements == ["SELECT"] * 5
        for index, room in enumerate(w.rooms):
            statements.clear()
            scoped = await ReportCommentService.list_teacher_students(
                w.db,
                teacher=teacher,
                class_id=room.id,
                academic_session_id=w.session.id,
                academic_term_id=w.term.id,
            )
            assert sum(row.has_admin_override for row in scoped.items) == (index == 0)
            assert statements == ["SELECT"] * 4

        override.withdrawn_at = now
        override.withdrawn_by_admin_id = w.admin.id
        await w.db.flush()
        statements.clear()
        withdrawn = await TeacherCommentSummaryService.build(w.db, teacher=teacher)
        assert withdrawn.model_dump() == reviewed.model_dump()
        assert withdrawn.students_requiring_comments == size
        assert withdrawn.needs_review_comments == 1
        assert statements == ["SELECT"] * 5
        await w.db.refresh(first_comment)
        assert first_comment.status == TeacherCommentStatus.NEEDS_REVIEW
        assert first_comment.comment_text == "Needs re-review after a score change."

        # A closed term is not repairable using today's catalogue or grades.
        w.term.status = AcademicTermStatus.CLOSED
        w.term.is_current = False
        w.term.closing_started_at = w.term.closed_at = datetime.now(timezone.utc)
        w.term.closed_by_admin_id = w.admin.id
        first_comment.status = TeacherCommentStatus.SUBMITTED
        await w.db.flush()
        historical = await ReportCommentService.load_teacher_comment_states(
            w.db,
            teacher=teacher,
            class_ids={room.id for room in w.rooms},
            academic_session_id=w.session.id,
            academic_term_id=w.term.id,
        )
        assert any(state.stale_submission for state in historical)
        await w.db.refresh(first_comment)
        assert first_comment.status == TeacherCommentStatus.SUBMITTED

    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", count_queries)
