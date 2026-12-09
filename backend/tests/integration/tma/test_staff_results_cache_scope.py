"""Verify academic read-cache scoping against PostgreSQL, including assignment expiry."""

from datetime import date, timedelta
from uuid import uuid4

import pytest

from app.modules.student_academics.result_read_cache import (
    ResultReadFilters,
    _has_current_cache_scope,
)
from app.modules.teachers.models import TeacherMembership


@pytest.mark.asyncio
async def test_staff_results_cache_accepts_only_current_valid_database_scope(tma_world):
    w = tma_world
    scope: ResultReadFilters = {
        "academic_session_id": w.session.id,
        "academic_term_id": w.term.id,
        "class_id": w.rooms[0].id,
    }
    assert await _has_current_cache_scope(w.db, w.admin, scope)
    invalid: ResultReadFilters = {**scope, "academic_session_id": uuid4()}
    assert not await _has_current_cache_scope(w.db, w.admin, invalid)
    invalid = {**scope, "class_id": uuid4()}
    assert not await _has_current_cache_scope(w.db, w.admin, invalid)

    assignment = w.teaching[0]
    teacher_scope: ResultReadFilters = {**scope, "teacher_assignment_id": assignment.id}
    assert await _has_current_cache_scope(w.db, w.teachers[0], teacher_scope)
    assert not await _has_current_cache_scope(w.db, w.teachers[1], teacher_scope)
    wrong_class: ResultReadFilters = {**teacher_scope, "class_id": w.rooms[1].id}
    assert not await _has_current_cache_scope(w.db, w.teachers[0], wrong_class)
    wrong_tenant = TeacherMembership(id=w.teachers[0].id, tenant_id=uuid4())
    assert not await _has_current_cache_scope(w.db, wrong_tenant, teacher_scope)

    today = date.today()
    assignment.effective_from = today - timedelta(days=3)
    assignment.effective_to = today - timedelta(days=1)
    await w.db.flush()
    assert not await _has_current_cache_scope(w.db, w.teachers[0], teacher_scope)
