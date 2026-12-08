"""Worker drafts use fresh readiness and preserve existing comment evidence."""

import uuid
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.modules.academic_jobs import teacher_comments, worker
from app.modules.academic_jobs.teacher_comments import TeacherCommentDraftScope
from app.modules.report_cards.comment_models import TeacherCommentStatus


@pytest.mark.asyncio
async def test_drafts_skip_existing_missing_and_unqualified_students(monkeypatch):
    actor = SimpleNamespace(tenant_id=uuid.uuid4(), id=uuid.uuid4())
    scope = TeacherCommentDraftScope(
        class_id=uuid.uuid4(), academic_session_id=uuid.uuid4(), academic_term_id=uuid.uuid4()
    )
    ready, existing, not_ready, unmatched, moved, collision = [uuid.uuid4() for _ in range(6)]
    valid_students = [ready, existing, not_ready, unmatched, collision]
    enrollments = {
        student_id: SimpleNamespace(id=uuid.uuid4(), class_id=scope.class_id)
        for student_id in valid_students
    }
    template = SimpleNamespace(
        id=uuid.uuid4(),
        minimum_score=Decimal("80"),
        maximum_score=Decimal("84"),
        is_default=True,
        text="Excellent progress.",
    )
    next_template = SimpleNamespace(
        id=uuid.uuid4(),
        minimum_score=Decimal("85"),
        maximum_score=Decimal("100"),
        is_default=True,
        text="Keep up the excellent work.",
    )
    academic = AsyncMock(
        return_value={
            ready: SimpleNamespace(complete=True, performance_percentage=Decimal("84.50")),
            not_ready: SimpleNamespace(complete=False, performance_percentage=None),
            unmatched: SimpleNamespace(complete=True, performance_percentage=Decimal("60")),
            collision: SimpleNamespace(complete=True, performance_percentage=Decimal("92")),
        }
    )
    db = SimpleNamespace(
        scalars=AsyncMock(
            side_effect=[valid_students, [existing], [], [template, next_template], [ready]]
        )
    )
    monkeypatch.setattr(teacher_comments, "ensure_academic_write_window", AsyncMock())
    monkeypatch.setattr(teacher_comments.TMAAcademicGuard, "lock", AsyncMock())
    monkeypatch.setattr(teacher_comments, "validate_scope", AsyncMock())
    monkeypatch.setattr(teacher_comments, "_enrollments", AsyncMock(return_value=enrollments))
    monkeypatch.setattr(teacher_comments, "resolve_result_readiness_batch", academic)

    outcomes = await teacher_comments.execute_batch(db, actor, scope, [*valid_students, moved])
    assert outcomes == {
        ready: None,
        existing: "A comment or admin override already exists.",
        not_ready: "All expected results must be finalized and locked.",
        unmatched: "No default teacher comment matches this performance.",
        moved: "The student no longer belongs to this class.",
        collision: "A comment already exists.",
    }
    assert academic.await_args.kwargs["use_cache"] is False
    assert academic.await_args.kwargs["student_ids"] == {ready, not_ready, unmatched, collision}
    insertion = db.scalars.await_args_list[-1].args[0].compile()
    assert "ON CONFLICT ON CONSTRAINT uq_student_term_teacher_comment_context DO NOTHING" in str(
        insertion
    )
    assert insertion.params["status_m0"] == TeacherCommentStatus.DRAFT
    assert insertion.params["status_m1"] == TeacherCommentStatus.DRAFT
    assert insertion.params["submitted_at_m0"] is None
    assert insertion.params["submitted_at_m1"] is None
    assert insertion.params["grade_snapshot_m0"] is None
    assert insertion.params["grade_snapshot_m1"] is None
    lower_row = 0 if insertion.params["average_snapshot_m0"] == Decimal("84.50") else 1
    assert insertion.params[f"source_template_id_m{lower_row}"] == template.id


@pytest.mark.asyncio
async def test_teacher_job_events_never_broadcast_to_admins(monkeypatch):
    by_admin = AsyncMock()
    by_teacher = AsyncMock()
    monkeypatch.setattr(worker, "publish_change", by_admin)
    monkeypatch.setattr(worker, "publish_teacher_change", by_teacher)
    tenant_id, job_id, teacher_id = [uuid.uuid4() for _ in range(3)]

    await worker._publish_job_change(tenant_id, job_id, teacher_id=teacher_id, status="completed")
    by_admin.assert_not_awaited()
    by_teacher.assert_awaited_once_with(tenant_id, teacher_id, job_id=job_id, status="completed")
