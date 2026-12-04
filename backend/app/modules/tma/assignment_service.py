"""Basic level-wide TMA authoring services; student workflows live elsewhere."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.cache.events import flush_cache_invalidation_events
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import (
    BadRequestException,
    ConflictException,
    ForbiddenException,
    NotFoundException,
)
from app.modules.teachers.models import TeacherMembership, TeacherMembershipStatus
from app.modules.tenant_admins.models import TenantAdmin
from app.modules.student_academics.academic_lock import acquire_academic_lifecycle_lock
from app.modules.student_academics.assessment_repository import AssessmentRepository
from app.modules.student_academics.models import AcademicSessionStatus, AssessmentSchemeStatus
from app.modules.student_academics.repository import StudentAcademicRepository
from app.modules.tma.academic_guard import TMAAcademicGuard
from app.modules.tma.authorization import TMAAuthor, TMAAuthorizationService
from app.modules.tma.models import TMAAssignment, TMAAssignmentRevision, TMAAssignmentStatus
from app.modules.tma.recorded_marks_repository import require_no_recorded_marks
from app.modules.tma.repository import (
    TMAAssignmentRepository,
    TMAQuestionRepository,
    TMARevisionRepository,
)
from app.modules.tma.schemas import TMAAssignmentCreate, TMAAssignmentUpdate


class TMAAssignmentService:
    @staticmethod
    async def _validate_lead_teacher(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        teacher_id: uuid.UUID,
        academic_level_id: uuid.UUID,
        curriculum_subject_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> None:
        teacher = (
            await db.execute(
                select(TeacherMembership).where(
                    TeacherMembership.tenant_id == tenant_id,
                    TeacherMembership.id == teacher_id,
                    TeacherMembership.status == TeacherMembershipStatus.ACTIVE,
                )
            )
        ).scalar_one_or_none()
        if teacher is None:
            raise BadRequestException("Choose an active teacher from this school.")
        await TMAAuthorizationService.require_authoring_access(
            db,
            actor=teacher,
            academic_level_id=academic_level_id,
            curriculum_subject_id=curriculum_subject_id,
            academic_term_id=academic_term_id,
        )

    @staticmethod
    async def _validate_scope(
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        payload: TMAAssignmentCreate,
    ) -> None:
        session = await StudentAcademicRepository.get_academic_session_by_id(
            db,
            tenant_id,
            payload.academic_session_id,
        )
        term = await StudentAcademicRepository.get_term_by_id(
            db,
            tenant_id,
            payload.academic_term_id,
        )
        if session is None or term is None or term.academic_session_id != session.id:
            raise BadRequestException("Academic session and term do not match.")
        if session.status != AcademicSessionStatus.OPEN or not session.is_current:
            raise ConflictException("The current academic session must be open.")
        scheme = await AssessmentRepository.get_active_scheme(db, tenant_id)
        component = await AssessmentRepository.get_component(
            db,
            tenant_id,
            payload.assessment_component_id,
        )
        if (
            scheme is None
            or scheme.status != AssessmentSchemeStatus.ACTIVE
            or component is None
            or not component.is_active
            or component.assessment_scheme_id != scheme.id
        ):
            raise ConflictException("Select an active component in the current assessment scheme.")
        if component.is_hybrid or component.is_examinable:
            raise ConflictException("TMA requires a non-examinable, non-hybrid component.")

    @staticmethod
    async def create_assignment(
        db: AsyncSession,
        *,
        actor: TMAAuthor,
        payload: TMAAssignmentCreate,
    ) -> TMAAssignment:
        if payload.closes_at <= datetime.now(timezone.utc):
            raise BadRequestException("Submission deadline must be in the future.")
        try:
            # TMA grading takes the lifecycle guard; regular score saves also
            # share the finalization guard. Creation locks no existing TMA row.
            await acquire_academic_lifecycle_lock(db, tenant_id=actor.tenant_id)
            await TMAAcademicGuard.lock(db, actor.tenant_id)
            await TMAAssignmentService._validate_scope(
                db,
                tenant_id=actor.tenant_id,
                payload=payload,
            )
            await TMAAuthorizationService.require_authoring_access(
                db,
                actor=actor,
                academic_level_id=payload.academic_level_id,
                curriculum_subject_id=payload.curriculum_subject_id,
                academic_term_id=payload.academic_term_id,
            )
            if (
                not isinstance(actor, TenantAdmin)
                and payload.lead_teacher_membership_id is not None
            ):
                raise ForbiddenException("Only an administrator can designate the TMA lead.")
            lead_id = (
                payload.lead_teacher_membership_id if isinstance(actor, TenantAdmin) else actor.id
            )
            if isinstance(actor, TenantAdmin) and lead_id is not None:
                await TMAAssignmentService._validate_lead_teacher(
                    db,
                    tenant_id=actor.tenant_id,
                    teacher_id=lead_id,
                    academic_level_id=payload.academic_level_id,
                    curriculum_subject_id=payload.curriculum_subject_id,
                    academic_term_id=payload.academic_term_id,
                )
            existing = await TMAAssignmentRepository.get_by_component_scope(
                db,
                actor.tenant_id,
                **payload.model_dump(exclude={"closes_at", "lead_teacher_membership_id"}),
            )
            if existing is not None:
                raise ConflictException(
                    "This level, subject, term and component already have a TMA."
                )
            await require_no_recorded_marks(
                db,
                tenant_id=actor.tenant_id,
                academic_session_id=payload.academic_session_id,
                academic_term_id=payload.academic_term_id,
                assessment_component_id=payload.assessment_component_id,
            )
            assignment = TMAAssignment(
                tenant_id=actor.tenant_id,
                **payload.model_dump(exclude={"lead_teacher_membership_id"}),
                lead_teacher_membership_id=lead_id,
                created_by_actor_type=TMAAuthorizationService.actor_type(actor),
                created_by_actor_id=actor.id,
                current_revision_number=1,
            )
            await TMAAssignmentRepository.add(db, assignment)
            await TMARevisionRepository.add(
                db,
                TMAAssignmentRevision(
                    tenant_id=actor.tenant_id,
                    assignment_id=assignment.id,
                    revision_number=1,
                ),
            )
            await db.commit()
            await flush_cache_invalidation_events(db)
            await db.refresh(assignment)
            return assignment
        except IntegrityError as exc:
            await db.rollback()
            raise ConflictException("A TMA already exists for this component scope.") from exc

    @staticmethod
    async def get_assignment(
        db: AsyncSession,
        *,
        actor: TMAAuthor,
        assignment_id: uuid.UUID,
    ) -> TMAAssignment:
        assignment = await TMAAssignmentRepository.get_by_id(
            db,
            actor.tenant_id,
            assignment_id,
        )
        if assignment is None:
            raise NotFoundException("Assignment not found.")
        await TMAAuthorizationService.require_assignment_access(
            db,
            actor=actor,
            assignment=assignment,
        )
        return assignment

    @staticmethod
    async def list_assignments(
        db: AsyncSession,
        *,
        actor: TMAAuthor,
        academic_term_id: uuid.UUID | None = None,
        academic_level_id: uuid.UUID | None = None,
        status: TMAAssignmentStatus | None = None,
        needs_attention: bool = False,
        search: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[TMAAssignment], int]:
        # Administrative listings include all subjects. Teachers see only
        # assignments for which they currently have authoring permission.
        if isinstance(actor, TeacherMembership) and actor.status != TeacherMembershipStatus.ACTIVE:
            return [], 0
        scopes = None
        if isinstance(actor, TeacherMembership):
            scopes = await TMAAuthorizationService.authorized_listing_scopes(
                db, actor=actor, academic_term_id=academic_term_id
            )
        return await TMAAssignmentRepository.list_for_scope(
            db,
            actor.tenant_id,
            academic_term_id=academic_term_id,
            academic_level_id=academic_level_id,
            status=status,
            needs_attention=needs_attention,
            search=search,
            teacher_membership_id=(actor.id if isinstance(actor, TeacherMembership) else None),
            authorized_scopes=scopes,
            offset=offset,
            limit=limit,
        )

    @staticmethod
    async def update_draft_assignment(
        db: AsyncSession,
        *,
        actor: TMAAuthor,
        assignment_id: uuid.UUID,
        payload: TMAAssignmentUpdate,
    ) -> TMAAssignment:
        changes = payload.model_dump(exclude_unset=True)
        scope_changes = {
            key: value
            for key, value in changes.items()
            if key not in {"closes_at", "lead_teacher_membership_id"}
        }
        if scope_changes:
            # The academic guard must precede the assignment row lock.
            await TMAAcademicGuard.lock(db, actor.tenant_id)
        assignment = await TMAAssignmentRepository.get_by_id(
            db,
            actor.tenant_id,
            assignment_id,
            lock=True,
        )
        if assignment is None:
            raise NotFoundException("Assignment not found.")
        await TMAAuthorizationService.require_assignment_access(
            db,
            actor=actor,
            assignment=assignment,
        )
        if not changes:
            return assignment

        # Every change requires manager authorization, including deadline-only edits.
        TMAAuthorizationService.require_assignment_management(actor, assignment)
        if "lead_teacher_membership_id" in changes and not isinstance(actor, TenantAdmin):
            raise ForbiddenException("Only an administrator can assign or change the lead teacher.")
        if "closes_at" in changes:
            current = datetime.now(timezone.utc)
            if (
                assignment.status == TMAAssignmentStatus.ACTIVE
                and assignment.closes_at is not None
                and assignment.closes_at <= current
            ):
                raise ConflictException(
                    "The deadline has passed. Close, cancel and revise this assignment instead."
                )
            if changes["closes_at"] <= current:
                raise ConflictException("Submission deadline must be in the future.")
        # Published deadlines are binding; draft academic scope remains editable.
        if assignment.status not in (
            TMAAssignmentStatus.DRAFT,
            TMAAssignmentStatus.ACTIVE,
            TMAAssignmentStatus.CLOSED,
        ):
            raise ConflictException("Only draft, active, or closed assignments can be updated.")

        if any(value is None for value in scope_changes.values()):
            raise BadRequestException("Academic configuration fields cannot be null.")
        if assignment.status == TMAAssignmentStatus.CLOSED and any(
            key != "closes_at" for key in changes
        ):
            raise ConflictException("Closed assignments only allow adjusting the deadline.")
        if (
            assignment.status == TMAAssignmentStatus.CLOSED
            and getattr(assignment, "zero_grading_requested_at", None) is not None
            and getattr(assignment, "closes_at", None) is not None
            and assignment.closes_at <= datetime.now(timezone.utc)
        ):
            raise ConflictException(
                "Deadline scoring has begun. Cancel and revise this assignment instead of changing its deadline."
            )
        if scope_changes:
            TMAAuthorizationService.require_draft_assignment(assignment)
            revision = await TMARevisionRepository.get_by_number(
                db,
                actor.tenant_id,
                assignment.id,
                assignment.current_revision_number,
            )
            if revision is None:
                raise ConflictException("The current assignment revision is missing.")
            questions = await TMAQuestionRepository.list_for_revision_with_options(
                db,
                actor.tenant_id,
                revision.id,
            )
            if questions:
                raise ConflictException("Cannot change academic scope after questions exist.")
            effective = TMAAssignmentCreate.model_validate(
                {
                    **{
                        field: scope_changes.get(field, getattr(assignment, field))
                        for field in TMAAssignmentCreate.model_fields
                        if field not in {"closes_at", "lead_teacher_membership_id"}
                    },
                    "closes_at": changes.get("closes_at", assignment.closes_at),
                }
            )
            await TMAAssignmentService._validate_scope(
                db,
                tenant_id=actor.tenant_id,
                payload=effective,
            )
            await TMAAuthorizationService.require_authoring_access(
                db,
                actor=actor,
                academic_level_id=effective.academic_level_id,
                curriculum_subject_id=effective.curriculum_subject_id,
                academic_term_id=effective.academic_term_id,
            )
            if any(
                getattr(effective, field) != getattr(assignment, field) for field in scope_changes
            ):
                await require_no_recorded_marks(
                    db,
                    tenant_id=actor.tenant_id,
                    academic_session_id=effective.academic_session_id,
                    academic_term_id=effective.academic_term_id,
                    assessment_component_id=effective.assessment_component_id,
                )

        lead_id = changes.get(
            "lead_teacher_membership_id", getattr(assignment, "lead_teacher_membership_id", None)
        )
        if lead_id is not None and ("lead_teacher_membership_id" in changes or scope_changes):
            await TMAAssignmentService._validate_lead_teacher(
                db,
                tenant_id=actor.tenant_id,
                teacher_id=lead_id,
                academic_level_id=scope_changes.get(
                    "academic_level_id", assignment.academic_level_id
                ),
                curriculum_subject_id=scope_changes.get(
                    "curriculum_subject_id", assignment.curriculum_subject_id
                ),
                academic_term_id=scope_changes.get("academic_term_id", assignment.academic_term_id),
            )
        for name, value in changes.items():
            setattr(assignment, name, value)
        try:
            await TMAAssignmentRepository.save(db, assignment)
            await db.commit()
            await flush_cache_invalidation_events(db)
        except IntegrityError as exc:
            await db.rollback()
            raise ConflictException("This TMA academic scope already exists.") from exc
        return assignment
