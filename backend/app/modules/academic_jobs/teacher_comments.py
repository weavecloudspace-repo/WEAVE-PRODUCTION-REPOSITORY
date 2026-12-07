"""Prepare teacher drafts or submit explicitly confirmed, unchanged drafts."""

from collections.abc import Mapping
from datetime import datetime, timezone
from hashlib import sha256
import json
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, union, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundException
from app.modules.academic_jobs.cancellation import draft_evidence
from app.modules.report_cards.comment_models import (
    CommentTemplate,
    CommentTemplateOwnerType,
    CommentTemplateStatus,
    StudentTermTeacherComment,
    TeacherCommentOverride,
    TeacherCommentStatus,
)
from app.modules.report_cards.comment_range_policy import active_minima, matching_templates
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.report_cards.models import ReportCard
from app.modules.report_cards.overview_batch import _enrollments, resolve_result_readiness_batch
from app.modules.student_academics.models import (
    AcademicSession,
    AcademicSessionStatus,
    AcademicTerm,
    AcademicTermStatus,
)
from app.modules.student_academics.write_guard import ensure_academic_write_window
from app.modules.students.models import Student, StudentEnrollment
from app.modules.teachers.models import TeacherMembership
from app.modules.tma.academic_guard import TMAAcademicGuard

KIND = "teacher_comment.draft"
SUBMIT_KIND = "teacher_comment.submit"
TEACHER_COMMENT_KINDS = (KIND, SUBMIT_KIND)
TeacherCommentJobKind = Literal["teacher_comment.draft", "teacher_comment.submit"]


class TeacherCommentDraftScope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    class_id: UUID
    academic_session_id: UUID
    academic_term_id: UUID


class TeacherCommentJobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: UUID
    kind: TeacherCommentJobKind
    payload: TeacherCommentDraftScope


class TeacherCommentJobCapability(BaseModel):
    can_view: bool
    enabled: bool
    submission_enabled: bool


def scope_from_payload(payload: Mapping[str, object]) -> TeacherCommentDraftScope:
    """Strip worker-only version metadata, never accept it from API callers."""
    return TeacherCommentDraftScope.model_validate(
        {key: value for key, value in payload.items() if key != "draft_versions"}
    )


async def validate_scope(
    db: AsyncSession,
    teacher: TeacherMembership,
    scope: TeacherCommentDraftScope,
    *,
    require_current: bool = False,
) -> None:
    await ReportCommentService._require_class_teacher_capability(
        db, teacher, class_id=scope.class_id
    )
    statement = select(AcademicTerm.id).where(
        AcademicTerm.id == scope.academic_term_id,
        AcademicTerm.tenant_id == teacher.tenant_id,
        AcademicTerm.academic_session_id == scope.academic_session_id,
        AcademicTerm.status == AcademicTermStatus.OPEN,
    )
    if require_current:
        statement = statement.join(
            AcademicSession, AcademicSession.id == AcademicTerm.academic_session_id
        ).where(
            AcademicTerm.is_current.is_(True),
            AcademicSession.tenant_id == teacher.tenant_id,
            AcademicSession.is_current.is_(True),
            AcademicSession.status == AcademicSessionStatus.OPEN,
        )
    if await db.scalar(statement) is None:
        description = (
            "Submission requires the current open academic session and term."
            if require_current
            else "An open academic term in the selected session is required."
        )
        raise NotFoundException(description)


async def select_targets(
    db: AsyncSession, teacher: TeacherMembership, scope: TeacherCommentDraftScope
) -> list[UUID]:
    await validate_scope(db, teacher, scope)
    return list(
        await db.scalars(
            select(StudentEnrollment.student_id)
            .join(Student, Student.id == StudentEnrollment.student_id)
            .where(
                StudentEnrollment.tenant_id == teacher.tenant_id,
                StudentEnrollment.academic_session_id == scope.academic_session_id,
                StudentEnrollment.class_id == scope.class_id,
                StudentEnrollment.is_current.is_(True),
                Student.tenant_id == teacher.tenant_id,
                Student.is_archived.is_(False),
            )
            .order_by(StudentEnrollment.student_id)
        )
    )


