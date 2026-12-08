from contextlib import nullcontext
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock
from uuid import uuid4

import pytest

from app.core.cache.events import (
    discard_cache_invalidation_events,
    flush_cache_invalidation_events,
)
from app.core.cache.manager import CacheManager
from app.core.exceptions import ConflictException
from app.modules.report_cards.cache import ReportReadinessCache
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.report_cards.readiness_service import ReportReadinessService
from app.modules.report_cards.repository import ReportCardRepository
from app.modules.report_cards.service import ReportCardService
from app.modules.student_academics.bulk_results_router import (
    AdminBulkReopenRequest,
    BulkResultLifecycleService,
)
from app.modules.student_academics.curriculum_service import CurriculumResolutionService
from app.modules.student_academics.models import AcademicResultStatus
from app.modules.student_academics.repository import StudentAcademicRepository
from app.modules.tma.academic_guard import TMAAcademicGuard


@pytest.mark.asyncio
async def test_readiness_cache_hit_preserves_zero_percent_without_database_resolution(
    monkeypatch,
) -> None:
    tenant_id = uuid4()
    student_id = uuid4()
    session_id = uuid4()
    term_id = uuid4()
    scale_id = uuid4()
    resolve_curriculum = AsyncMock()

    monkeypatch.setattr(
        ReportReadinessCache,
        "get",
        AsyncMock(
            return_value={
                "expected_count": 4,
                "locked_count": 4,
                "missing_subject_names": [],
                "performance_percentage": "0.00",
                "grading_scale_id": str(scale_id),
                "overall_grade": "F",
            }
        ),
    )
    monkeypatch.setattr(
        CurriculumResolutionService,
        "resolve_student_curriculum",
        resolve_curriculum,
    )

    snapshot = await ReportReadinessService.resolve_result_readiness(
        SimpleNamespace(),
        tenant_id=tenant_id,
        student_id=student_id,
        academic_session_id=session_id,
        academic_term_id=term_id,
    )

    assert snapshot.complete is True
    assert snapshot.performance_percentage == Decimal("0.00")
    assert snapshot.ready
    assert "overall_grade" not in ReportReadinessService.snapshot_payload(snapshot)
    resolve_curriculum.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("committed", [False, True])
async def test_score_change_invalidates_readiness_comments_and_report_versions(
    monkeypatch, committed
) -> None:
    tenant_id = uuid4()
    student_id = uuid4()
    session_id = uuid4()
    term_id = uuid4()
    invalidate_cache = AsyncMock(return_value=1)
    invalidate_comments = AsyncMock()
    mark_cards = AsyncMock()
    db = SimpleNamespace(sync_session=SimpleNamespace(info={}))

    monkeypatch.setattr(
        CacheManager,
        "delete_many",
        invalidate_cache,
    )
    monkeypatch.setattr(
        ReportCommentService,
        "invalidate_for_result_change",
        invalidate_comments,
    )
    monkeypatch.setattr(
        ReportCardRepository,
        "mark_outdated_for_student_period",
        mark_cards,
    )

    await ReportCardService.mark_outdated_for_score_change(
        db,
        tenant_id,
        student_id,
        session_id,
        term_id,
    )

    invalidate_cache.assert_not_awaited()
    if committed:
        assert await flush_cache_invalidation_events(db) == 1
        invalidate_cache.assert_awaited_once_with(
            [f"report-readiness:v2:{tenant_id}:{student_id}:{session_id}:{term_id}"]
        )
    else:
        discard_cache_invalidation_events(db)
        assert await flush_cache_invalidation_events(db) == 0
        invalidate_cache.assert_not_awaited()
    invalidate_comments.assert_awaited_once_with(
        ANY,
        tenant_id=tenant_id,
        student_id=student_id,
        academic_session_id=session_id,
        academic_term_id=term_id,
    )
    mark_cards.assert_awaited_once_with(
        ANY,
        tenant_id,
        student_id,
        session_id,
        term_id,
    )


