from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from types import SimpleNamespace
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache.events import commit_with_cache_events
from app.core.exceptions import (
    BadRequestException,
    ConflictException,
    ForbiddenException,
    NotFoundException,
)
from app.modules.academic_sync.cache import cached_authorized_read
from app.modules.auth_identity.models import ActorType
from app.modules.classes.models import (
    AcademicLevel,
    AcademicLevelDepartment,
    ArmLabel,
    ClassRoom,
    Department,
)
from app.modules.media.models import MediaAsset
from app.modules.parents.models import Parent
from app.modules.report_cards.broadsheet_service import (
    TeacherBroadsheetService,
    _directory_passport_url,
    _sign_student_passports,
)
from app.modules.report_cards.cache import ReportReadinessCache
from app.modules.report_cards.comment_models import TeacherCommentSource
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.report_cards.models import (
    ReportCard,
    ReportCardStatus,
    ReportCardSubjectComponent,
    ReportCardSubjectLine,
)
from app.modules.report_cards.performance_service import calculate_report_performance
from app.modules.report_cards.principal_comment_policy import (
    refresh_principal_comment_for_performance,
    require_admin_template_for_performance,
)
from app.modules.report_cards.overview_batch import ReportOverviewBatch
from app.modules.report_cards.publication_guard import require_finalized_class_positions
from app.modules.report_cards.rank_reissue import PublicationRanks
from app.modules.report_cards.ranking_policy import _dense_rank
from app.modules.report_cards.repository import (
    ReportCardMetadata,
    ReportCardRepository,
    report_student_name,
)
from app.modules.report_cards.schemas import (
    AdminBroadsheetResponse,
    AdminBroadsheetRow,
    ReportCardBulkGenerateResponse,
    ReportCardClassOverviewResponse,
    ReportCardClassOverviewRow,
    ReportCardGenerateRequest,
    ReportCardPrincipalCommentUpdate,
    ReportCardResponse,
    ReportCardSubjectComponentResponse,
    ReportCardSubjectLineResponse,
)
from app.modules.student_academics.academic_lock import acquire_academic_lifecycle_lock
from app.modules.student_academics.curriculum_models import ClassTermDepartmentAssignment
from app.modules.student_academics.curriculum_service import CurriculumResolutionService
from app.modules.student_academics.models import AcademicResultStatus
from app.modules.student_academics.repository import StudentAcademicRepository
from app.modules.student_academics.write_guard import ensure_academic_write_window
from app.modules.students.models import Student
from app.modules.students.repository import (
    StudentEnrollmentRepository,
    StudentParentLinkRepository,
    StudentRepository,
)
from app.modules.subjects.repository import SubjectRepository
from app.modules.teachers.repository import TeacherRepository
from app.modules.report_cards.school_stamp import StampSnapshot, capture_stamp
from app.modules.tenant_admins.models import TenantAdmin
from app.modules.tma.academic_guard import TMAAcademicGuard


class _ReportCardLinesSnapshot(BaseModel):
    lines: list[ReportCardSubjectLineResponse]


BULK_REPORT_GENERATION_BATCH_SIZE = 50
PERCENT_QUANTUM = Decimal("0.01")


