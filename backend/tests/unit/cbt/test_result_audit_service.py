from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.cbt.enums import CBTResultIngestionOutcome
from app.modules.cbt.results.audit_service import (
    CBTResultIngestionAuditService,
    _exam_display_label,
)
from app.modules.cbt.results.models import CBTResultIngestionItem


def test_exam_display_label_uses_human_academic_context() -> None:
    assert (
        _exam_display_label(
            subject_name="Mathematics",
            component_name="Examination",
            level_name="SS2",
            term_name="first_term",
            exam_date=date(2026, 9, 8),
        )
        == "Mathematics · Examination · SS2 · First Term · 08 Sep 2026"
    )


@pytest.mark.asyncio
async def test_admin_batch_list_is_tenant_scoped() -> None:
    tenant_id = uuid4()
    db = AsyncMock()

    with patch(
        "app.modules.cbt.results.audit_service.CBTResultIngestionRepository.list_batches",
        new=AsyncMock(return_value=([], 0)),
    ) as list_batches:
        await CBTResultIngestionAuditService.list_batches_for_admin(
            db,
            tenant_id=tenant_id,
            filters={"source_exam_id": uuid4()},
        )

    assert list_batches.await_args.kwargs["tenant_id"] == tenant_id


@pytest.mark.asyncio
async def test_admin_filter_options_are_tenant_scoped() -> None:
    tenant_id = uuid4()
    db = AsyncMock()

    with patch.object(
        CBTResultIngestionAuditService,
        "_filter_options",
        new=AsyncMock(return_value=object()),
    ) as filter_options:
        await CBTResultIngestionAuditService.get_filter_options_for_admin(
            db,
            tenant_id=tenant_id,
        )

    assert filter_options.await_args.kwargs["tenant_id"] == tenant_id


@pytest.mark.asyncio
async def test_superadmin_filter_options_require_explicit_tenant_scope() -> None:
    tenant_id = uuid4()
    db = AsyncMock()

    with patch.object(
        CBTResultIngestionAuditService,
        "_filter_options",
        new=AsyncMock(return_value=object()),
    ) as filter_options:
        await CBTResultIngestionAuditService.get_filter_options_for_superadmin(
            db,
            tenant_id=tenant_id,
        )

    assert filter_options.await_args.kwargs["tenant_id"] == tenant_id


@pytest.mark.asyncio
async def test_admin_item_list_forces_requested_batch_scope() -> None:
    tenant_id = uuid4()
    batch_record_id = uuid4()
    db = AsyncMock()

    with (
        patch.object(
            CBTResultIngestionAuditService,
            "get_batch_for_admin",
            new=AsyncMock(return_value=object()),
        ),
        patch(
            "app.modules.cbt.results.audit_service.CBTResultIngestionRepository.list_items",
            new=AsyncMock(return_value=([], 0)),
        ) as list_items,
    ):
        await CBTResultIngestionAuditService.list_batch_items_for_admin(
            db,
            tenant_id=tenant_id,
            batch_record_id=batch_record_id,
            filters={"ingestion_batch_id": uuid4()},
        )

    assert list_items.await_args.kwargs["tenant_id"] == tenant_id
    assert list_items.await_args.kwargs["filters"]["ingestion_batch_id"] == batch_record_id


def test_audit_service_rejects_reversed_date_range() -> None:
    with pytest.raises(BadRequestException):
        CBTResultIngestionAuditService._validate_date_range(
            datetime(2026, 9, 9, tzinfo=timezone.utc),
            datetime(2026, 9, 8, tzinfo=timezone.utc),
        )


@pytest.mark.asyncio
async def test_admin_cannot_fetch_missing_or_cross_tenant_batch() -> None:
    db = AsyncMock()

    with patch(
        "app.modules.cbt.results.audit_service.CBTResultIngestionRepository.get_batch_by_id",
        new=AsyncMock(return_value=None),
    ):
        with pytest.raises(NotFoundException):
            await CBTResultIngestionAuditService.get_batch_for_admin(
                db,
                tenant_id=uuid4(),
                batch_record_id=uuid4(),
            )