@pytest.mark.asyncio
async def test_result_and_curriculum_readiness_invalidation_wait_for_commit(monkeypatch):
    db = SimpleNamespace(sync_session=SimpleNamespace(info={}))
    result = SimpleNamespace(
        tenant_id=uuid4(), student_id=uuid4(), academic_session_id=uuid4(), academic_term_id=uuid4()
    )
    keys = AsyncMock(return_value=1)
    patterns = AsyncMock(return_value=2)
    monkeypatch.setattr(CacheManager, "delete_many", keys)
    monkeypatch.setattr(CacheManager, "delete_pattern", patterns)

    ReportReadinessCache.defer_result_invalidation(db, result)
    ReportReadinessCache.defer_tenant_invalidation(db, result.tenant_id)
    keys.assert_not_awaited()
    patterns.assert_not_awaited()
    discard_cache_invalidation_events(db)
    assert await flush_cache_invalidation_events(db) == 0

    ReportReadinessCache.defer_result_invalidation(db, result)
    ReportReadinessCache.defer_result_invalidation(db, result)
    ReportReadinessCache.defer_tenant_invalidation(db, result.tenant_id)
    assert await flush_cache_invalidation_events(db) == 3
    keys.assert_awaited_once_with(
        [
            f"report-readiness:v2:{result.tenant_id}:{result.student_id}:"
            f"{result.academic_session_id}:{result.academic_term_id}"
        ]
    )
    patterns.assert_awaited_once_with(f"report-readiness:v2:{result.tenant_id}:*")


@pytest.mark.asyncio
@pytest.mark.parametrize("audit_fails", [False, True])
async def test_bulk_reopen_invalidates_only_successful_rows_after_commit(monkeypatch, audit_fails):
    tenant_id, student_id, session_id, term_id, class_id = (uuid4() for _ in range(5))
    actor = SimpleNamespace(id=uuid4(), tenant_id=tenant_id)
    result = SimpleNamespace(
        id=uuid4(),
        tenant_id=tenant_id,
        student_id=student_id,
        academic_session_id=session_id,
        academic_term_id=term_id,
        status=AcademicResultStatus.LOCKED,
    )
    delete_keys = AsyncMock(return_value=1)
    early_delete = AsyncMock()
    monkeypatch.setattr(CacheManager, "delete_many", delete_keys)
    monkeypatch.setattr(ReportReadinessCache, "invalidate_context", early_delete)
    monkeypatch.setattr(TMAAcademicGuard, "lock", AsyncMock())
    monkeypatch.setattr(BulkResultLifecycleService, "_validate_period", AsyncMock())
    monkeypatch.setattr(BulkResultLifecycleService, "_load_scope", AsyncMock(return_value=[result]))
    monkeypatch.setattr(ReportCommentService, "invalidate_for_result_change", AsyncMock())
    monkeypatch.setattr(ReportCardRepository, "mark_outdated_for_student_period", AsyncMock())
    monkeypatch.setattr(StudentAcademicRepository, "upsert_result", AsyncMock())
    monkeypatch.setattr(
        BulkResultLifecycleService,
        "_audit",
        AsyncMock(side_effect=ConflictException("Rejected") if audit_fails else None),
    )
    db = SimpleNamespace(
        sync_session=SimpleNamespace(info={}), begin_nested=nullcontext, commit=AsyncMock()
    )

    response = await BulkResultLifecycleService.admin_reopen(
        db,
        actor,
        AdminBulkReopenRequest(
            class_id=class_id,
            academic_session_id=session_id,
            academic_term_id=term_id,
            reason="Reopen a locked result",
            confirmation="BULK_REOPEN_RESULTS",
        ),
        commit=False,
    )

    early_delete.assert_not_awaited()
    delete_keys.assert_not_awaited()
    db.commit.assert_not_awaited()
    # The caller, not the service, owns this transaction.
    await db.commit()
    assert await flush_cache_invalidation_events(db) == (0 if audit_fails else 1)
    assert response.processed == (0 if audit_fails else 1)
    if audit_fails:
        delete_keys.assert_not_awaited()
    else:
        delete_keys.assert_awaited_once_with(
            [f"report-readiness:v2:{tenant_id}:{student_id}:{session_id}:{term_id}"]
        )