async def execute_batch(
    db: AsyncSession,
    teacher: TeacherMembership,
    scope: TeacherCommentDraftScope,
    target_ids: list[UUID],
    *,
    undo_evidence: dict[UUID, dict] | None = None,
) -> dict[UUID, str | None]:
    await ensure_academic_write_window(db, tenant_id=teacher.tenant_id)
    await TMAAcademicGuard.lock(db, teacher.tenant_id)
    await validate_scope(db, teacher, scope)

    ids = set(target_ids)
    tenant_id = teacher.tenant_id
    enrollments = await _enrollments(db, tenant_id, ids, scope.academic_session_id)
    active_students = set(
        await db.scalars(
            select(Student.id).where(
                Student.tenant_id == tenant_id, Student.id.in_(ids), Student.is_archived.is_(False)
            )
        )
    )
    in_class = {
        student_id
        for student_id, enrollment in enrollments.items()
        if enrollment.class_id == scope.class_id and student_id in active_students
    }
    outcomes: dict[UUID, str | None] = {
        student_id: "The student no longer belongs to this class." for student_id in ids - in_class
    }
    if not in_class:
        return outcomes

    # Prior comments still block creation. Only this teacher's stale comment
    # for the current placement can be reopened below.
    enrollment_ids = {enrollments[student_id].id for student_id in in_class}
    existing = set(
        await db.scalars(
            union(
                select(StudentTermTeacherComment.student_id).where(
                    StudentTermTeacherComment.tenant_id == tenant_id,
                    StudentTermTeacherComment.academic_session_id == scope.academic_session_id,
                    StudentTermTeacherComment.academic_term_id == scope.academic_term_id,
                    StudentTermTeacherComment.student_id.in_(in_class),
                ),
                select(TeacherCommentOverride.student_id).where(
                    TeacherCommentOverride.tenant_id == tenant_id,
                    TeacherCommentOverride.academic_session_id == scope.academic_session_id,
                    TeacherCommentOverride.academic_term_id == scope.academic_term_id,
                    TeacherCommentOverride.class_id == scope.class_id,
                    TeacherCommentOverride.student_enrollment_id.in_(enrollment_ids),
                    TeacherCommentOverride.student_id.in_(in_class),
                    TeacherCommentOverride.withdrawn_at.is_(None),
                ),
            )
        )
    )
    reopened: dict[UUID, StudentTermTeacherComment] = {}
    if existing:
        # Keep row locks narrow, and re-read after any concurrent row update.
        # The academic lifecycle/TMA guards also serialize result, placement
        # and comment mutations over the fresh readiness check below.
        stale_comments = await db.scalars(
            select(StudentTermTeacherComment)
            .join(AcademicTerm, AcademicTerm.id == StudentTermTeacherComment.academic_term_id)
            .join(AcademicSession, AcademicSession.id == AcademicTerm.academic_session_id)
            .where(
                *_comment_scope(teacher, scope),
                StudentTermTeacherComment.status == TeacherCommentStatus.NEEDS_REVIEW,
                StudentTermTeacherComment.student_id.in_(existing),
                StudentTermTeacherComment.student_enrollment_id.in_(enrollment_ids),
                AcademicTerm.tenant_id == tenant_id,
                AcademicTerm.status == AcademicTermStatus.OPEN,
                AcademicTerm.is_current.is_(True),
                AcademicSession.id == scope.academic_session_id,
                AcademicSession.tenant_id == tenant_id,
                AcademicSession.status == AcademicSessionStatus.OPEN,
                AcademicSession.is_current.is_(True),
                ~select(TeacherCommentOverride.id)
                .where(
                    TeacherCommentOverride.tenant_id == tenant_id,
                    TeacherCommentOverride.academic_session_id == scope.academic_session_id,
                    TeacherCommentOverride.academic_term_id == scope.academic_term_id,
                    TeacherCommentOverride.class_id == scope.class_id,
                    TeacherCommentOverride.student_id == StudentTermTeacherComment.student_id,
                    TeacherCommentOverride.student_enrollment_id
                    == StudentTermTeacherComment.student_enrollment_id,
                    TeacherCommentOverride.withdrawn_at.is_(None),
                )
                .exists(),
            )
            .order_by(StudentTermTeacherComment.id)
            .with_for_update(of=StudentTermTeacherComment)
            .execution_options(populate_existing=True)
        )
        reopened = {
            row.student_id: row
            for row in stale_comments
            if enrollments[row.student_id].id == row.student_enrollment_id
        }

    for student_id in existing - reopened.keys():
        outcomes[student_id] = "A comment or admin override already exists."

    remaining = (in_class - existing) | reopened.keys()
    if not remaining:
        return outcomes

    snapshots = await resolve_result_readiness_batch(
        db,
        tenant_id=tenant_id,
        student_ids=remaining,
        academic_session_id=scope.academic_session_id,
        academic_term_id=scope.academic_term_id,
        enrollments=enrollments,
        use_cache=False,
        skip_unresolvable=True,
    )
    templates = list(
        await db.scalars(
            select(CommentTemplate)
            .where(
                CommentTemplate.tenant_id == tenant_id,
                CommentTemplate.status == CommentTemplateStatus.ACTIVE,
                *ReportCommentService._owner_filters(CommentTemplateOwnerType.TEACHER, teacher.id),
            )
            .order_by(CommentTemplate.id)
            .with_for_update(read=True)
        )
    )
    minima = active_minima(templates)
    rows: dict[UUID, dict[str, object]] = {}
    for student_id in sorted(remaining):
        snapshot = snapshots.get(student_id)
        if snapshot is None or not snapshot.complete or snapshot.performance_percentage is None:
            outcomes[student_id] = "All expected results must be finalized and locked."
            continue
        score = snapshot.performance_percentage
        matches = matching_templates(templates, score, minima)
        prior = reopened.get(student_id)
        if prior is not None:
            # Preserve teacher-authored wording even if its original template
            # is inactive or in a different band after the correction.
            if prior.source_template_id not in {item.id for item in matches}:
                prior.source_template_id = None
            prior.average_snapshot = score
            prior.status = TeacherCommentStatus.DRAFT
            prior.submitted_at = None
            outcomes[student_id] = None
            continue

        defaults = [item for item in matches if item.is_default]
        if not defaults:
            outcomes[student_id] = "No default teacher comment matches this performance."
            continue
        if (
            len(defaults) != 1
            or len({(item.minimum_score, item.maximum_score) for item in matches}) != 1
        ):
            outcomes[student_id] = "Resolve the matching teacher comment template ranges."
            continue
        template = defaults[0]
        rows[student_id] = {
            "tenant_id": tenant_id,
            "student_id": student_id,
            "student_enrollment_id": enrollments[student_id].id,
            "class_id": scope.class_id,
            "academic_session_id": scope.academic_session_id,
            "academic_term_id": scope.academic_term_id,
            "teacher_membership_id": teacher.id,
            "average_snapshot": score,
            "grade_snapshot": None,
            "comment_text": template.text,
            "source_template_id": template.id,
            "status": TeacherCommentStatus.DRAFT,
            "submitted_at": None,
        }
    if rows:
        # Share the worker's transaction with job-item checkpoints. A newly
        # written manual comment is preserved even on a unique-key collision.
        statement = (
            insert(StudentTermTeacherComment)
            .values(list(rows.values()))
            .on_conflict_do_nothing(constraint="uq_student_term_teacher_comment_context")
        )
        if undo_evidence is None:
            created = set(
                await db.scalars(statement.returning(StudentTermTeacherComment.student_id))
            )
        else:
            inserted = await db.execute(
                statement.returning(
                    StudentTermTeacherComment.student_id,
                    StudentTermTeacherComment.id,
                    StudentTermTeacherComment.updated_at,
                )
            )
            created = set()
            for student_id, draft_id, updated_at in inserted:
                undo_evidence[student_id] = draft_evidence(draft_id, updated_at)
                created.add(student_id)
        for student_id in rows:
            outcomes[student_id] = None if student_id in created else "A comment already exists."
    # Drafts do not change an effective submitted comment or any report snapshot.
    return outcomes


