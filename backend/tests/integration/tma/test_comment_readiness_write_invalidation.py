"""Check cache invalidation hooks on real academic writes."""

from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from app.core.cache.events import flush_cache_invalidation_events
from app.core.cache.manager import CacheManager
from app.modules.student_academics.bulk_results_router import (
    AdminBulkTransitionRequest,
    BulkResultLifecycleService,
)
from app.modules.student_academics.models import AcademicResultStatus, StudentSubjectResult
from app.modules.student_academics.schemas import (
    GradingScaleCreate,
    StudentSubjectResultStatusUpdate,
)
from app.modules.student_academics.service import StudentAcademicService


@pytest.mark.parametrize("bulk", [False, True])
@pytest.mark.asyncio
async def test_result_lock_and_active_grade_map_invalidate_only_after_commit(
    tma_world, monkeypatch, bulk
):
    w = tma_world
    delete_keys = AsyncMock(return_value=1)
    delete_pattern = AsyncMock(return_value=1)
    monkeypatch.setattr(CacheManager, "delete_many", delete_keys)
    monkeypatch.setattr(CacheManager, "delete_pattern", delete_pattern)

    scale = await StudentAcademicService.create_grading_scale(
        w.db, w.tenant.id, GradingScaleCreate(grade="A", min_score=0, max_score=100)
    )
    pattern = f"report-readiness:v1:{w.tenant.id}:*"
    assert all(call.args != (pattern,) for call in delete_pattern.await_args_list)
    await flush_cache_invalidation_events(w.db)
    assert sum(call.args == (pattern,) for call in delete_pattern.await_args_list) == 1

    student, enrollment = await w.student()
    now = datetime.now(timezone.utc)
    result = await w.add(
        StudentSubjectResult(
            tenant_id=w.tenant.id,
            student_id=student.id,
            class_id=w.rooms[0].id,
            subject_id=w.subject.id,
            teacher_membership_id=w.teachers[0].id,
            curriculum_subject_id=w.cs.id,
            teacher_assignment_id=w.teaching[0].id,
            student_enrollment_id=enrollment.id,
            academic_session_id=w.session.id,
            academic_term_id=w.term.id,
            assessment_scheme_id=w.scheme.id,
            grading_scale_id=scale.id,
            grade="A",
            total_score=Decimal("15"),
            status=AcademicResultStatus.APPROVED,
            recorded_by_actor_type="teacher",
            recorded_by_actor_id=w.teachers[0].id,
            submitted_at=now,
            submitted_by_actor_type="teacher",
            submitted_by_actor_id=w.teachers[0].id,
            approved_at=now,
            approved_by_admin_id=w.admin.id,
        )
    )
    if bulk:
        response = await BulkResultLifecycleService.admin_transition(
            w.db,
            w.admin,
            AdminBulkTransitionRequest(
                class_id=w.rooms[0].id,
                academic_session_id=w.session.id,
                academic_term_id=w.term.id,
                target_status="locked",
                confirmation="BULK_TRANSITION_RESULTS",
            ),
        )
        assert response.processed == 1, response.skipped
    else:
        await StudentAcademicService.update_result_status(
            w.db,
            w.admin,
            result.id,
            StudentSubjectResultStatusUpdate(status=AcademicResultStatus.LOCKED),
        )
    assert result.status == AcademicResultStatus.LOCKED
    key = f"report-readiness:v1:{w.tenant.id}:{student.id}:{w.session.id}:{w.term.id}"
    assert all(key not in call.args[0] for call in delete_keys.await_args_list)
    delete_keys.reset_mock()
    await flush_cache_invalidation_events(w.db)
    assert sum(key in call.args[0] for call in delete_keys.await_args_list) == 1