class ReportCardService:
    """Single authoritative report readiness, generation and revision policy."""

    @staticmethod
    async def _lock_academic_evidence(db: AsyncSession, tenant_id: uuid.UUID) -> None:
        """Hold the same guards as comment submissions until the report write commits."""
        await acquire_academic_lifecycle_lock(db, tenant_id=tenant_id)
        await TMAAcademicGuard.lock(db, tenant_id)

    @staticmethod
    async def mark_outdated_for_score_change(
        db: AsyncSession,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
        *,
        queue_readiness_invalidation: bool = True,
    ) -> None:
        """Update report evidence inside the transaction, not its Redis snapshot."""
        await ReportCommentService.invalidate_for_result_change(
            db,
            tenant_id=tenant_id,
            student_id=student_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
        )
        await ReportCardRepository.mark_outdated_for_student_period(
            db,
            tenant_id,
            student_id,
            academic_session_id,
            academic_term_id,
        )
        if queue_readiness_invalidation:
            ReportReadinessCache.defer_context_invalidation(
                db,
                tenant_id=tenant_id,
                student_id=student_id,
                academic_session_id=academic_session_id,
                academic_term_id=academic_term_id,
            )

    @staticmethod
    async def mark_outdated_for_placement_change(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
    ) -> None:
        """Central invalidation used when one student's placement context changes."""

        await ReportReadinessCache.invalidate_student_session(
            tenant_id=tenant_id,
            student_id=student_id,
            academic_session_id=academic_session_id,
        )
        await ReportCommentService.invalidate_for_placement_change(
            db,
            tenant_id=tenant_id,
            student_id=student_id,
            academic_session_id=academic_session_id,
        )
        cards = list(
            (
                await db.execute(
                    select(ReportCard).where(
                        ReportCard.tenant_id == tenant_id,
                        ReportCard.student_id == student_id,
                        ReportCard.academic_session_id == academic_session_id,
                        ReportCard.superseded_at.is_(None),
                    )
                )
            ).scalars()
        )
        for card in cards:
            card.is_outdated = True
            db.add(card)
        await db.flush()

    @staticmethod
    async def _expected_curriculum_subjects(
        db: AsyncSession,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> list:
        return await CurriculumResolutionService.resolve_student_curriculum(
            db,
            tenant_id=tenant_id,
            student_id=student_id,
            academic_term_id=academic_term_id,
        )

    @staticmethod
    async def _finalized_results_for_student(
        db: AsyncSession,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> list:
        results, _ = await StudentAcademicRepository.list_results(
            db=db,
            tenant_id=tenant_id,
            student_id=student_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
            finalized_only=True,
            limit=500,
        )
        return results

    @staticmethod
    async def _ready_results(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> tuple[list, list, list[str]]:
        expected = await ReportCardService._expected_curriculum_subjects(
            db,
            tenant_id,
            student_id,
            academic_term_id,
        )
        if not expected:
            raise BadRequestException("Expected curriculum could not be resolved for this student.")

        results = await ReportCardService._finalized_results_for_student(
            db,
            tenant_id,
            student_id,
            academic_session_id,
            academic_term_id,
        )
        by_curriculum_id = {item.curriculum_subject_id: item for item in results}
        missing_names: list[str] = []
        applicable: list = []
        for expected_item in expected:
            result = by_curriculum_id.get(expected_item.curriculum_subject_id)
            if result is None or result.status != AcademicResultStatus.LOCKED:
                subject = await SubjectRepository.get_subject_by_id(
                    db,
                    tenant_id,
                    expected_item.subject_id,
                )
                missing_names.append(subject.name if subject else str(expected_item.subject_id))
                continue
            applicable.append(result)

        if missing_names:
            raise BadRequestException(f"Missing locked scores for: {', '.join(missing_names)}")
        return expected, applicable, missing_names

    @staticmethod
    async def _teacher_name_for_result(
        db: AsyncSession,
        tenant_id: uuid.UUID,
        result,
    ) -> str | None:
        teacher = None
        if result.teacher_assignment_id is not None:
            assignment = await StudentAcademicRepository.get_teacher_assignment_by_id(
                db=db,
                tenant_id=tenant_id,
                assignment_id=result.teacher_assignment_id,
            )
            if assignment is not None:
                teacher = await TeacherRepository.get_teacher_by_id(
                    db=db,
                    tenant_id=tenant_id,
                    teacher_id=assignment.teacher_membership_id,
                )
        if teacher is None:
            teacher = await TeacherRepository.get_teacher_by_id(
                db=db,
                tenant_id=tenant_id,
                teacher_id=result.teacher_membership_id,
            )
        if teacher is None:
            return None
        return (
            " ".join(part for part in [teacher.first_name, teacher.last_name] if part).strip()
            or None
        )

    @staticmethod
    async def _placement_snapshot(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> dict[str, object | None]:
        enrollment = await StudentEnrollmentRepository.get_authoritative_for_session(
            db,
            tenant_id,
            student_id,
            academic_session_id,
        )
        if enrollment is None or enrollment.class_id is None:
            raise BadRequestException("Resolved class placement is required for report generation.")

        row = (
            await db.execute(
                select(ClassRoom, AcademicLevel, ArmLabel)
                .join(
                    AcademicLevel,
                    and_(
                        AcademicLevel.id == ClassRoom.academic_level_id,
                        AcademicLevel.tenant_id == tenant_id,
                    ),
                )
                .join(
                    ArmLabel,
                    and_(
                        ArmLabel.id == ClassRoom.arm_label_id,
                        ArmLabel.tenant_id == tenant_id,
                    ),
                )
                .where(
                    ClassRoom.tenant_id == tenant_id,
                    ClassRoom.id == enrollment.class_id,
                )
            )
        ).one_or_none()
        if row is None:
            raise BadRequestException("Current class placement is invalid.")
        classroom, level, arm = row

        department_row = (
            await db.execute(
                select(AcademicLevelDepartment.id, Department.name)
                .select_from(ClassTermDepartmentAssignment)
                .join(
                    AcademicLevelDepartment,
                    and_(
                        AcademicLevelDepartment.id
                        == ClassTermDepartmentAssignment.academic_level_department_id,
                        AcademicLevelDepartment.tenant_id == tenant_id,
                    ),
                )
                .join(
                    Department,
                    and_(
                        Department.id == AcademicLevelDepartment.department_id,
                        Department.tenant_id == tenant_id,
                    ),
                )
                .where(
                    ClassTermDepartmentAssignment.tenant_id == tenant_id,
                    ClassTermDepartmentAssignment.class_id == classroom.id,
                    ClassTermDepartmentAssignment.academic_term_id == academic_term_id,
                )
            )
        ).one_or_none()

        teacher_name = None
        if classroom.teacher_membership_id is not None:
            teacher = await TeacherRepository.get_teacher_by_id(
                db=db,
                tenant_id=tenant_id,
                teacher_id=classroom.teacher_membership_id,
            )
            if teacher is not None:
                teacher_name = (
                    " ".join(
                        part for part in [teacher.first_name, teacher.last_name] if part
                    ).strip()
                    or None
                )

        return {
            "enrollment_id": enrollment.id,
            "class_id": classroom.id,
            "academic_level_id": level.id,
            "academic_level_name": level.name,
            "class_name": level.name,
            "class_arm": arm.label,
            "academic_level_department_id": department_row[0] if department_row else None,
            "department_name": department_row[1] if department_row else None,
            "teacher_name": teacher_name,
        }

    @staticmethod
    async def _principal_comment(
        db: AsyncSession,
        *,
        actor: TenantAdmin,
        performance_percentage: Decimal,
        principal_comment: str | None,
        principal_template_id: uuid.UUID | None,
        apply_default: bool,
    ) -> tuple[str | None, uuid.UUID | None]:
        if principal_template_id is not None:
            template = await require_admin_template_for_performance(
                db,
                admin=actor,
                template_id=principal_template_id,
                performance_percentage=performance_percentage,
            )
            # A template source means the persisted wording is exactly the selected
            # template. Edited text is manual wording and must not keep template provenance.
            return template.text, template.id

        if apply_default:
            template = await ReportCommentService.principal_default_for_performance(
                db,
                admin=actor,
                performance_percentage=performance_percentage,
            )
            if template is not None:
                return template.text, template.id
        return principal_comment, None

    @staticmethod
    def _subject_percentage(result, components: Sequence[tuple[object, object]]) -> Decimal | None:
        possible = sum(
            (Decimal(str(getattr(component, "maximum_score", "0"))) for component, _ in components),
            Decimal("0"),
        )
        if possible <= 0:
            return None
        return ((Decimal(str(result.total_score)) / possible) * Decimal("100")).quantize(
            PERCENT_QUANTUM, rounding=ROUND_HALF_UP
        )

    @staticmethod
    async def _create_card_from_results(
        db: AsyncSession,
        *,
        actor: TenantAdmin,
        student: Student,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
        principal_comment: str | None,
        principal_template_id: uuid.UUID | None,
        apply_default_principal_template: bool,
        replaces: ReportCard | None = None,
        expected_class_id: uuid.UUID | None = None,
        preserve_replaced_principal_comment: bool = False,
    ) -> ReportCard:
        placement = await ReportCardService._placement_snapshot(
            db,
            tenant_id=actor.tenant_id,
            student_id=student.id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
        )
        if expected_class_id is not None and placement["class_id"] != expected_class_id:
            raise BadRequestException(
                "Student no longer belongs to the selected class for this session."
            )
        _, ready_results, _ = await ReportCardService._ready_results(
            db,
            tenant_id=actor.tenant_id,
            student_id=student.id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
        )

        component_scores = await StudentAcademicRepository.list_result_component_scores_batch(
            db,
            actor.tenant_id,
            ready_results,
        )
        performance = calculate_report_performance(ready_results, component_scores)
        if performance is None:
            raise BadRequestException(
                "Overall performance could not be calculated from the finalized assessment components."
            )

        (
            teacher_comment,
            teacher_source,
            teacher_source_id,
            override_reason,
            override_admin_id,
            override_at,
        ) = await ReportCommentService.effective_teacher_comment(
            db,
            tenant_id=actor.tenant_id,
            student_id=student.id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
        )
        if preserve_replaced_principal_comment and replaces is not None:
            (
                principal_text,
                principal_source_template_id,
            ) = await refresh_principal_comment_for_performance(
                db,
                admin=actor,
                saved_text=replaces.principal_comment,
                source_template_id=replaces.principal_comment_source_template_id,
                performance_percentage=performance.percentage,
            )
        else:
            (
                principal_text,
                principal_source_template_id,
            ) = await ReportCardService._principal_comment(
                db,
                actor=actor,
                performance_percentage=performance.percentage,
                principal_comment=principal_comment,
                principal_template_id=principal_template_id,
                apply_default=apply_default_principal_template,
            )

        version = await ReportCardRepository.next_version(
            db,
            actor.tenant_id,
            student.id,
            academic_session_id,
            academic_term_id,
        )
        if replaces is not None and replaces.status == ReportCardStatus.DRAFT:
            replaces.is_outdated = True
            replaces.superseded_at = datetime.now(timezone.utc)
            replaces.status = ReportCardStatus.ARCHIVED
            await ReportCardRepository.save(db, replaces)

        card = await ReportCardRepository.create(
            db,
            ReportCard(
                tenant_id=actor.tenant_id,
                student_id=student.id,
                class_id=placement["class_id"],
                academic_level_id=placement["academic_level_id"],
                academic_level_department_id=placement["academic_level_department_id"],
                academic_session_id=academic_session_id,
                academic_term_id=academic_term_id,
                academic_level_name_snapshot=placement["academic_level_name"],
                class_name_snapshot=placement["class_name"],
                class_arm_snapshot=placement["class_arm"],
                department_name_snapshot=placement["department_name"],
                teacher_name_snapshot=placement["teacher_name"],
                total_score=performance.earned_score,
                average_score=performance.percentage,
                class_teacher_comment=teacher_comment,
                teacher_comment_source=teacher_source.value,
                teacher_comment_source_id=teacher_source_id,
                teacher_comment_override_reason=override_reason,
                teacher_comment_override_admin_id=override_admin_id,
                teacher_comment_override_at=(
                    override_at if teacher_source == TeacherCommentSource.ADMIN_OVERRIDE else None
                ),
                principal_comment=principal_text,
                principal_comment_source_template_id=principal_source_template_id,
                version=version,
                replaces_report_card_id=replaces.id if replaces else None,
                is_outdated=False,
                status=ReportCardStatus.DRAFT,
                generated_by_actor_type=ActorType.TENANT_ADMIN.value,
                generated_by_actor_id=actor.id,
            ),
        )

        for result in ready_results:
            subject = await SubjectRepository.get_subject_by_id(
                db,
                actor.tenant_id,
                result.subject_id,
            )
            result_components = component_scores.get(result.id, [])
            if not result_components:
                raise BadRequestException(
                    f"Assessment components are missing for {subject.name if subject else 'subject'}."
                )
            for component, score in result_components:
                if score is None:
                    raise BadRequestException(
                        f"{component.name} is missing for {subject.name if subject else 'subject'}."
                    )

            grade = result.grade
            remark = result.remark
            if grade is None:
                subject_percentage = ReportCardService._subject_percentage(
                    result, result_components
                )
                if subject_percentage is not None:
                    scale = await StudentAcademicRepository.find_grade_for_score(
                        db=db,
                        tenant_id=actor.tenant_id,
                        score=subject_percentage,
                    )
                    if scale is not None:
                        grade = scale.grade
                        remark = remark or scale.remark

            line = await ReportCardRepository.create_line(
                db,
                ReportCardSubjectLine(
                    tenant_id=actor.tenant_id,
                    report_card_id=card.id,
                    student_subject_result_id=result.id,
                    subject_id=result.subject_id,
                    subject_name=subject.name if subject else "Unknown subject",
                    subject_code=subject.code if subject else None,
                    teacher_name=await ReportCardService._teacher_name_for_result(
                        db,
                        actor.tenant_id,
                        result,
                    ),
                    total_score=result.total_score,
                    grade=grade or "Pending",
                    remark=remark,
                ),
            )
            for component, score in result_components:
                assert score is not None  # All component scores were validated above.
                await ReportCardRepository.create_component(
                    db,
                    ReportCardSubjectComponent(
                        tenant_id=actor.tenant_id,
                        report_card_subject_line_id=line.id,
                        assessment_component_id=component.id,
                        name=component.name,
                        code=component.code,
                        position=component.position,
                        maximum_score=component.maximum_score,
                        score=score.score,
                    ),
                )
        return card

    @staticmethod
    async def _apply_class_positions(
        db: AsyncSession,
        tenant_id: uuid.UUID,
        class_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> None:
        cards = await ReportCardRepository.list_current_drafts_for_class_period(
            db,
            tenant_id,
            class_id,
            academic_session_id,
            academic_term_id,
        )
        ranks = _dense_rank([(card.student_id, card.average_score) for card in cards])
        for card in cards:
            if card.status != ReportCardStatus.DRAFT:
                continue
            card.position = ranks.get(card.student_id)
            card.position_out_of = len(cards)
        await db.flush()

    @staticmethod
    async def generate(
        db: AsyncSession,
        actor: TenantAdmin,
        payload: ReportCardGenerateRequest,
    ) -> ReportCardResponse | ReportCardBulkGenerateResponse:
        # Mounted alongside read-only routes, so this mutation owns its guard.
        await ensure_academic_write_window(db, tenant_id=actor.tenant_id)
        if payload.class_id is None:
            assert payload.student_id is not None
            return await ReportCardService.generate_for_student(
                db,
                actor,
                student_id=payload.student_id,
                academic_session_id=payload.academic_session_id,
                academic_term_id=payload.academic_term_id,
                principal_comment=payload.principal_comment,
                principal_template_id=payload.principal_template_id,
                apply_default_principal_template=payload.apply_default_principal_template,
            )

        # The legacy synchronous path publishes a coherent class snapshot in
        # one transaction. Large batches can instead use the background jobs.
        await ReportCardService._lock_academic_evidence(db, actor.tenant_id)
        student_ids = list(
            (
                await db.execute(
                    select(Student.id)
                    .where(
                        Student.tenant_id == actor.tenant_id,
                        Student.class_id == payload.class_id,
                        Student.is_archived.is_(False),
                    )
                    .order_by(Student.id.asc())
                )
            ).scalars()
        )
        generated_ids: list[uuid.UUID] = []
        skipped: list[dict] = []

        for start in range(0, len(student_ids), BULK_REPORT_GENERATION_BATCH_SIZE):
            batch = student_ids[start : start + BULK_REPORT_GENERATION_BATCH_SIZE]
            for student_id in batch:
                try:
                    async with db.begin_nested():
                        response = await ReportCardService.generate_for_student(
                            db,
                            actor,
                            student_id=student_id,
                            academic_session_id=payload.academic_session_id,
                            academic_term_id=payload.academic_term_id,
                            principal_comment=None,
                            principal_template_id=None,
                            apply_default_principal_template=payload.apply_default_principal_template,
                            commit=False,
                            apply_positions=False,
                            expected_class_id=payload.class_id,
                        )
                    # Only record success after the savepoint itself released.
                    # A failure during savepoint release must not leave a phantom ID
                    # in the response bookkeeping.
                    generated_ids.append(response.id)
                except BadRequestException as exc:
                    skipped.append({"student_id": str(student_id), "reason": str(exc)})

        await ReportCardService._apply_class_positions(
            db,
            actor.tenant_id,
            payload.class_id,
            payload.academic_session_id,
            payload.academic_term_id,
        )
        await commit_with_cache_events(db)
        generated = [
            await ReportCardService.get(db, actor, report_card_id)
            for report_card_id in generated_ids
        ]
        return ReportCardBulkGenerateResponse(generated=generated, skipped=skipped)

    @staticmethod
    async def generate_for_student(
        db: AsyncSession,
        actor: TenantAdmin,
        *,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
        principal_comment: str | None = None,
        principal_template_id: uuid.UUID | None = None,
        apply_default_principal_template: bool = False,
        commit: bool = True,
        apply_positions: bool = True,
        expected_class_id: uuid.UUID | None = None,
    ) -> ReportCardResponse:
        card, _ = await ReportCardService._prepare_student_draft(
            db,
            actor,
            student_id=student_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
            principal_comment=principal_comment,
            principal_template_id=principal_template_id,
            apply_default_principal_template=apply_default_principal_template,
            expected_class_id=expected_class_id,
        )
        if apply_positions and card.class_id is not None:
            await ReportCardService._apply_class_positions(
                db,
                actor.tenant_id,
                card.class_id,
                academic_session_id,
                academic_term_id,
            )
        if commit:
            await commit_with_cache_events(db)
        return await ReportCardService.get(db, actor, card.id)

    @staticmethod
    async def generate_or_refresh_for_student(
        db: AsyncSession,
        actor: TenantAdmin,
        *,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
        expected_class_id: uuid.UUID,
        apply_default_principal_template: bool = False,
    ) -> tuple[ReportCard, bool]:
        """Build one bulk draft inside the worker's savepoint; do not commit here."""
        return await ReportCardService._prepare_student_draft(
            db,
            actor,
            student_id=student_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
            apply_default_principal_template=apply_default_principal_template,
            expected_class_id=expected_class_id,
            refresh_outdated_draft=True,
        )

    @staticmethod
    async def _prepare_student_draft(
        db: AsyncSession,
        actor: TenantAdmin,
        *,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
        principal_comment: str | None = None,
        principal_template_id: uuid.UUID | None = None,
        apply_default_principal_template: bool = False,
        expected_class_id: uuid.UUID | None = None,
        refresh_outdated_draft: bool = False,
    ) -> tuple[ReportCard, bool]:
        await ReportCardService._lock_academic_evidence(db, actor.tenant_id)
        student = await StudentRepository.get_student_by_id(
            db=db,
            tenant_id=actor.tenant_id,
            student_id=student_id,
        )
        if student is None:
            raise NotFoundException("Student not found.")

        if expected_class_id is not None and (
            student.is_archived or student.class_id != expected_class_id
        ):
            raise BadRequestException("Student no longer matches this job scope.")

        existing_draft = await ReportCardRepository.get_current_draft(
            db,
            actor.tenant_id,
            student_id,
            academic_session_id,
            academic_term_id,
            lock=refresh_outdated_draft,
        )
        if existing_draft is not None:
            if not refresh_outdated_draft or not existing_draft.is_outdated:
                raise BadRequestException("A current report draft already exists for this student.")
            if existing_draft.class_id != expected_class_id:
                raise BadRequestException("The outdated draft is outside the selected class.")
            card = await ReportCardService._create_card_from_results(
                db,
                actor=actor,
                student=student,
                academic_session_id=academic_session_id,
                academic_term_id=academic_term_id,
                principal_comment=None,
                principal_template_id=None,
                apply_default_principal_template=False,
                replaces=existing_draft,
                expected_class_id=expected_class_id,
                preserve_replaced_principal_comment=True,
            )
            return card, True

        published = await ReportCardRepository.get_current_published(
            db,
            actor.tenant_id,
            student_id,
            academic_session_id,
            academic_term_id,
        )
        if published is not None and not published.is_outdated:
            raise BadRequestException("The current published report is still authoritative.")

        card = await ReportCardService._create_card_from_results(
            db,
            actor=actor,
            student=student,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
            principal_comment=principal_comment,
            principal_template_id=principal_template_id,
            apply_default_principal_template=apply_default_principal_template,
            replaces=published,
            expected_class_id=expected_class_id,
            preserve_replaced_principal_comment=(
                refresh_outdated_draft
                and published is not None
                and published.principal_comment is not None
            ),
        )
        return card, False

    @staticmethod
    async def regenerate(
        db: AsyncSession,
        actor: TenantAdmin,
        report_card_id: uuid.UUID,
    ) -> ReportCardResponse:
        await ReportCardService._lock_academic_evidence(db, actor.tenant_id)
        existing = await ReportCardRepository.get_by_id(
            db, actor.tenant_id, report_card_id, lock=True
        )
        if existing is None:
            raise NotFoundException("Report card not found.")
        if existing.superseded_at is not None:
            raise ConflictException(
                "This report version has been superseded. Open the latest report to continue.",
                payload={"conflict_code": "report_card_superseded"},
            )
        if existing.status == ReportCardStatus.ARCHIVED:
            raise BadRequestException("Archived report cards cannot be regenerated.")

        student = await StudentRepository.get_student_by_id(
            db=db,
            tenant_id=actor.tenant_id,
            student_id=existing.student_id,
        )
        if student is None:
            raise NotFoundException("Student not found.")

        current_draft = await ReportCardRepository.get_current_draft(
            db,
            actor.tenant_id,
            existing.student_id,
            existing.academic_session_id,
            existing.academic_term_id,
        )
        if current_draft is not None and current_draft.id != existing.id:
            raise ConflictException(
                "A replacement draft already exists. Open the existing draft to continue.",
                payload={"conflict_code": "report_card_revision_exists"},
            )

        card = await ReportCardService._create_card_from_results(
            db,
            actor=actor,
            student=student,
            academic_session_id=existing.academic_session_id,
            academic_term_id=existing.academic_term_id,
            principal_comment=None,
            principal_template_id=None,
            apply_default_principal_template=False,
            replaces=existing,
            preserve_replaced_principal_comment=True,
        )
        if card.class_id is not None:
            await ReportCardService._apply_class_positions(
                db,
                actor.tenant_id,
                card.class_id,
                card.academic_session_id,
                card.academic_term_id,
            )
        await commit_with_cache_events(db)
        return await ReportCardService.get(db, actor, card.id)

    @staticmethod
    async def update_principal_comment(
        db: AsyncSession,
        actor: TenantAdmin,
        report_card_id: uuid.UUID,
        payload: ReportCardPrincipalCommentUpdate,
    ) -> ReportCardResponse:
        card = await ReportCardRepository.get_by_id(db, actor.tenant_id, report_card_id, lock=True)
        if card is None:
            raise NotFoundException("Report card not found.")
        if card.superseded_at is not None:
            raise ConflictException(
                "This report version has been superseded. Open the latest report to continue.",
                payload={"conflict_code": "report_card_superseded"},
            )
        if card.status != ReportCardStatus.DRAFT:
            raise BadRequestException("Published report revisions are immutable.")

        principal_text, template_id = await ReportCardService._principal_comment(
            db,
            actor=actor,
            performance_percentage=card.average_score,
            principal_comment=payload.principal_comment,
            principal_template_id=payload.principal_template_id,
            apply_default=False,
        )
        card.principal_comment = principal_text
        card.principal_comment_source_template_id = template_id
        await ReportCardRepository.save(db, card)
        await commit_with_cache_events(db)
        return await ReportCardService.get(db, actor, card.id)

    @staticmethod
    async def class_overview(
        db: AsyncSession,
        actor: TenantAdmin,
        *,
        class_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
        search: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> ReportCardClassOverviewResponse:
        page_limit = max(1, min(limit, 100))
        page_offset = max(0, offset)
        students, total = await StudentRepository.list_for_tenant(
            db=db,
            tenant_id=actor.tenant_id,
            class_id=class_id,
            search=search,
            search_full_name=True,
            offset=page_offset,
            limit=page_limit,
        )

        rows = await ReportCardService._overview_rows(
            db,
            actor,
            students=[
                SimpleNamespace(
                    student_id=student.id,
                    first_name=student.first_name,
                    last_name=student.last_name,
                    admission_number=student.admission_number,
                )
                for student in students
            ],
            class_id=class_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
        )
        return ReportCardClassOverviewResponse(
            class_id=class_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
            expected_subject_count=max((row.expected_count for row in rows), default=0),
            items=rows,
            total=total,
            offset=page_offset,
            limit=page_limit,
        )

    @staticmethod
    async def admin_broadsheet(
        db: AsyncSession,
        actor: TenantAdmin,
        *,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
        class_id: uuid.UUID | None,
        academic_level_id: uuid.UUID | None,
        search: str | None,
        offset: int,
        limit: int,
        readiness_status: str | None = None,
    ) -> AdminBroadsheetResponse:
        await TeacherBroadsheetService._period(
            db,
            tenant_id=actor.tenant_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
        )
        roster_query = TeacherBroadsheetService._scope_students(
            tenant_id=actor.tenant_id,
            academic_session_id=academic_session_id,
            class_id=class_id,
        )
        if academic_level_id is not None:
            roster_query = roster_query.where(AcademicLevel.id == academic_level_id)
        if search and search.strip():

            def match(value):
                return or_(
                    func.concat_ws(" ", Student.first_name, Student.last_name).icontains(
                        value, autoescape=True
                    ),
                    Student.admission_number.icontains(value, autoescape=True),
                )

            roster_query = roster_query.where(*(match(part) for part in search.split()))
        roster = roster_query.subquery()
        roster_total = (await db.execute(select(func.count()).select_from(roster))).scalar_one()
        total = roster_total
        ordering = (roster.c.last_name, roster.c.first_name, roster.c.student_id)
        if readiness_status is None:
            page = (
                select(roster)
                .order_by(*ordering)
                .offset(offset)
                .limit(limit)
                .cte("admin_broadsheet_page")
            )
            roster_rows = (
                await db.execute(
                    select(page).order_by(page.c.last_name, page.c.first_name, page.c.student_id)
                )
            ).all()
            overview = None
        else:
            # Readiness uses academic and comment evidence, so filter the scoped
            # roster in batches before paging. Only page rows get portrait URLs.
            roster_rows = []
            overview = []
            total = 0
            batch_size = 200
            for start in range(0, roster_total, batch_size):
                batch = (
                    await db.execute(
                        select(roster).order_by(*ordering).offset(start).limit(batch_size)
                    )
                ).all()
                batch_overview = await ReportCardService._overview_rows(
                    db,
                    actor,
                    students=batch,
                    class_id=class_id,
                    academic_session_id=academic_session_id,
                    academic_term_id=academic_term_id,
                )
                for row, readiness in zip(batch, batch_overview, strict=True):
                    if readiness.report_readiness != readiness_status:
                        continue
                    if offset <= total < offset + limit:
                        roster_rows.append(row)
                        overview.append(readiness)
                    total += 1

        if not roster_rows:
            return AdminBroadsheetResponse(items=[], total=total)

        photos = {}
        needs_signature = []
        for row in roster_rows:
            url = _directory_passport_url(row.passport_photo_url)
            if url:
                photos[row.student_id] = url
            else:
                needs_signature.append(row.student_id)
        if needs_signature:
            assets = (
                await db.execute(
                    select(MediaAsset.owner_id, MediaAsset.object_key)
                    .where(
                        *TeacherBroadsheetService._current_passport_predicates(actor.tenant_id),
                        MediaAsset.owner_id.in_(needs_signature),
                    )
                    .distinct(MediaAsset.owner_id)
                    .order_by(
                        MediaAsset.owner_id, MediaAsset.created_at.desc(), MediaAsset.id.desc()
                    )
                )
            ).all()
            photos.update(
                await _sign_student_passports(
                    {asset.owner_id: asset.object_key for asset in assets}
                )
            )

        if overview is None:
            overview = await ReportCardService._overview_rows(
                db,
                actor,
                students=roster_rows,
                class_id=class_id,
                academic_session_id=academic_session_id,
                academic_term_id=academic_term_id,
            )
        return AdminBroadsheetResponse(
            items=[
                AdminBroadsheetRow(
                    **readiness.model_dump(),
                    class_id=row.class_id,
                    class_name=f"{row.level_name} {row.arm_label}".strip(),
                    passport_photo_url=photos.get(row.student_id),
                )
                for row, readiness in zip(roster_rows, overview, strict=True)
            ],
            total=total,
        )

    @staticmethod
    async def _overview_rows(
        db: AsyncSession,
        actor: TenantAdmin,
        *,
        students: Sequence,
        class_id: uuid.UUID | None,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> list[ReportCardClassOverviewRow]:
        student_ids = {student.student_id for student in students}
        roster_classes = {
            student.student_id: getattr(student, "class_id", None) for student in students
        }
        cards: list[ReportCard] = []
        if student_ids:
            cards = list(
                (
                    await db.execute(
                        select(ReportCard).where(
                            ReportCard.tenant_id == actor.tenant_id,
                            *((ReportCard.class_id == class_id,) if class_id else ()),
                            ReportCard.academic_session_id == academic_session_id,
                            ReportCard.academic_term_id == academic_term_id,
                            ReportCard.student_id.in_(student_ids),
                            ReportCard.superseded_at.is_(None),
                        )
                    )
                ).scalars()
            )

        cards_by_student: dict[uuid.UUID, ReportCard] = {}
        for card in cards:
            if class_id is None and roster_classes.get(card.student_id) != card.class_id:
                continue
            current = cards_by_student.get(card.student_id)
            if current is None or card.status == ReportCardStatus.DRAFT:
                cards_by_student[card.student_id] = card

        overview = await ReportOverviewBatch.resolve(
            db,
            actor,
            student_ids=student_ids,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
        )
        rows: list[ReportCardClassOverviewRow] = []
        for student in students:
            entry = overview[student.student_id]
            readiness = entry.result
            teacher_status = entry.teacher_status

            card = cards_by_student.get(student.student_id)
            results_status = "complete" if readiness.complete else "incomplete"
            ready = results_status == "complete" and teacher_status == "submitted_or_overridden"
            rows.append(
                ReportCardClassOverviewRow(
                    student_id=student.student_id,
                    student_name=(
                        " ".join(
                            part for part in [student.first_name, student.last_name] if part
                        ).strip()
                        or None
                    ),
                    admission_number=student.admission_number,
                    results_readiness=results_status,
                    submitted_count=readiness.locked_count,
                    expected_count=readiness.expected_count,
                    teacher_comment_status=teacher_status,
                    admin_commented=entry.admin_commented,
                    performance_percentage=readiness.performance_percentage,
                    principal_comment_status=(
                        "available" if entry.principal_available else "manual"
                    ),
                    report_readiness=(
                        "ready"
                        if ready
                        else "override_required"
                        if results_status == "complete"
                        else "waiting_for_results"
                    ),
                    report_card_id=card.id if card else None,
                    report_card_status=card.status.value if card else None,
                    report_card_version=card.version if card else None,
                    is_outdated=card.is_outdated if card else False,
                    missing_subject_names=list(readiness.missing_subject_names),
                )
            )

        return rows

    @staticmethod
    async def publish(
        db: AsyncSession,
        actor: TenantAdmin,
        report_card_id: uuid.UUID,
        *,
        stamp: StampSnapshot | None = None,
        rank_confirmation: str | None = None,
        defer_batch_ranking: bool = False,
        commit: bool = True,
    ) -> ReportCardResponse:
        await ReportCardService._lock_academic_evidence(db, actor.tenant_id)
        card = await ReportCardRepository.get_by_id(db, actor.tenant_id, report_card_id, lock=True)
        if card is None:
            raise NotFoundException("Report card not found.")
        if card.superseded_at is not None:
            raise ConflictException(
                "This report version has been superseded. Open the latest report to continue.",
                payload={"conflict_code": "report_card_superseded"},
            )
        if card.status != ReportCardStatus.DRAFT:
            raise BadRequestException("Only the current draft can be published.")
        if card.is_outdated:
            raise BadRequestException(
                "Outdated report cards must be regenerated before publication."
            )
        await require_finalized_class_positions(db, card)

        expected, ready_results, _ = await ReportCardService._ready_results(
            db,
            tenant_id=actor.tenant_id,
            student_id=card.student_id,
            academic_session_id=card.academic_session_id,
            academic_term_id=card.academic_term_id,
        )
        expected_ids = {item.curriculum_subject_id for item in expected}
        lines = await ReportCardRepository.list_lines(db, actor.tenant_id, card.id)
        line_curriculum_ids: set[uuid.UUID] = set()
        ready_by_id = {result.id: result for result in ready_results}
        for line in lines:
            result = ready_by_id.get(line.student_subject_result_id)
            if result is None or result.status != AcademicResultStatus.LOCKED:
                raise BadRequestException("Report source results must remain locked.")
            if result.total_score != line.total_score:
                raise BadRequestException("Report results changed; regenerate this draft.")
            line_curriculum_ids.add(result.curriculum_subject_id)
        if line_curriculum_ids != expected_ids:
            raise BadRequestException("Report curriculum changed; regenerate this draft.")

        component_scores = await StudentAcademicRepository.list_result_component_scores_batch(
            db,
            actor.tenant_id,
            ready_results,
        )
        performance = calculate_report_performance(ready_results, component_scores)
        if (
            performance is None
            or performance.earned_score != card.total_score
            or performance.percentage != card.average_score
        ):
            raise BadRequestException("Report performance changed; regenerate this draft.")

        (
            teacher_text,
            teacher_source,
            teacher_source_id,
            _,
            _,
            _,
        ) = await ReportCommentService.effective_teacher_comment(
            db,
            tenant_id=actor.tenant_id,
            student_id=card.student_id,
            academic_session_id=card.academic_session_id,
            academic_term_id=card.academic_term_id,
        )
        if (
            card.class_teacher_comment != teacher_text
            or card.teacher_comment_source != teacher_source.value
            or card.teacher_comment_source_id != teacher_source_id
        ):
            raise BadRequestException("Teacher comment changed; regenerate this draft.")

        previous = await ReportCardRepository.get_current_published(
            db,
            actor.tenant_id,
            card.student_id,
            card.academic_session_id,
            card.academic_term_id,
        )
        if card.class_id is None or (previous is not None and previous.class_id != card.class_id):
            raise BadRequestException("Resolve the report class before publishing this revision.")
        now = datetime.now(timezone.utc)
        if defer_batch_ranking:
            if commit:
                raise ValueError("Only an uncommitted bulk chunk can defer ranking.")
        else:
            ranks = PublicationRanks(
                await ReportCardRepository.list_current_cards_for_class_period(
                    db,
                    actor.tenant_id,
                    card.class_id,
                    card.academic_session_id,
                    card.academic_term_id,
                )
            )
            await ranks.reconcile(db, actor, card, now, confirmation=rank_confirmation)
        if previous is not None and previous.id != card.id:
            previous.is_outdated = True
            previous.superseded_at = now
            await ReportCardRepository.save(db, previous)
        if stamp is None:
            stamp = await capture_stamp(db, actor.tenant_id)
        card.school_stamp_asset_id = stamp.asset_id
        card.school_stamp_date = stamp.publication_date(now)
        card.status = ReportCardStatus.PUBLISHED
        card.published_at = now
        card.published_by = actor.id
        await ReportCardRepository.save(db, card)
        if commit:
            await commit_with_cache_events(db)
        return await ReportCardService.get(db, actor, card.id)

    @staticmethod
    async def _ensure_parent_can_view(
        db: AsyncSession,
        parent: Parent,
        student_id: uuid.UUID,
    ) -> None:
        link = await StudentParentLinkRepository.get_by_student_and_membership(
            db=db,
            tenant_id=parent.tenant_id,
            student_id=student_id,
            membership_id=parent.id,
        )
        if link is None:
            raise ForbiddenException("You cannot view report cards for this student.")

    @staticmethod
    async def _response(
        db: AsyncSession,
        card: ReportCard,
        *,
        authorized_reader: tuple[str, uuid.UUID] | None = None,
    ) -> ReportCardResponse:
        student = await StudentRepository.get_student_by_id(
            db,
            card.tenant_id,
            card.student_id,
        )
        session = await StudentAcademicRepository.get_academic_session_by_id(
            db,
            card.tenant_id,
            card.academic_session_id,
        )
        term = await StudentAcademicRepository.get_term_by_id(
            db,
            card.tenant_id,
            card.academic_term_id,
        )

        async def fetch_lines() -> _ReportCardLinesSnapshot:
            lines = await ReportCardRepository.list_lines(db, card.tenant_id, card.id)
            components = await ReportCardRepository.list_line_components_batch(
                db, card.tenant_id, [line.id for line in lines]
            )
            return _ReportCardLinesSnapshot(
                lines=ReportCardService._serialize_subject_lines(lines, components)
            )

        if authorized_reader is None:
            snapshot = await fetch_lines()
        else:
            role, actor_id = authorized_reader
            snapshot = await cached_authorized_read(
                db=db,
                tenant_id=card.tenant_id,
                domain="report_cards",
                actor_role=role,
                actor_id=actor_id,
                resource="generated-subject-lines",
                params={
                    "report_card_id": card.id,
                    "academic_session_id": card.academic_session_id,
                    "academic_term_id": card.academic_term_id,
                    "class_id": card.class_id,
                    "student_id": card.student_id,
                    "version": card.version,
                },
                ttl=300,
                response_model=_ReportCardLinesSnapshot,
                fetch=fetch_lines,
            )

        metadata = ReportCardMetadata(
            student_name=(
                report_student_name(student.first_name, student.last_name) if student else None
            ),
            admission_number=student.admission_number if student else None,
            student_passport_photo_url=student.passport_photo_url if student else None,
            academic_session_name=session.name if session else None,
            academic_term_name=term.name.value if term else None,
        )
        return ReportCardService._build_response(card, metadata, snapshot.lines)

    @staticmethod
    def _assemble_response(
        card: ReportCard,
        metadata: ReportCardMetadata,
        lines: list[ReportCardSubjectLine],
        components: dict[uuid.UUID, list[ReportCardSubjectComponent]],
    ) -> ReportCardResponse:
        """Serialize stored issuance snapshots without issuing database queries."""
        return ReportCardService._build_response(
            card, metadata, ReportCardService._serialize_subject_lines(lines, components)
        )

    @staticmethod
    def _serialize_subject_lines(
        lines: list[ReportCardSubjectLine],
        components: dict[uuid.UUID, list[ReportCardSubjectComponent]],
    ) -> list[ReportCardSubjectLineResponse]:
        return [
            ReportCardSubjectLineResponse(
                id=line.id,
                subject_id=line.subject_id,
                subject_name=line.subject_name,
                subject_code=line.subject_code,
                teacher_name=line.teacher_name,
                components=[
                    ReportCardSubjectComponentResponse.model_validate(item)
                    for item in components.get(line.id, [])
                ],
                total_score=line.total_score,
                grade=line.grade,
                remark=line.remark,
            )
            for line in lines
        ]

    @staticmethod
    def _build_response(
        card: ReportCard,
        metadata: ReportCardMetadata,
        response_lines: list[ReportCardSubjectLineResponse],
    ) -> ReportCardResponse:
        return ReportCardResponse(
            id=card.id,
            tenant_id=card.tenant_id,
            student_id=card.student_id,
            student_name=metadata.student_name,
            admission_number=metadata.admission_number,
            student_passport_photo_url=metadata.student_passport_photo_url,
            class_id=card.class_id,
            academic_level_id=card.academic_level_id,
            academic_level_department_id=card.academic_level_department_id,
            class_name=card.class_name_snapshot,
            class_arm=card.class_arm_snapshot,
            department_name=card.department_name_snapshot,
            class_teacher_name=card.teacher_name_snapshot,
            academic_session_id=card.academic_session_id,
            academic_session_name=metadata.academic_session_name,
            academic_term_id=card.academic_term_id,
            academic_term_name=metadata.academic_term_name,
            total_score=card.total_score,
            average_score=card.average_score,
            position=card.position,
            position_out_of=card.position_out_of,
            class_teacher_comment=card.class_teacher_comment,
            teacher_comment_source=card.teacher_comment_source,
            teacher_comment_source_id=card.teacher_comment_source_id,
            principal_comment=card.principal_comment,
            principal_comment_source_template_id=card.principal_comment_source_template_id,
            version=card.version,
            replaces_report_card_id=card.replaces_report_card_id,
            school_stamp_asset_id=card.school_stamp_asset_id,
            has_school_stamp=card.school_stamp_asset_id is not None,
            school_stamp_date=card.school_stamp_date,
            published_at=card.published_at,
            published_by=card.published_by,
            is_outdated=card.is_outdated,
            superseded_at=card.superseded_at,
            status=card.status,
            lines=response_lines,
            created_at=card.created_at,
            updated_at=card.updated_at,
        )

    @staticmethod
    async def get_viewable_card(
        db: AsyncSession,
        actor: TenantAdmin | Parent | Student,
        report_card_id: uuid.UUID,
    ) -> ReportCard:
        card = await ReportCardRepository.get_by_id(db, actor.tenant_id, report_card_id)
        if card is None:
            raise NotFoundException("Report card not found.")
        if isinstance(actor, Parent):
            await ReportCardService._ensure_parent_can_view(db, actor, card.student_id)
            if card.status != ReportCardStatus.PUBLISHED:
                raise NotFoundException("Report card not found.")
        if isinstance(actor, Student):
            if card.student_id != actor.id or card.status != ReportCardStatus.PUBLISHED:
                raise NotFoundException("Report card not found.")
        return card

    @staticmethod
    async def get(
        db: AsyncSession,
        actor: TenantAdmin | Parent | Student,
        report_card_id: uuid.UUID,
    ) -> ReportCardResponse:
        card = await ReportCardService.get_viewable_card(db, actor, report_card_id)
        return await ReportCardService._response(db, card)

    @staticmethod
    async def list_cards(
        db: AsyncSession,
        actor: TenantAdmin | Parent | Student,
        *,
        student_id: uuid.UUID | None = None,
        class_id: uuid.UUID | None = None,
        academic_session_id: uuid.UUID | None = None,
        academic_term_id: uuid.UUID | None = None,
        status: ReportCardStatus | None = None,
        is_outdated: bool | None = None,
        record_state: Literal["current", "outdated", "superseded"] | None = None,
        search: str | None = None,
        skip: int = 0,
        limit: int = 100,
    ) -> tuple[list[ReportCardResponse], int]:
        published_only = False
        if isinstance(actor, Parent):
            if student_id is None:
                raise BadRequestException("student_id is required.")
            await ReportCardService._ensure_parent_can_view(db, actor, student_id)
            published_only = True
        elif isinstance(actor, Student):
            student_id = actor.id
            published_only = True

        cards, total = await ReportCardRepository.list_cards(
            db,
            actor.tenant_id,
            skip=max(0, skip),
            limit=max(1, min(limit, 100)),
            student_id=student_id,
            class_id=class_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
            status=status,
            is_outdated=is_outdated,
            record_state=record_state,
            published_only=published_only,
            search=search,
        )
        if not cards:
            return [], total
        tenant_id = actor.tenant_id
        card_ids = {card.id for card in cards}
        metadata = await ReportCardRepository.get_listing_metadata(db, tenant_id, card_ids)
        lines = await ReportCardRepository.list_lines_batch(db, tenant_id, card_ids)
        components = await ReportCardRepository.list_line_components_batch(
            db, tenant_id, [line.id for card_lines in lines.values() for line in card_lines]
        )
        return [
            ReportCardService._assemble_response(
                card,
                metadata.get(card.id, ReportCardMetadata()),
                lines.get(card.id, []),
                components,
            )
            for card in cards
        ], total