def _comment_scope(teacher: TeacherMembership, scope: TeacherCommentDraftScope):
    return (
        StudentTermTeacherComment.tenant_id == teacher.tenant_id,
        StudentTermTeacherComment.teacher_membership_id == teacher.id,
        StudentTermTeacherComment.class_id == scope.class_id,
        StudentTermTeacherComment.academic_session_id == scope.academic_session_id,
        StudentTermTeacherComment.academic_term_id == scope.academic_term_id,
    )


def _draft_scope(teacher: TeacherMembership, scope: TeacherCommentDraftScope):
    return (
        *_comment_scope(teacher, scope),
        StudentTermTeacherComment.status == TeacherCommentStatus.DRAFT,
    )


def _draft_version(draft: StudentTermTeacherComment) -> str:
    """Keep reviewed text out of job history; fingerprint the exact durable draft."""
    snapshot = [
        draft.updated_at.astimezone(timezone.utc).isoformat(),
        # Postgres returns the configured scale even when a caller wrote fewer decimals.
        format(draft.average_snapshot.normalize(), "f"),
        str(draft.source_template_id),
        draft.comment_text,
    ]
    return sha256(json.dumps(snapshot, ensure_ascii=False).encode()).hexdigest()


async def freeze_submission_targets(
    db: AsyncSession, teacher: TeacherMembership, scope: TeacherCommentDraftScope
) -> dict[str, str]:
    """Persist only draft IDs and version digests, not student names or comment wording."""
    drafts = await db.scalars(
        select(StudentTermTeacherComment)
        .join(
            StudentEnrollment,
            StudentEnrollment.id == StudentTermTeacherComment.student_enrollment_id,
        )
        .join(Student, Student.id == StudentTermTeacherComment.student_id)
        .where(
            *_draft_scope(teacher, scope),
            StudentEnrollment.tenant_id == teacher.tenant_id,
            StudentEnrollment.student_id == StudentTermTeacherComment.student_id,
            StudentEnrollment.class_id == scope.class_id,
            StudentEnrollment.academic_session_id == scope.academic_session_id,
            StudentEnrollment.is_current.is_(True),
            Student.tenant_id == teacher.tenant_id,
            Student.is_archived.is_(False),
        )
        .order_by(StudentTermTeacherComment.id)
    )
    return {str(draft.id): _draft_version(draft) for draft in drafts}


