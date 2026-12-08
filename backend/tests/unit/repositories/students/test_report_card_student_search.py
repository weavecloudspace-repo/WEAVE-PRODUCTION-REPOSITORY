from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.dialects.postgresql import dialect

from app.modules.students.repository import StudentRepository


@pytest.mark.asyncio
async def test_report_card_search_matches_full_names_and_ranks_exact_admissions():
    tenant_id, class_id = uuid4(), uuid4()
    db = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                SimpleNamespace(scalar_one=lambda: 1),
                SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: ["student"])),
            ]
        )
    )
    assert await StudentRepository.list_for_tenant(
        db,
        tenant_id,
        class_id=class_id,
        search="Amina  Bello",
        search_full_name=True,
        limit=10,
    ) == (["student"], 1)

    count_stmt, page_stmt = [
        call.args[0].compile(dialect=dialect()) for call in db.execute.await_args_list
    ]
    for statement in (count_stmt, page_stmt):
        sql = str(statement)
        assert "students.tenant_id =" in sql and "student_enrollments.class_id" in sql
        assert "students.is_archived IS false" in sql
        assert "concat_ws" in sql and "students.admission_number ILIKE" in sql
        assert {tenant_id, class_id, "Amina", "Bello"}.issubset(statement.params.values())
    assert "ORDER BY CASE WHEN (lower(public.students.admission_number)" in str(page_stmt)
    assert "amina bello" in page_stmt.params.values()
    assert 10 in page_stmt.params.values()
