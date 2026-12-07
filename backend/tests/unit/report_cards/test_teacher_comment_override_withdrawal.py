"""A withdrawn admin override never becomes the effective report comment."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.core.exceptions import ConflictException, NotFoundException
from app.modules.report_cards import comment_service
from app.modules.report_cards.comment_models import TeacherCommentSource
from app.modules.report_cards.comment_service import ReportCommentService

pytestmark = pytest.mark.asyncio


def setup_override(monkeypatch):
    admin = SimpleNamespace(id=uuid.uuid4(), tenant_id=uuid.uuid4())
    teacher_id = uuid.uuid4()
    enrollment = SimpleNamespace(id=uuid.uuid4())
    classroom = SimpleNamespace(id=uuid.uuid4(), teacher_membership_id=teacher_id)
    active = SimpleNamespace(
        id=uuid.uuid4(),
        student_id=uuid.uuid4(),
        academic_session_id=uuid.uuid4(),
        academic_term_id=uuid.uuid4(),
        withdrawn_at=None,
    )
    monkeypatch.setattr(comment_service, "acquire_academic_lifecycle_lock", AsyncMock())
    monkeypatch.setattr(
        ReportCommentService,
        "_current_comment_context",
        AsyncMock(return_value=(enrollment, classroom)),
    )
    mark_outdated = AsyncMock()
    monkeypatch.setattr(
        comment_service.ReportCardRepository, "mark_outdated_for_student_period", mark_outdated
    )
    return admin, active, mark_outdated


def scalar(value):
    return SimpleNamespace(scalar_one_or_none=Mock(return_value=value))


async def test_withdrawal_is_scoped_and_updates_without_deleting(monkeypatch):
    admin, active, mark_outdated = setup_override(monkeypatch)
    db = SimpleNamespace(
        execute=AsyncMock(side_effect=[scalar(active), scalar(active), None]), commit=AsyncMock()
    )

    await ReportCommentService.withdraw_override(db, admin=admin, override_id=active.id)

    statement = db.execute.await_args_list[-1].args[0].compile()
    assert str(statement).startswith("UPDATE")
    assert "withdrawn_at IS NULL" in str(statement)
    assert active.student_id in statement.params.values()
    assert admin.tenant_id in statement.params.values()
    assert statement.params["withdrawn_by_admin_id"] == admin.id
    mark_outdated.assert_awaited_once_with(
        db, admin.tenant_id, active.student_id, active.academic_session_id, active.academic_term_id
    )
    db.commit.assert_awaited_once()


async def test_stale_or_cross_tenant_id_cannot_withdraw_override(monkeypatch):
    admin, active, mark_outdated = setup_override(monkeypatch)
    other = SimpleNamespace(id=uuid.uuid4())
    db = SimpleNamespace(execute=AsyncMock(), commit=AsyncMock())
    db.execute.side_effect = [scalar(active), scalar(other), scalar(None)]
    with pytest.raises(ConflictException):
        await ReportCommentService.withdraw_override(db, admin=admin, override_id=active.id)
    with pytest.raises(NotFoundException):
        await ReportCommentService.withdraw_override(db, admin=admin, override_id=other.id)
    mark_outdated.assert_not_awaited()
    db.commit.assert_not_awaited()


async def test_unwithdrawn_query_falls_back_to_valid_teacher_submission(monkeypatch):
    admin, active, _ = setup_override(monkeypatch)
    comment = SimpleNamespace(
        id=uuid.uuid4(),
        comment_text="Teacher's own comment",
        average_snapshot=Decimal("65"),
        submitted_at=datetime.now(timezone.utc),
    )
    monkeypatch.setattr(
        ReportCommentService, "_academic_readiness", AsyncMock(return_value=(True, Decimal("65")))
    )
    db = SimpleNamespace(execute=AsyncMock(side_effect=[scalar(None), scalar(comment)]))

    response = await ReportCommentService.effective_teacher_comment(
        db,
        tenant_id=admin.tenant_id,
        student_id=active.student_id,
        academic_session_id=active.academic_session_id,
        academic_term_id=active.academic_term_id,
    )

    assert response[:3] == (
        comment.comment_text,
        TeacherCommentSource.TEACHER_SUBMISSION,
        comment.id,
    )
    assert "withdrawn_at IS NULL" in str(db.execute.await_args_list[0].args[0])
