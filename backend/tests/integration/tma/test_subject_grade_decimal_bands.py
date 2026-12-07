"""PostgreSQL coverage for contiguous configured whole-mark grading bands."""

from decimal import Decimal

import pytest

from app.modules.student_academics.models import GradingScale
from app.modules.student_academics.repository import StudentAcademicRepository
from app.modules.student_academics.service import StudentAcademicService


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "lower_minimum,lower_maximum,higher_active,intervening,expected,ready",
    [
        ("0", "49", True, False, "Low", True),
        ("0", "48", True, False, None, False),
        ("0", "49", False, False, None, False),
        ("0", "49", True, True, "Fractional", False),
        ("0.01", "49", True, False, None, False),
    ],
)
async def test_decimal_subject_grade_lookup_and_readiness(
    tma_world, lower_minimum, lower_maximum, higher_active, intervening, expected, ready
):
    world = tma_world
    tenant_id = world.tenant.id
    await world.add(
        GradingScale(
            tenant_id=tenant_id,
            grade="Low",
            min_score=Decimal(lower_minimum),
            max_score=Decimal(lower_maximum),
            is_active=True,
        )
    )
    await world.add(
        GradingScale(
            tenant_id=tenant_id,
            grade="High",
            min_score=Decimal("50"),
            max_score=Decimal("100"),
            is_active=higher_active,
        )
    )
    if intervening:
        await world.add(
            GradingScale(
                tenant_id=tenant_id,
                grade="Fractional",
                min_score=Decimal("49.50"),
                max_score=Decimal("49.99"),
                is_active=True,
            )
        )

    lower = await StudentAcademicRepository.find_grade_for_score(
        world.db, tenant_id, Decimal(lower_maximum)
    )
    assert lower is not None and lower.grade == "Low"
    match = await StudentAcademicRepository.find_grade_for_score(
        world.db, tenant_id, Decimal("49.81")
    )
    assert (match.grade if match is not None else None) == expected
    boundary = await StudentAcademicRepository.find_grade_for_score(
        world.db, tenant_id, Decimal("50.00")
    )
    assert (boundary.grade if boundary is not None else None) == (
        "High" if higher_active else None
    )
    if intervening:
        assert (
            await StudentAcademicRepository.find_grade_for_score(
                world.db, tenant_id, Decimal("49.01")
            )
            is None
        )
    coverage = await StudentAcademicService.preview_grading_scale_readiness(world.db, tenant_id)
    assert coverage.is_ready is ready
    assert not coverage.overlaps
