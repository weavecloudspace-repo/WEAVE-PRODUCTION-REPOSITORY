"""Authoritative performance-range comment and teacher-term workflow."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal
from typing import TypeVar

from sqlalchemy import ColumnElement, select, tuple_, update
from sqlalchemy.exc import MultipleResultsFound
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.core.exceptions import (
    BadRequestException,
    ConflictException,
    ForbiddenException,
    NotFoundException,
)
from app.modules.classes.models import ClassRoom
from app.modules.report_cards.cache import ReportReadinessCache
from app.modules.report_cards.comment_models import (
    CommentTemplate,
    CommentTemplateOwnerType,
    CommentTemplateStatus,
    StudentTermTeacherComment,
    TeacherCommentOverride,
    TeacherCommentSource,
    TeacherCommentStatus,
)
from app.modules.report_cards.comment_range_policy import (
    active_minima,
    matching_templates,
    template_score_match,
)
from app.modules.report_cards.comment_schemas import (
    CommentTemplateCreate,
    CommentTemplateResponse,
    CommentTemplateUpdate,
    TeacherCommentOverrideRequest,
    TeacherCommentOverrideResponse,
    TeacherCommentResponse,
    TeacherCommentWrite,
    TeacherStudentCommentListResponse,
    TeacherStudentCommentRow,
)
from app.modules.report_cards.models import ReportCard
from app.modules.report_cards.readiness_service import (
    ReportReadinessService,
    StudentResultReadiness,
)
from app.modules.report_cards.repository import ReportCardRepository
from app.modules.student_academics.academic_lock import acquire_academic_lifecycle_lock
from app.modules.student_academics.models import (
    AcademicSession,
    AcademicSessionStatus,
    AcademicTerm,
    AcademicTermStatus,
)
from app.modules.students.models import Student, StudentEnrollment
from app.modules.students.repository import StudentEnrollmentRepository
from app.modules.teachers.models import TeacherMembership
from app.modules.tenant_admins.models import TenantAdmin
from app.modules.tma.academic_guard import TMAAcademicGuard

_Template = TypeVar("_Template", CommentTemplate, CommentTemplateResponse)


@dataclass(frozen=True, slots=True)
class TeacherCommentReadState:
    enrollment: StudentEnrollment
    snapshot: StudentResultReadiness
    comment: StudentTermTeacherComment | None
    student: Student | None = None
    has_admin_override: bool = False

    @property
    def ready(self) -> bool:
        return self.snapshot.ready

    @property
    def stale_submission(self) -> bool:
        return (
            self.comment is not None
            and self.comment.status == TeacherCommentStatus.SUBMITTED
            and (
                not self.ready
                or self.snapshot.performance_percentage != self.comment.average_snapshot
            )
        )

    @property
    def status(self) -> str:
        if self.comment is not None:
            return self.comment.status.value
        return "ready_for_comment" if self.ready else "waiting_for_results"


class ReportCommentService:
    """Own comment readiness, range templates, authorship and audited overrides."""

    @staticmethod
    async def _is_current_class_teacher(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        teacher_membership_id: uuid.UUID,
        class_id: uuid.UUID | None = None,
    ) -> bool:
        filters = [
            ClassRoom.tenant_id == tenant_id,
            ClassRoom.teacher_membership_id == teacher_membership_id,
            ClassRoom.is_active.is_(True),
            ClassRoom.archived_at.is_(None),
        ]
        if class_id is not None:
            filters.append(ClassRoom.id == class_id)
        return (
            await db.execute(select(ClassRoom.id).where(*filters).limit(1))
        ).scalar_one_or_none() is not None

    @staticmethod
    async def _require_class_teacher_capability(
        db: AsyncSession,
        teacher: TeacherMembership,
        *,
        class_id: uuid.UUID | None = None,
    ) -> None:
        if not await ReportCommentService._is_current_class_teacher(
            db,
            tenant_id=teacher.tenant_id,
            teacher_membership_id=teacher.id,
            class_id=class_id,
        ):
            raise ForbiddenException(
                "Only a currently assigned class teacher can use teacher comments and templates."
            )

    @staticmethod
    def _owner_filters(
        owner_type: CommentTemplateOwnerType,
        owner_id: uuid.UUID,
    ) -> list:
        if owner_type == CommentTemplateOwnerType.TENANT_ADMIN:
            return [
                CommentTemplate.owner_type == owner_type,
                CommentTemplate.tenant_admin_id == owner_id,
                CommentTemplate.teacher_membership_id.is_(None),
            ]
        return [
            CommentTemplate.owner_type == owner_type,
            CommentTemplate.teacher_membership_id == owner_id,
            CommentTemplate.tenant_admin_id.is_(None),
        ]

    @staticmethod
    def _actor_owner(
        actor: TenantAdmin | TeacherMembership,
    ) -> tuple[CommentTemplateOwnerType, uuid.UUID]:
        if isinstance(actor, TenantAdmin):
            return CommentTemplateOwnerType.TENANT_ADMIN, actor.id
        return CommentTemplateOwnerType.TEACHER, actor.id

    @staticmethod
    def _template_response(template: CommentTemplate) -> CommentTemplateResponse:
        return CommentTemplateResponse.model_validate(template)

    @staticmethod
    async def list_templates(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        owner_type: CommentTemplateOwnerType,
        owner_id: uuid.UUID,
        include_archived: bool = False,
    ) -> list[CommentTemplateResponse]:
        filters = [
            CommentTemplate.tenant_id == tenant_id,
            *ReportCommentService._owner_filters(owner_type, owner_id),
        ]
        if not include_archived:
            filters.append(CommentTemplate.status != CommentTemplateStatus.ARCHIVED)
        templates = list(
            (
                await db.execute(
                    select(CommentTemplate)
                    .where(*filters)
                    .order_by(
                        CommentTemplate.minimum_score.desc(),
                        CommentTemplate.maximum_score.desc(),
                        CommentTemplate.is_default.desc(),
                        CommentTemplate.created_at.asc(),
                    )
                )
            ).scalars()
        )
        return [ReportCommentService._template_response(item) for item in templates]

    @staticmethod
    async def _owned_template(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        owner_type: CommentTemplateOwnerType,
        owner_id: uuid.UUID,
        template_id: uuid.UUID,
        lock: bool = False,
    ) -> CommentTemplate:
        query = select(CommentTemplate).where(
            CommentTemplate.tenant_id == tenant_id,
            CommentTemplate.id == template_id,
            *ReportCommentService._owner_filters(owner_type, owner_id),
        )
        if lock:
            query = query.with_for_update()
        template = (await db.execute(query)).scalar_one_or_none()
        if template is None:
            raise NotFoundException("Comment template not found.")
        return template

    @staticmethod
    async def _validate_non_overlapping_range(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        owner_type: CommentTemplateOwnerType,
        owner_id: uuid.UUID,
        minimum_score: Decimal,
        maximum_score: Decimal,
        excluding_template_id: uuid.UUID | None = None,
    ) -> None:
        """Reject inclusive overlap while allowing duplicate exact ranges.

        The Alembic trigger enforces the same rule under concurrent writes. This
        service validation exists to return a useful HTTP conflict before flush.
        """

        if minimum_score < 0 or maximum_score > 100 or minimum_score > maximum_score:
            raise BadRequestException("Comment score ranges must stay between 0 and 100.")

        query = (
            select(CommentTemplate)
            .where(
                CommentTemplate.tenant_id == tenant_id,
                CommentTemplate.status != CommentTemplateStatus.ARCHIVED,
                *ReportCommentService._owner_filters(owner_type, owner_id),
            )
            .with_for_update()
        )
        if excluding_template_id is not None:
            query = query.where(CommentTemplate.id != excluding_template_id)
        rows = list((await db.execute(query)).scalars())
        for row in rows:
            row_min = Decimal(row.minimum_score)
            row_max = Decimal(row.maximum_score)
            if row_min == minimum_score and row_max == maximum_score:
                continue
            if minimum_score <= row_max and maximum_score >= row_min:
                raise ConflictException(
                    f"Performance range {minimum_score}-{maximum_score}% overlaps "
                    f"the existing {row_min}-{row_max}% range."
                )

    @staticmethod
    async def _ensure_exact_range_default(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        owner_type: CommentTemplateOwnerType,
        owner_id: uuid.UUID,
        minimum_score: Decimal,
        maximum_score: Decimal,
        preferred_template_id: uuid.UUID | None = None,
    ) -> None:
        rows = list(
            (
                await db.execute(
                    select(CommentTemplate)
                    .where(
                        CommentTemplate.tenant_id == tenant_id,
                        CommentTemplate.status == CommentTemplateStatus.ACTIVE,
                        CommentTemplate.minimum_score == minimum_score,
                        CommentTemplate.maximum_score == maximum_score,
                        *ReportCommentService._owner_filters(owner_type, owner_id),
                    )
                    .order_by(CommentTemplate.created_at.asc(), CommentTemplate.id.asc())
                    .with_for_update()
                )
            ).scalars()
        )
        if not rows:
            return

        preferred = None
        if preferred_template_id is not None:
            preferred = next((row for row in rows if row.id == preferred_template_id), None)
        if preferred is None:
            preferred = next((row for row in rows if row.is_default), None) or rows[0]

        for row in rows:
            target = row.id == preferred.id
            if row.is_default != target:
                row.is_default = target
                db.add(row)

    @staticmethod
    async def create_template(
        db: AsyncSession,
        *,
        actor: TenantAdmin | TeacherMembership,
        payload: CommentTemplateCreate,
    ) -> CommentTemplateResponse:
        owner_type, owner_id = ReportCommentService._actor_owner(actor)
        if isinstance(actor, TeacherMembership):
            await ReportCommentService._require_class_teacher_capability(db, actor)

        minimum_score = Decimal(payload.minimum_score)
        maximum_score = Decimal(payload.maximum_score)
        await ReportCommentService._validate_non_overlapping_range(
            db,
            tenant_id=actor.tenant_id,
            owner_type=owner_type,
            owner_id=owner_id,
            minimum_score=minimum_score,
            maximum_score=maximum_score,
        )
        template = CommentTemplate(
            tenant_id=actor.tenant_id,
            text=payload.text,
            minimum_score=minimum_score,
            maximum_score=maximum_score,
            is_default=False,
            owner_type=owner_type,
            tenant_admin_id=actor.id if isinstance(actor, TenantAdmin) else None,
            teacher_membership_id=actor.id if isinstance(actor, TeacherMembership) else None,
        )
        db.add(template)
        await db.flush()
        await ReportCommentService._ensure_exact_range_default(
            db,
            tenant_id=actor.tenant_id,
            owner_type=owner_type,
            owner_id=owner_id,
            minimum_score=minimum_score,
            maximum_score=maximum_score,
            preferred_template_id=template.id if payload.is_default else None,
        )
        await db.commit()
        await db.refresh(template)
        return ReportCommentService._template_response(template)

    @staticmethod
    async def update_template(
        db: AsyncSession,
        *,
        actor: TenantAdmin | TeacherMembership,
        template_id: uuid.UUID,
        payload: CommentTemplateUpdate,
    ) -> CommentTemplateResponse:
        owner_type, owner_id = ReportCommentService._actor_owner(actor)
        if (
            isinstance(actor, TeacherMembership)
            and payload.status != CommentTemplateStatus.ARCHIVED
        ):
            await ReportCommentService._require_class_teacher_capability(db, actor)

        template = await ReportCommentService._owned_template(
            db,
            tenant_id=actor.tenant_id,
            owner_type=owner_type,
            owner_id=owner_id,
            template_id=template_id,
            lock=True,
        )
        if template.status == CommentTemplateStatus.ARCHIVED:
            raise BadRequestException("Archived templates are immutable.")

        old_min = Decimal(template.minimum_score)
        old_max = Decimal(template.maximum_score)
        old_default = bool(template.is_default)
        new_min = Decimal(payload.minimum_score) if payload.minimum_score is not None else old_min
        new_max = Decimal(payload.maximum_score) if payload.maximum_score is not None else old_max
        target_status = payload.status or template.status

        if target_status != CommentTemplateStatus.ARCHIVED:
            await ReportCommentService._validate_non_overlapping_range(
                db,
                tenant_id=actor.tenant_id,
                owner_type=owner_type,
                owner_id=owner_id,
                minimum_score=new_min,
                maximum_score=new_max,
                excluding_template_id=template.id,
            )
        if payload.is_default is True and target_status != CommentTemplateStatus.ACTIVE:
            raise ConflictException("Only an active comment can be the default for a range.")

        if payload.text is not None:
            template.text = payload.text
        template.minimum_score = new_min
        template.maximum_score = new_max
        template.status = target_status

        range_changed = old_min != new_min or old_max != new_max
        if target_status != CommentTemplateStatus.ACTIVE:
            template.is_default = False
        elif payload.is_default is True:
            template.is_default = True
        elif payload.is_default is False:
            template.is_default = False
        elif range_changed:
            template.is_default = False
        else:
            template.is_default = old_default

        db.add(template)
        await db.flush()

        if range_changed or target_status != CommentTemplateStatus.ACTIVE:
            await ReportCommentService._ensure_exact_range_default(
                db,
                tenant_id=actor.tenant_id,
                owner_type=owner_type,
                owner_id=owner_id,
                minimum_score=old_min,
                maximum_score=old_max,
            )
        if target_status == CommentTemplateStatus.ACTIVE:
            preferred = template.id if payload.is_default is True else None
            await ReportCommentService._ensure_exact_range_default(
                db,
                tenant_id=actor.tenant_id,
                owner_type=owner_type,
                owner_id=owner_id,
                minimum_score=new_min,
                maximum_score=new_max,
                preferred_template_id=preferred,
            )

        await db.commit()
        await db.refresh(template)
        return ReportCommentService._template_response(template)

    @staticmethod
    async def delete_template(
        db: AsyncSession,
        *,
        actor: TenantAdmin | TeacherMembership,
        template_id: uuid.UUID,
    ) -> None:
        owner_type, owner_id = ReportCommentService._actor_owner(actor)
        template = await ReportCommentService._owned_template(
            db,
            tenant_id=actor.tenant_id,
            owner_type=owner_type,
            owner_id=owner_id,
            template_id=template_id,
            lock=True,
        )
        teacher_ref = (
            await db.execute(
                select(StudentTermTeacherComment.id)
                .where(
                    StudentTermTeacherComment.tenant_id == actor.tenant_id,
                    StudentTermTeacherComment.source_template_id == template.id,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        report_ref = (
            await db.execute(
                select(ReportCard.id)
                .where(
                    ReportCard.tenant_id == actor.tenant_id,
                    ReportCard.principal_comment_source_template_id == template.id,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if teacher_ref is not None or report_ref is not None:
            raise ConflictException(
                "Referenced templates cannot be deleted; deactivate or archive the template instead."
            )

        minimum_score = Decimal(template.minimum_score)
        maximum_score = Decimal(template.maximum_score)
        was_active = template.status == CommentTemplateStatus.ACTIVE
        await db.delete(template)
        await db.flush()
        if was_active:
            await ReportCommentService._ensure_exact_range_default(
                db,
                tenant_id=actor.tenant_id,
                owner_type=owner_type,
                owner_id=owner_id,
                minimum_score=minimum_score,
                maximum_score=maximum_score,
            )
        await db.commit()

    @staticmethod
    async def templates_for_performance(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        owner_type: CommentTemplateOwnerType,
        owner_id: uuid.UUID,
        performance_percentage: Decimal,
    ) -> list[CommentTemplateResponse]:
        score = Decimal(performance_percentage)
        rows = list(
            (
                await db.execute(
                    select(CommentTemplate)
                    .where(
                        CommentTemplate.tenant_id == tenant_id,
                        CommentTemplate.status == CommentTemplateStatus.ACTIVE,
                        template_score_match(score),
                        *ReportCommentService._owner_filters(owner_type, owner_id),
                    )
                    .order_by(CommentTemplate.is_default.desc(), CommentTemplate.created_at.asc())
                )
            ).scalars()
        )
        if not rows:
            return []
        ranges = {(Decimal(row.minimum_score), Decimal(row.maximum_score)) for row in rows}
        if len(ranges) > 1:
            raise ConflictException(
                "Overlapping active performance comment ranges exist. Resolve the range configuration."
            )
        return [ReportCommentService._template_response(row) for row in rows]

    @staticmethod
    async def default_template_for_performance(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        owner_type: CommentTemplateOwnerType,
        owner_id: uuid.UUID,
        performance_percentage: Decimal,
    ) -> CommentTemplateResponse | None:
        matches = await ReportCommentService.templates_for_performance(
            db,
            tenant_id=tenant_id,
            owner_type=owner_type,
            owner_id=owner_id,
            performance_percentage=performance_percentage,
        )
        return ReportCommentService._require_single_default(matches)

    @staticmethod
    def _require_single_default(matches: list[_Template]) -> _Template | None:
        if not matches:
            return None
        defaults = [item for item in matches if item.is_default]
        if len(defaults) != 1:
            raise ConflictException(
                "Every active performance range must have exactly one default comment."
            )
        return defaults[0]

    @staticmethod
    async def _academic_readiness(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
        use_cache: bool = True,
    ) -> tuple[bool, Decimal | None]:
        snapshot = await ReportReadinessService.resolve_result_readiness(
            db,
            tenant_id=tenant_id,
            student_id=student_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
            use_cache=use_cache,
        )
        return snapshot.ready, snapshot.performance_percentage

    @staticmethod
    async def _current_comment_context(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
    ) -> tuple[StudentEnrollment, ClassRoom]:
        enrollment = await StudentEnrollmentRepository.get_authoritative_for_session(
            db,
            tenant_id,
            student_id,
            academic_session_id,
        )
        if enrollment is None or enrollment.class_id is None:
            raise BadRequestException("A resolved class placement is required.")
        classroom = (
            await db.execute(
                select(ClassRoom).where(
                    ClassRoom.tenant_id == tenant_id,
                    ClassRoom.id == enrollment.class_id,
                )
            )
        ).scalar_one_or_none()
        if classroom is None:
            raise NotFoundException("Student class not found.")
        return enrollment, classroom

    @staticmethod
    async def _active_teacher_template_for_performance(
        db: AsyncSession,
        *,
        teacher: TeacherMembership,
        template_id: uuid.UUID,
        performance_percentage: Decimal,
    ) -> CommentTemplate:
        template = await ReportCommentService._owned_template(
            db,
            tenant_id=teacher.tenant_id,
            owner_type=CommentTemplateOwnerType.TEACHER,
            owner_id=teacher.id,
            template_id=template_id,
        )
        if template.status != CommentTemplateStatus.ACTIVE:
            raise BadRequestException("Inactive or archived templates cannot be used.")
        matches = await ReportCommentService.templates_for_performance(
            db,
            tenant_id=teacher.tenant_id,
            owner_type=CommentTemplateOwnerType.TEACHER,
            owner_id=teacher.id,
            performance_percentage=performance_percentage,
        )
        if template_id not in {item.id for item in matches}:
            raise BadRequestException(
                "The selected saved comment does not match this student's overall performance range."
            )
        return template

    @staticmethod
    async def save_teacher_comment(
        db: AsyncSession,
        *,
        teacher: TeacherMembership,
        student_id: uuid.UUID,
        payload: TeacherCommentWrite,
        submit: bool,
        enforce_public_readiness: bool = False,
    ) -> TeacherCommentResponse:
        # Match the HTTP academic writer order: lifecycle guard, TMA/result
        # finalization guard, then reads/writes of academic evidence.
        await acquire_academic_lifecycle_lock(db, tenant_id=teacher.tenant_id)
        await TMAAcademicGuard.lock(db, teacher.tenant_id)
        enrollment, classroom = await ReportCommentService._current_comment_context(
            db,
            tenant_id=teacher.tenant_id,
            student_id=student_id,
            academic_session_id=payload.academic_session_id,
        )
        await ReportCommentService._require_class_teacher_capability(
            db,
            teacher,
            class_id=classroom.id,
        )
        if classroom.teacher_membership_id != teacher.id:
            raise ForbiddenException("Only the student's explicit class teacher can comment.")

        ready, performance_percentage = await ReportCommentService._academic_readiness(
            db,
            tenant_id=teacher.tenant_id,
            student_id=student_id,
            academic_session_id=payload.academic_session_id,
            academic_term_id=payload.academic_term_id,
            use_cache=False,
        )
        if not ready or performance_percentage is None:
            if enforce_public_readiness:
                raise BadRequestException(
                    "Class-teacher comment work begins after all expected results are finalized and locked."
                )
            if submit:
                raise BadRequestException(
                    "Teacher comments cannot be submitted until all expected results are locked."
                )
            performance_percentage = performance_percentage or Decimal("0")

        if payload.source_template_id is not None and enforce_public_readiness:
            matches = await ReportCommentService.templates_for_performance(
                db,
                tenant_id=teacher.tenant_id,
                owner_type=CommentTemplateOwnerType.TEACHER,
                owner_id=teacher.id,
                performance_percentage=performance_percentage,
            )
            if payload.source_template_id not in {item.id for item in matches}:
                raise BadRequestException(
                    "The selected saved comment does not match this student's overall performance range."
                )
        elif payload.source_template_id is not None:
            await ReportCommentService._active_teacher_template_for_performance(
                db,
                teacher=teacher,
                template_id=payload.source_template_id,
                performance_percentage=performance_percentage,
            )

        comment = (
            await db.execute(
                select(StudentTermTeacherComment).where(
                    StudentTermTeacherComment.tenant_id == teacher.tenant_id,
                    StudentTermTeacherComment.student_id == student_id,
                    StudentTermTeacherComment.student_enrollment_id == enrollment.id,
                    StudentTermTeacherComment.academic_term_id == payload.academic_term_id,
                    StudentTermTeacherComment.teacher_membership_id == teacher.id,
                )
            )
        ).scalar_one_or_none()
        if "expected_updated_at" in payload.model_fields_set and (
            (comment.updated_at if comment is not None else None) != payload.expected_updated_at
        ):
            raise ConflictException(
                "This comment changed after you opened it. Your draft has not been saved.",
                payload={"conflict_code": "teacher_comment_version_mismatch"},
            )
        if comment is None:
            comment = StudentTermTeacherComment(
                tenant_id=teacher.tenant_id,
                student_id=student_id,
                student_enrollment_id=enrollment.id,
                class_id=classroom.id,
                academic_session_id=payload.academic_session_id,
                academic_term_id=payload.academic_term_id,
                teacher_membership_id=teacher.id,
                average_snapshot=performance_percentage,
                comment_text=payload.comment_text,
                source_template_id=payload.source_template_id,
            )
        else:
            comment.average_snapshot = performance_percentage
            comment.comment_text = payload.comment_text
            comment.source_template_id = payload.source_template_id
        comment.status = TeacherCommentStatus.SUBMITTED if submit else TeacherCommentStatus.DRAFT
        comment.submitted_at = datetime.now(timezone.utc) if submit else None
        db.add(comment)

        # A report snapshot is no longer authoritative if its effective teacher
        # comment changes after generation.
        await ReportCardRepository.mark_outdated_for_student_period(
            db,
            teacher.tenant_id,
            student_id,
            payload.academic_session_id,
            payload.academic_term_id,
        )
        await db.commit()
        await db.refresh(comment)
        return TeacherCommentResponse.model_validate(comment)

    @staticmethod
    async def load_teacher_comment_states(
        db: AsyncSession,
        *,
        teacher: TeacherMembership,
        class_ids: set[uuid.UUID],
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
        include_student: bool = False,
    ) -> list[TeacherCommentReadState]:
        """Shared teacher read path. Only the roster endpoint fetches student display fields."""
        from app.modules.report_cards.overview_batch import (
            capture_readiness_generation,
            resolve_result_readiness_batch,
        )

        if not class_ids:
            return []
        tenant_id = teacher.tenant_id
        generation = await capture_readiness_generation(db, tenant_id)
        # Match the same enrollment, class and academic period as the report's
        # effective override. The teacher sees only whether it exists, not audit text.
        has_admin_override = (
            select(TeacherCommentOverride.id)
            .where(
                TeacherCommentOverride.tenant_id == tenant_id,
                TeacherCommentOverride.student_id == StudentEnrollment.student_id,
                TeacherCommentOverride.student_enrollment_id == StudentEnrollment.id,
                TeacherCommentOverride.class_id == StudentEnrollment.class_id,
                TeacherCommentOverride.academic_session_id == academic_session_id,
                TeacherCommentOverride.academic_term_id == academic_term_id,
                TeacherCommentOverride.withdrawn_at.is_(None),
            )
            .correlate(StudentEnrollment)
            .exists()
            .label("has_admin_override")
        )
        statement = (
            select(StudentEnrollment, Student, has_admin_override)
            if include_student
            else select(StudentEnrollment, has_admin_override)
        )
        rows = (
            await db.execute(
                statement.select_from(StudentEnrollment)
                .join(Student, Student.id == StudentEnrollment.student_id)
                .join(ClassRoom, ClassRoom.id == StudentEnrollment.class_id)
                .where(
                    StudentEnrollment.tenant_id == tenant_id,
                    StudentEnrollment.class_id.in_(class_ids),
                    StudentEnrollment.academic_session_id == academic_session_id,
                    StudentEnrollment.is_current.is_(True),
                    Student.tenant_id == tenant_id,
                    Student.is_archived.is_(False),
                    ClassRoom.tenant_id == tenant_id,
                    ClassRoom.teacher_membership_id == teacher.id,
                    ClassRoom.is_active.is_(True),
                    ClassRoom.archived_at.is_(None),
                )
                .order_by(StudentEnrollment.student_id)
            )
        ).all()
        if not rows:
            return []
        enrollments: dict[uuid.UUID, StudentEnrollment] = {}
        for row in rows:
            enrollment = row[0]
            if enrollment.student_id in enrollments:
                # Keep the authoritative resolver's failure on ambiguous current placement.
                raise MultipleResultsFound("Multiple authoritative enrollments for a student.")
            enrollments[enrollment.student_id] = enrollment

        snapshots = await resolve_result_readiness_batch(
            db,
            tenant_id=tenant_id,
            student_ids=set(enrollments),
            enrollments=enrollments,
            cache_generation=generation,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
        )
        comments = (
            await db.execute(
                select(StudentTermTeacherComment).where(
                    StudentTermTeacherComment.tenant_id == tenant_id,
                    StudentTermTeacherComment.student_enrollment_id.in_(
                        {enrollment.id for enrollment in enrollments.values()}
                    ),
                    StudentTermTeacherComment.academic_term_id == academic_term_id,
                    StudentTermTeacherComment.teacher_membership_id == teacher.id,
                )
            )
        ).scalars()
        comments_by_enrollment = {
            comment.student_enrollment_id: comment
            for comment in comments
            if (enrollment := enrollments.get(comment.student_id)) is not None
            and enrollment.id == comment.student_enrollment_id
        }

        states = []
        stale = []
        for row in rows:
            enrollment = row[0]
            snapshot = snapshots[enrollment.student_id]
            comment = comments_by_enrollment.get(enrollment.id)
            state = TeacherCommentReadState(
                enrollment=enrollment,
                snapshot=snapshot,
                comment=comment,
                student=row[1] if include_student else None,
                has_admin_override=bool(row.has_admin_override),
            )
            if state.stale_submission:
                stale.append(len(states))
            states.append(state)

        if stale:
            # Cached evidence can flag a candidate, but cannot change a stored
            # academic status. Leave the ordinary (no-candidate) read lock-free.
            await acquire_academic_lifecycle_lock(db, tenant_id=tenant_id)
            # Historical evidence cannot be replayed from today's live catalogues.
            # Keep the roster readable, but never persist repair in an old period.
            repairable_term = (
                await db.execute(
                    select(AcademicTerm.id)
                    .join(AcademicSession, AcademicSession.id == AcademicTerm.academic_session_id)
                    .where(
                        AcademicTerm.id == academic_term_id,
                        AcademicTerm.tenant_id == tenant_id,
                        AcademicTerm.is_current.is_(True),
                        AcademicTerm.status == AcademicTermStatus.OPEN,
                        AcademicSession.id == academic_session_id,
                        AcademicSession.tenant_id == tenant_id,
                        AcademicSession.is_current.is_(True),
                        AcademicSession.status == AcademicSessionStatus.OPEN,
                    )
                )
            ).scalar_one_or_none()
            if repairable_term is None:
                return states

            await TMAAcademicGuard.lock(db, tenant_id)
            from app.modules.report_cards.overview_batch import _enrollments

            contexts = {
                index: (enrollment.student_id, enrollment.id, enrollment.class_id)
                for index in stale
                for enrollment in (states[index].enrollment,)
            }
            student_ids = {student_id for student_id, _, _ in contexts.values()}
            current_enrollments = await _enrollments(
                db, tenant_id, student_ids, academic_session_id
            )
            authorized = set(
                (
                    await db.execute(
                        select(ClassRoom.id).where(
                            ClassRoom.tenant_id == tenant_id,
                            ClassRoom.id.in_({class_id for _, _, class_id in contexts.values()}),
                            ClassRoom.teacher_membership_id == teacher.id,
                            ClassRoom.is_active.is_(True),
                            ClassRoom.archived_at.is_(None),
                        )
                    )
                ).scalars()
            )
            same_context = [
                index
                for index, (student_id, enrollment_id, class_id) in contexts.items()
                if class_id in authorized
                and (current := current_enrollments.get(student_id)) is not None
                and current.id == enrollment_id
                and current.class_id == class_id
            ]
            fresh = await resolve_result_readiness_batch(
                db,
                tenant_id=tenant_id,
                student_ids={states[index].enrollment.student_id for index in same_context},
                enrollments=current_enrollments,
                academic_session_id=academic_session_id,
                academic_term_id=academic_term_id,
                use_cache=False,
            )
            confirmed = []
            for index in same_context:
                state = states[index]
                snapshot = fresh[state.enrollment.student_id]
                revised = replace(state, snapshot=snapshot)
                states[index] = revised
                if revised.stale_submission and revised.comment is not None:
                    confirmed.append(revised.comment)

            await ReportCommentService._mark_confirmed_stale(
                db, tenant_id=tenant_id, comments=confirmed
            )
        return states

    @staticmethod
    async def _mark_confirmed_stale(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        comments: list[StudentTermTeacherComment],
    ) -> None:
        if not comments:
            return
        model = StudentTermTeacherComment
        # An older GET must not downgrade a newer resubmission. Compare the
        # loaded version and let the request transaction own commit/rollback.
        updated = (
            await db.execute(
                update(model)
                .where(
                    model.tenant_id == tenant_id,
                    model.status == TeacherCommentStatus.SUBMITTED,
                    tuple_(model.id, model.updated_at).in_(
                        [(comment.id, comment.updated_at) for comment in comments]
                    ),
                )
                .values(status=TeacherCommentStatus.NEEDS_REVIEW)
                .returning(model.id, model.updated_at)
                .execution_options(synchronize_session=False)
            )
        ).all()
        updated_by_id = dict(updated)
        for comment in comments:
            if comment.id in updated_by_id:
                set_committed_value(comment, "status", TeacherCommentStatus.NEEDS_REVIEW)
                set_committed_value(comment, "updated_at", updated_by_id[comment.id])

    @staticmethod
    async def list_teacher_students(
        db: AsyncSession,
        *,
        teacher: TeacherMembership,
        class_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> TeacherStudentCommentListResponse:
        await ReportCommentService._require_class_teacher_capability(db, teacher, class_id=class_id)
        states = await ReportCommentService.load_teacher_comment_states(
            db,
            teacher=teacher,
            class_ids={class_id},
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
            include_student=True,
        )
        suggestions: dict[Decimal, CommentTemplateResponse | None] = {}
        scores = {
            state.snapshot.performance_percentage
            for state in states
            if state.snapshot.performance_percentage is not None
        }
        if scores:
            templates = (
                (
                    await db.execute(
                        select(CommentTemplate).where(
                            CommentTemplate.tenant_id == teacher.tenant_id,
                            CommentTemplate.status == CommentTemplateStatus.ACTIVE,
                            *ReportCommentService._owner_filters(
                                CommentTemplateOwnerType.TEACHER, teacher.id
                            ),
                        )
                    )
                )
                .scalars()
                .all()
            )
            minima = active_minima(templates)
            for score in scores:
                matches = matching_templates(templates, score, minima)
                if len({(row.minimum_score, row.maximum_score) for row in matches}) > 1:
                    raise ConflictException(
                        "Overlapping active performance comment ranges exist. Resolve the range configuration."
                    )
                default = ReportCommentService._require_single_default(matches)
                suggestions[score] = (
                    ReportCommentService._template_response(default) if default else None
                )

        rows = []
        for state in states:
            student = state.student
            assert student is not None
            score = state.snapshot.performance_percentage
            rows.append(
                TeacherStudentCommentRow(
                    student_id=student.id,
                    student_name=" ".join(
                        part for part in [student.first_name, student.last_name] if part
                    ).strip()
                    or None,
                    admission_number=student.admission_number,
                    academic_ready=state.ready,
                    readiness_label="READY FOR COMMENT" if state.ready else "WAITING FOR RESULTS",
                    expected_count=state.snapshot.expected_count,
                    locked_count=state.snapshot.locked_count,
                    missing_subject_names=list(state.snapshot.missing_subject_names),
                    average=score,
                    comment=TeacherCommentResponse.model_validate(state.comment)
                    if state.comment
                    else None,
                    comment_status=state.status,
                    has_admin_override=state.has_admin_override,
                    suggested_template=suggestions.get(score) if score is not None else None,
                )
            )
        return TeacherStudentCommentListResponse(
            class_id=class_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
            items=rows,
        )

    @staticmethod
    async def invalidate_for_result_change(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> None:
        """Invalidate stored comments; the score writer owns cache invalidation."""
        comments = list(
            (
                await db.execute(
                    select(StudentTermTeacherComment).where(
                        StudentTermTeacherComment.tenant_id == tenant_id,
                        StudentTermTeacherComment.student_id == student_id,
                        StudentTermTeacherComment.academic_session_id == academic_session_id,
                        StudentTermTeacherComment.academic_term_id == academic_term_id,
                        StudentTermTeacherComment.status == TeacherCommentStatus.SUBMITTED,
                    )
                )
            ).scalars()
        )
        for comment in comments:
            comment.status = TeacherCommentStatus.NEEDS_REVIEW
            db.add(comment)

    @staticmethod
    async def invalidate_for_placement_change(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        invalidate_readiness_cache: bool = True,
    ) -> None:
        if invalidate_readiness_cache:
            await ReportReadinessCache.invalidate_student_session(
                tenant_id=tenant_id,
                student_id=student_id,
                academic_session_id=academic_session_id,
            )
        comments = list(
            (
                await db.execute(
                    select(StudentTermTeacherComment).where(
                        StudentTermTeacherComment.tenant_id == tenant_id,
                        StudentTermTeacherComment.student_id == student_id,
                        StudentTermTeacherComment.academic_session_id == academic_session_id,
                        StudentTermTeacherComment.status == TeacherCommentStatus.SUBMITTED,
                    )
                )
            ).scalars()
        )
        for comment in comments:
            comment.status = TeacherCommentStatus.NEEDS_REVIEW
            db.add(comment)

    @staticmethod
    async def create_override(
        db: AsyncSession,
        *,
        admin: TenantAdmin,
        payload: TeacherCommentOverrideRequest,
    ) -> TeacherCommentOverrideResponse:
        await acquire_academic_lifecycle_lock(db, tenant_id=admin.tenant_id)
        enrollment, classroom = await ReportCommentService._current_comment_context(
            db,
            tenant_id=admin.tenant_id,
            student_id=payload.student_id,
            academic_session_id=payload.academic_session_id,
        )
        override = TeacherCommentOverride(
            tenant_id=admin.tenant_id,
            student_id=payload.student_id,
            student_enrollment_id=enrollment.id,
            class_id=classroom.id,
            academic_session_id=payload.academic_session_id,
            academic_term_id=payload.academic_term_id,
            admin_id=admin.id,
            comment_text=payload.comment_text,
            reason=payload.reason,
        )
        db.add(override)
        await ReportCardRepository.mark_outdated_for_student_period(
            db,
            admin.tenant_id,
            payload.student_id,
            payload.academic_session_id,
            payload.academic_term_id,
        )
        await db.commit()
        await db.refresh(override)
        return TeacherCommentOverrideResponse.model_validate(override)

    @staticmethod
    def _active_override_scope(
        *,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        enrollment_id: uuid.UUID,
        class_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> tuple[ColumnElement[bool], ...]:
        return (
            TeacherCommentOverride.tenant_id == tenant_id,
            TeacherCommentOverride.student_id == student_id,
            TeacherCommentOverride.student_enrollment_id == enrollment_id,
            TeacherCommentOverride.class_id == class_id,
            TeacherCommentOverride.academic_session_id == academic_session_id,
            TeacherCommentOverride.academic_term_id == academic_term_id,
            TeacherCommentOverride.withdrawn_at.is_(None),
        )

    @staticmethod
    async def _latest_active_override(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        enrollment_id: uuid.UUID,
        class_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> TeacherCommentOverride | None:
        scope = ReportCommentService._active_override_scope(
            tenant_id=tenant_id,
            student_id=student_id,
            enrollment_id=enrollment_id,
            class_id=class_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
        )
        return (
            await db.execute(
                select(TeacherCommentOverride)
                .where(*scope)
                .order_by(
                    TeacherCommentOverride.created_at.desc(), TeacherCommentOverride.id.desc()
                )
                .limit(1)
            )
        ).scalar_one_or_none()

    @staticmethod
    async def get_active_override(
        db: AsyncSession,
        *,
        admin: TenantAdmin,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> TeacherCommentOverrideResponse | None:
        enrollment, classroom = await ReportCommentService._current_comment_context(
            db,
            tenant_id=admin.tenant_id,
            student_id=student_id,
            academic_session_id=academic_session_id,
        )
        override = await ReportCommentService._latest_active_override(
            db,
            tenant_id=admin.tenant_id,
            student_id=student_id,
            enrollment_id=enrollment.id,
            class_id=classroom.id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
        )
        return TeacherCommentOverrideResponse.model_validate(override) if override else None

    @staticmethod
    async def withdraw_override(
        db: AsyncSession, *, admin: TenantAdmin, override_id: uuid.UUID
    ) -> None:
        await acquire_academic_lifecycle_lock(db, tenant_id=admin.tenant_id)
        target = (
            await db.execute(
                select(TeacherCommentOverride).where(
                    TeacherCommentOverride.id == override_id,
                    TeacherCommentOverride.tenant_id == admin.tenant_id,
                )
            )
        ).scalar_one_or_none()
        if target is None:
            raise NotFoundException("Teacher comment override not found.")
        if target.withdrawn_at is not None:
            return
        enrollment, classroom = await ReportCommentService._current_comment_context(
            db,
            tenant_id=admin.tenant_id,
            student_id=target.student_id,
            academic_session_id=target.academic_session_id,
        )
        context = {
            "tenant_id": admin.tenant_id,
            "student_id": target.student_id,
            "enrollment_id": enrollment.id,
            "class_id": classroom.id,
            "academic_session_id": target.academic_session_id,
            "academic_term_id": target.academic_term_id,
        }
        current = await ReportCommentService._latest_active_override(db, **context)
        if current is None or current.id != override_id:
            raise ConflictException("The active override changed. Reopen it and try again.")
        # Withdraw the effective replacement for this scope. A superseded override
        # must not silently become effective again.
        await db.execute(
            update(TeacherCommentOverride)
            .where(*ReportCommentService._active_override_scope(**context))
            .values(withdrawn_at=datetime.now(timezone.utc), withdrawn_by_admin_id=admin.id)
        )
        await ReportCardRepository.mark_outdated_for_student_period(
            db,
            admin.tenant_id,
            target.student_id,
            target.academic_session_id,
            target.academic_term_id,
        )
        await db.commit()

    @staticmethod
    async def effective_teacher_comment(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> tuple[str, TeacherCommentSource, uuid.UUID, str | None, uuid.UUID | None, datetime | None]:
        enrollment, classroom = await ReportCommentService._current_comment_context(
            db,
            tenant_id=tenant_id,
            student_id=student_id,
            academic_session_id=academic_session_id,
        )
        override = await ReportCommentService._latest_active_override(
            db,
            tenant_id=tenant_id,
            student_id=student_id,
            enrollment_id=enrollment.id,
            class_id=classroom.id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
        )
        if override is not None:
            return (
                override.comment_text,
                TeacherCommentSource.ADMIN_OVERRIDE,
                override.id,
                override.reason,
                override.admin_id,
                override.created_at,
            )
        if classroom.teacher_membership_id is None:
            raise BadRequestException(
                "Teacher comment is missing; an explicit admin override is required."
            )
        comment = (
            await db.execute(
                select(StudentTermTeacherComment)
                .where(
                    StudentTermTeacherComment.tenant_id == tenant_id,
                    StudentTermTeacherComment.student_id == student_id,
                    StudentTermTeacherComment.student_enrollment_id == enrollment.id,
                    StudentTermTeacherComment.class_id == classroom.id,
                    StudentTermTeacherComment.academic_session_id == academic_session_id,
                    StudentTermTeacherComment.academic_term_id == academic_term_id,
                    StudentTermTeacherComment.teacher_membership_id
                    == classroom.teacher_membership_id,
                    StudentTermTeacherComment.status == TeacherCommentStatus.SUBMITTED,
                )
                .order_by(StudentTermTeacherComment.submitted_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if comment is None:
            raise BadRequestException(
                "Teacher comment is missing or needs review; an explicit admin override is required."
            )
        ready, performance_percentage = await ReportCommentService._academic_readiness(
            db,
            tenant_id=tenant_id,
            student_id=student_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
            use_cache=False,
        )
        if not ready or performance_percentage != comment.average_snapshot:
            comment.status = TeacherCommentStatus.NEEDS_REVIEW
            db.add(comment)
            await db.flush()
            raise BadRequestException(
                "Teacher comment needs review after academic results changed."
            )
        return (
            comment.comment_text,
            TeacherCommentSource.TEACHER_SUBMISSION,
            comment.id,
            None,
            None,
            comment.submitted_at,
        )

    @staticmethod
    async def principal_default_for_performance(
        db: AsyncSession,
        *,
        admin: TenantAdmin,
        performance_percentage: Decimal,
    ) -> CommentTemplateResponse | None:
        return await ReportCommentService.default_template_for_performance(
            db,
            tenant_id=admin.tenant_id,
            owner_type=CommentTemplateOwnerType.TENANT_ADMIN,
            owner_id=admin.id,
            performance_percentage=performance_percentage,
        )
