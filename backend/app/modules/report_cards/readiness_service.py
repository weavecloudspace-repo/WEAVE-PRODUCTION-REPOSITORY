"""Canonical report-result readiness derivation.

This module owns the expensive curriculum/result/component calculation shared by
admin readiness and class-teacher comment workflows. Redis caches only derived
read state; database rows remain authoritative.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache.redis import get_redis
from app.modules.academic_sync.epochs import read_epochs
from app.modules.report_cards.cache import ReportReadinessCache
from app.modules.report_cards.performance_service import resolve_report_performance
from app.modules.student_academics.curriculum_service import CurriculumResolutionService
from app.modules.student_academics.models import AcademicResultStatus
from app.modules.student_academics.repository import StudentAcademicRepository
from app.modules.subjects.repository import SubjectRepository


@dataclass(frozen=True, slots=True)
class StudentResultReadiness:
    expected_count: int
    locked_count: int
    missing_subject_names: tuple[str, ...]
    performance_percentage: Decimal | None

    @property
    def complete(self) -> bool:
        return self.expected_count > 0 and self.locked_count == self.expected_count

    @property
    def ready(self) -> bool:
        return self.complete and self.performance_percentage is not None


class ReportReadinessService:
    @staticmethod
    async def resolve_result_readiness(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
        use_cache: bool = True,
    ) -> StudentResultReadiness:
        context = {
            "tenant_id": tenant_id,
            "student_id": student_id,
            "academic_session_id": academic_session_id,
            "academic_term_id": academic_term_id,
        }
        cache_generation = {}
        if use_cache and get_redis() is not None:
            (generation,) = await read_epochs(db, tenant_id, ("readiness",))
            cache_generation["generation"] = generation
        if use_cache:
            cached = await ReportReadinessCache.get(**context, **cache_generation)
            if cached is not None:
                return ReportReadinessService.snapshot_from_cache(cached)

        snapshot = await ReportReadinessService._resolve_from_database(db, **context)
        if use_cache:
            await ReportReadinessService._cache_snapshot(snapshot, **context, **cache_generation)
        return snapshot

    @staticmethod
    async def _resolve_from_database(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> StudentResultReadiness:
        expected = await CurriculumResolutionService.resolve_student_curriculum(
            db,
            tenant_id=tenant_id,
            student_id=student_id,
            academic_term_id=academic_term_id,
        )
        if not expected:
            return StudentResultReadiness(
                expected_count=0,
                locked_count=0,
                missing_subject_names=(),
                performance_percentage=None,
            )

        results, _ = await StudentAcademicRepository.list_results(
            db=db,
            tenant_id=tenant_id,
            student_id=student_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
            finalized_only=True,
            limit=500,
        )
        by_curriculum = {item.curriculum_subject_id: item for item in results}
        locked_results = []
        missing_subject_names: list[str] = []
        for item in expected:
            result = by_curriculum.get(item.curriculum_subject_id)
            if result is None or result.status != AcademicResultStatus.LOCKED:
                subject = await SubjectRepository.get_subject_by_id(db, tenant_id, item.subject_id)
                missing_subject_names.append(subject.name if subject else str(item.subject_id))
                continue
            locked_results.append(result)

        percentage: Decimal | None = None
        if len(locked_results) == len(expected):
            performance = await resolve_report_performance(
                db,
                tenant_id=tenant_id,
                results=locked_results,
            )
            if performance is not None:
                percentage = performance.percentage

        return StudentResultReadiness(
            expected_count=len(expected),
            locked_count=len(locked_results),
            missing_subject_names=tuple(missing_subject_names),
            performance_percentage=percentage,
        )

    @staticmethod
    def snapshot_from_cache(cached: dict) -> StudentResultReadiness:
        percentage_raw = cached.get("performance_percentage")
        return StudentResultReadiness(
            expected_count=int(cached.get("expected_count") or 0),
            locked_count=int(cached.get("locked_count") or 0),
            missing_subject_names=tuple(cached.get("missing_subject_names") or []),
            performance_percentage=(
                Decimal(str(percentage_raw)) if percentage_raw is not None else None
            ),
        )

    @staticmethod
    def snapshot_payload(snapshot: StudentResultReadiness) -> dict:
        return {
            "expected_count": snapshot.expected_count,
            "locked_count": snapshot.locked_count,
            "missing_subject_names": list(snapshot.missing_subject_names),
            "performance_percentage": (
                str(snapshot.performance_percentage)
                if snapshot.performance_percentage is not None
                else None
            ),
        }

    @staticmethod
    async def _cache_snapshot(
        snapshot: StudentResultReadiness,
        *,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
        generation: str | None = None,
    ) -> None:
        await ReportReadinessCache.set(
            ReportReadinessService.snapshot_payload(snapshot),
            tenant_id=tenant_id,
            student_id=student_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
            **({"generation": generation} if generation is not None else {}),
        )
