from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.modules.metrics.service import MetricsService
from app.modules.student_academics.models import AcademicResultStatus


@pytest.mark.asyncio
@pytest.mark.parametrize("second_maximum, expected_maximum", [(150, 100.0), (None, None)])
async def test_student_metric_uses_maxima_for_the_same_locked_results(
    second_maximum: int | None, expected_maximum: float | None
):
    def row(score, maximum, status):
        return SimpleNamespace(
            status=status,
            total_score=score,
            maximum_score=maximum,
            grade="A",
            session_name="2026/2027",
            term_name="first_term",
            subject_name="Science",
        )

    rows = [
        row(0, 50, AcademicResultStatus.LOCKED),
        row(80, second_maximum, AcademicResultStatus.LOCKED),
        row(20, 1000, AcademicResultStatus.DRAFT),
    ]
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(all=lambda: rows)))
    stats, _ = await MetricsService._student_result_metrics(
        db, tenant_id=uuid4(), student_id=uuid4()
    )
    assert stats["current_average"] == 40
    assert stats["current_average_maximum"] == expected_maximum
    db.execute.assert_awaited_once()