@pytest.mark.asyncio
async def test_exam_search_is_bounded_deduplicated_and_scoped() -> None:
    tenant_id, session_id, level_id, subject_id = uuid4(), uuid4(), uuid4(), uuid4()
    result = Mock()
    result.all.return_value = [
        (uuid4(), "Accounts", "CA 1", "JSS 3", "first_term", date(2026, 9, 8)),
    ]
    db = AsyncMock()
    db.execute.return_value = result

    exams = await CBTResultIngestionAuditService.search_exams(
        db,
        tenant_id=tenant_id,
        academic_session_id=session_id,
        academic_level_id=level_id,
        curriculum_subject_id=subject_id,
        query="Accounts JSS",
    )

    assert len(exams) == 1
    assert exams[0].label == "Accounts · CA 1 · JSS 3 · First Term · 08 Sep 2026"
    statement = db.execute.await_args.args[0].compile(dialect=postgresql.dialect())
    assert "DISTINCT ON" in str(statement)
    assert " LIMIT " in str(statement).replace("\n", " ")
    assert {tenant_id, session_id, level_id, subject_id, 20, "accounts", "jss"} <= set(
        statement.params.values()
    )


@pytest.mark.asyncio
async def test_scoped_options_skip_exam_query_and_keep_subject_level_pairs() -> None:
    subject_id, jss3, ss1 = uuid4(), uuid4(), uuid4()
    empty = Mock()
    empty.all.return_value = []
    subjects = Mock()
    subjects.all.return_value = [
        (subject_id, "Accounts", jss3, "JSS 3"),
        (subject_id, "Accounts", ss1, "SS 1"),
    ]
    db = AsyncMock()
    db.execute.side_effect = [empty, empty, empty, empty, empty, subjects]

    with patch.object(CBTResultIngestionAuditService, "search_exams", new=AsyncMock()) as search:
        options = await CBTResultIngestionAuditService.get_filter_options_for_admin(
            db,
            tenant_id=uuid4(),
            include_exams=False,
        )

    search.assert_not_awaited()
    assert options.exams == []
    assert [option.academic_level_id for option in options.subject_levels] == [jss3, ss1]
    assert len(options.subjects) == 1


@pytest.mark.asyncio
async def test_audit_enriches_completed_rollbacks_without_changing_ingestion() -> None:
    tenant_id, batch_id = uuid4(), uuid4()
    original_time = datetime(2026, 9, 8, tzinfo=timezone.utc)
    rollback_time = datetime(2026, 9, 9, tzinfo=timezone.utc)

    def applied_item() -> CBTResultIngestionItem:
        return CBTResultIngestionItem(
            id=uuid4(),
            tenant_id=tenant_id,
            ingestion_batch_id=batch_id,
            submitted_student_id=uuid4(),
            incoming_score=Decimal("45"),
            resulting_score=Decimal("45"),
            outcome=CBTResultIngestionOutcome.APPLIED,
            processed_at=original_time,
            created_at=original_time,
            updated_at=original_time,
        )

    rolled_back, retained = applied_item(), applied_item()
    students = Mock()
    students.all.return_value = []
    rollbacks = Mock()
    rollbacks.all.return_value = [(rolled_back.id, rollback_time)]
    db = AsyncMock()
    db.execute.side_effect = [students, rollbacks]

    responses = await CBTResultIngestionAuditService._enrich_items(
        db, tenant_id=tenant_id, items=[rolled_back, retained]
    )

    assert responses[0].rolled_back_at == rollback_time
    assert responses[0].outcome == CBTResultIngestionOutcome.APPLIED
    assert responses[0].resulting_score == Decimal("45")
    assert rolled_back.outcome == CBTResultIngestionOutcome.APPLIED
    assert responses[1].rolled_back_at is None
    assert db.execute.await_count == 2

    statement = db.execute.await_args.args[0].compile(dialect=postgresql.dialect())
    sql = str(statement)
    assert "cbt_result_rollback_items.status" in sql
    assert "cbt_result_rollback_operations.source_batch_id" in sql
    assert "cbt_result_rollback_operations.cbt_server_id" in sql
    assert "cbt_result_rollback_items.student_id" in sql
    assert "cbt_result_rollback_items.tenant_id" in sql
    assert "completed" in statement.params.values()
    assert tenant_id in statement.params.values()