async def execute_submission_batch(
    db: AsyncSession,
    teacher: TeacherMembership,
    scope: TeacherCommentDraftScope,
    target_ids: list[UUID],
    *,
    draft_versions: Mapping[str, str],
) -> dict[UUID, str | None]:
    """Submit unchanged drafts and invalidate current report snapshots in the worker transaction."""
    await ensure_academic_write_window(db, tenant_id=teacher.tenant_id)
    await TMAAcademicGuard.lock(db, teacher.tenant_id)
    await validate_scope(db, teacher, scope, require_current=True)
    tenant_id = teacher.tenant_id
    drafts = {
        draft.id: draft
        for draft in await db.scalars(
            select(StudentTermTeacherComment)
            .where(*_draft_scope(teacher, scope), StudentTermTeacherComment.id.in_(target_ids))
            .order_by(StudentTermTeacherComment.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }
    results: dict[UUID, str | None] = {
        draft_id: "The queued draft no longer exists or is not an eligible draft."
        for draft_id in set(target_ids) - drafts.keys()
    }
    for draft_id, draft in list(drafts.items()):
        if draft_versions.get(str(draft_id)) != _draft_version(draft):
            results[draft_id] = "The draft changed after queuing. Review it before submitting."
            del drafts[draft_id]
    ids = {draft.student_id for draft in drafts.values()}
    if not ids:
        return results

    enrollments = await _enrollments(db, tenant_id, ids, scope.academic_session_id)
    active = set(
        await db.scalars(
            select(Student.id).where(
                Student.id.in_(ids), Student.tenant_id == tenant_id, Student.is_archived.is_(False)
            )
        )
    )
    overrides = set(
        await db.scalars(
            select(TeacherCommentOverride.student_enrollment_id).where(
                TeacherCommentOverride.tenant_id == tenant_id,
                TeacherCommentOverride.class_id == scope.class_id,
                TeacherCommentOverride.academic_session_id == scope.academic_session_id,
                TeacherCommentOverride.academic_term_id == scope.academic_term_id,
                TeacherCommentOverride.student_id.in_(ids),
                TeacherCommentOverride.withdrawn_at.is_(None),
            )
        )
    )
    for draft_id, draft in list(drafts.items()):
        enrollment = enrollments.get(draft.student_id)
        if (
            enrollment is None
            or enrollment.id != draft.student_enrollment_id
            or enrollment.class_id != scope.class_id
            or draft.student_id not in active
        ):
            results[draft_id] = "The student no longer belongs to this class placement."
        elif enrollment.id in overrides:
            results[draft_id] = "An admin override exists for this student."
        else:
            continue
        del drafts[draft_id]
    if not drafts:
        return results

    snapshots = await resolve_result_readiness_batch(
        db,
        tenant_id=tenant_id,
        student_ids={draft.student_id for draft in drafts.values()},
        academic_session_id=scope.academic_session_id,
        academic_term_id=scope.academic_term_id,
        enrollments=enrollments,
        use_cache=False,
        skip_unresolvable=True,
    )
    templates: list[CommentTemplate] = []
    if any(draft.source_template_id is not None for draft in drafts.values()):
        # The next active band can belong to a template not used by this chunk.
        templates = list(
            await db.scalars(
                select(CommentTemplate)
                .where(
                    CommentTemplate.tenant_id == tenant_id,
                    CommentTemplate.status == CommentTemplateStatus.ACTIVE,
                    *ReportCommentService._owner_filters(
                        CommentTemplateOwnerType.TEACHER, teacher.id
                    ),
                )
                .order_by(CommentTemplate.id)
                .with_for_update(read=True)
            )
        )
    minima = active_minima(templates)
    now = datetime.now(timezone.utc)
    submitted: set[UUID] = set()
    for draft_id, draft in drafts.items():
        current = snapshots.get(draft.student_id)
        if current is None or not current.complete or current.performance_percentage is None:
            results[draft_id] = "All expected results must be finalized and locked."
            continue
        if draft.average_snapshot != current.performance_percentage:
            results[draft_id] = (
                "Performance changed since this draft was saved. Review the comment."
            )
            continue
        if draft.source_template_id is not None:
            matches = matching_templates(templates, current.performance_percentage, minima)
            if draft.source_template_id not in {item.id for item in matches}:
                results[draft_id] = "The saved comment template is no longer an active match."
                continue
        draft.status = TeacherCommentStatus.SUBMITTED
        draft.submitted_at = now
        submitted.add(draft.student_id)
        results[draft_id] = None
    if submitted:
        # Same tenant/period/supersession predicates as the individual submit path.
        await db.execute(
            update(ReportCard)
            .where(
                ReportCard.tenant_id == tenant_id,
                ReportCard.student_id.in_(submitted),
                ReportCard.academic_session_id == scope.academic_session_id,
                ReportCard.academic_term_id == scope.academic_term_id,
                ReportCard.superseded_at.is_(None),
            )
            .values(is_outdated=True)
        )
    return results
