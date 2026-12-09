"""Read-only, class-teacher-scoped view of finalized result evidence."""

import asyncio
from base64 import b64encode
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.logging import get_logger
from app.core.cache.redis import get_redis
from app.core.exceptions import NotFoundException
from app.core.storage.factory import get_media_storage
from app.modules.academic_sync.cache import cached_authorized_read
from app.modules.classes.models import AcademicLevel, ArmLabel, ClassRoom
from app.modules.media.models import (
    MediaAsset,
    MediaOwnerType,
    MediaPurpose,
    MediaStatus,
    MediaVisibility,
)
from app.modules.report_cards.comment_schemas import (
    TeacherBroadsheetComponent,
    TeacherBroadsheetMark,
    TeacherBroadsheetPassportsResponse,
    TeacherBroadsheetResponse,
    TeacherBroadsheetStudentResult,
    TeacherBroadsheetSubject,
    TeacherBroadsheetSubjectResult,
)
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.report_cards.report_media import read_report_media_asset
from app.modules.student_academics.models import (
    AcademicResultStatus,
    AcademicSession,
    AcademicTerm,
    AssessmentComponent,
    StudentAssessmentScore,
    StudentSubjectResult,
)
from app.modules.students.models import Student, StudentEnrollment
from app.modules.subjects.models import Subject
from app.modules.teachers.models import TeacherMembership
from app.modules.tenant_admins.models import TenantAdmin

logger = get_logger(__name__)
_PASSPORT_URL_EXPIRY_SECONDS = 300


def _directory_passport_url(value: str | None) -> str | None:
    """Return the existing browser URL used by the student directory."""
    url = (value or "").strip()
    if not url or "\\" in url or any(ord(char) <= 32 or ord(char) == 127 for char in url):
        return None
    if url.startswith("/") and not url.startswith("//"):
        return url
    try:
        parts = urlsplit(url)
        if parts.scheme in {"http", "https"} and parts.hostname and parts.username is None:
            return url
    except ValueError:
        pass
    return None


async def _sign_student_passports(object_keys: dict[UUID, str]) -> dict[UUID, str]:
    """Presign the authorized current assets without persisting temporary URLs."""
    if not object_keys:
        return {}
    try:
        storage = get_media_storage()
    except (RuntimeError, ValueError):
        logger.warning("Broadsheet passport storage unavailable.")
        return {}
    links = await asyncio.gather(
        *(
            storage.create_signed_url(
                object_key=object_key, expires_in_seconds=_PASSPORT_URL_EXPIRY_SECONDS
            )
            for object_key in object_keys.values()
        ),
        return_exceptions=True,
    )
    if any(isinstance(link, Exception) for link in links):
        # Never put signed URLs, object keys or student identities into logs.
        logger.warning("Could not sign one or more Broadsheet passport photos.")
    return {
        student_id: link
        for student_id, link in zip(object_keys, links, strict=True)
        if isinstance(link, str) and link
    }


class TeacherBroadsheetService:
    @staticmethod
    async def _period(
        db: AsyncSession,
        *,
        tenant_id: UUID,
        academic_session_id: UUID,
        academic_term_id: UUID,
    ):
        period = (
            await db.execute(
                select(
                    AcademicSession.name.label("session_name"), AcademicTerm.name.label("term_name")
                )
                .join(AcademicSession, AcademicSession.id == AcademicTerm.academic_session_id)
                .where(
                    AcademicSession.tenant_id == tenant_id,
                    AcademicSession.id == academic_session_id,
                    AcademicTerm.tenant_id == tenant_id,
                    AcademicTerm.id == academic_term_id,
                )
            )
        ).one_or_none()
        if period is None:
            raise NotFoundException("Academic term not found in this session.")

        return period

    @staticmethod
    def _scope_students(
        *,
        tenant_id: UUID,
        academic_session_id: UUID,
        class_id: UUID | None = None,
        teacher: TeacherMembership | None = None,
    ):
        query = (
            select(
                Student.id.label("student_id"),
                Student.first_name,
                Student.last_name,
                Student.admission_number,
                Student.passport_photo_url,
                ClassRoom.id.label("class_id"),
                AcademicLevel.id.label("level_id"),
                AcademicLevel.name.label("level_name"),
                ArmLabel.label.label("arm_label"),
            )
            .select_from(StudentEnrollment)
            .join(Student, Student.id == StudentEnrollment.student_id)
            .join(ClassRoom, ClassRoom.id == StudentEnrollment.class_id)
            .join(AcademicLevel, AcademicLevel.id == ClassRoom.academic_level_id)
            .join(ArmLabel, ArmLabel.id == ClassRoom.arm_label_id)
            .where(
                StudentEnrollment.tenant_id == tenant_id,
                StudentEnrollment.academic_session_id == academic_session_id,
                StudentEnrollment.is_current.is_(True),
                Student.tenant_id == tenant_id,
                Student.is_archived.is_(False),
                ClassRoom.tenant_id == tenant_id,
                AcademicLevel.tenant_id == tenant_id,
                ArmLabel.tenant_id == tenant_id,
            )
        )
        if class_id is not None:
            query = query.where(StudentEnrollment.class_id == class_id)
        if teacher is not None:
            query = query.where(
                ClassRoom.teacher_membership_id == teacher.id,
                ClassRoom.is_active.is_(True),
                ClassRoom.archived_at.is_(None),
            )
        return query

    @staticmethod
    def _current_passport_predicates(tenant_id: UUID):
        return (
            MediaAsset.tenant_id == tenant_id,
            MediaAsset.owner_type == MediaOwnerType.STUDENT,
            MediaAsset.purpose == MediaPurpose.STUDENT_PASSPORT,
            MediaAsset.visibility == MediaVisibility.PRIVATE,
            MediaAsset.status == MediaStatus.ACTIVE,
            MediaAsset.is_current.is_(True),
            MediaAsset.deleted_at.is_(None),
        )

    @staticmethod
    async def read_passports(
        db: AsyncSession,
        *,
        teacher: TeacherMembership,
        class_id: UUID,
        academic_session_id: UUID,
        academic_term_id: UUID,
        student_ids: list[UUID],
    ) -> TeacherBroadsheetPassportsResponse:
        """Fetch authorized image bytes in a small batch when direct storage links fail."""
        await ReportCommentService._require_class_teacher_capability(db, teacher, class_id=class_id)
        return await TeacherBroadsheetService._read_passports(
            db,
            tenant_id=teacher.tenant_id,
            teacher=teacher,
            class_id=class_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
            student_ids=student_ids,
        )

    @staticmethod
    async def read_admin_passports(
        db: AsyncSession,
        *,
        actor: TenantAdmin,
        class_id: UUID,
        academic_session_id: UUID,
        academic_term_id: UUID,
        student_ids: list[UUID],
    ) -> TeacherBroadsheetPassportsResponse:
        return await TeacherBroadsheetService._read_passports(
            db,
            tenant_id=actor.tenant_id,
            class_id=class_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
            student_ids=student_ids,
        )

    @staticmethod
    async def _read_passports(
        db: AsyncSession,
        *,
        tenant_id: UUID,
        class_id: UUID,
        academic_session_id: UUID,
        academic_term_id: UUID,
        student_ids: list[UUID],
        teacher: TeacherMembership | None = None,
    ) -> TeacherBroadsheetPassportsResponse:
        await TeacherBroadsheetService._period(
            db,
            tenant_id=tenant_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
        )
        roster = (
            TeacherBroadsheetService._scope_students(
                tenant_id=tenant_id,
                teacher=teacher,
                class_id=class_id,
                academic_session_id=academic_session_id,
            )
            .where(Student.id.in_(student_ids))
            .subquery()
        )
        assets = (
            await db.scalars(
                select(MediaAsset)
                .join(roster, roster.c.student_id == MediaAsset.owner_id)
                .where(*TeacherBroadsheetService._current_passport_predicates(tenant_id))
                .distinct(MediaAsset.owner_id)
                .order_by(MediaAsset.owner_id, MediaAsset.created_at.desc(), MediaAsset.id.desc())
            )
        ).all()
        images = await asyncio.gather(
            *(read_report_media_asset(asset, kind="passport") for asset in assets)
        )
        urls: dict[UUID, str] = {}
        for asset, image in zip(assets, images, strict=True):
            if image is not None:
                data, content_type = image
                urls[asset.owner_id] = (
                    f"data:{content_type};base64,{b64encode(data).decode('ascii')}"
                )
        return TeacherBroadsheetPassportsResponse(portrait_data_urls=urls)

    @staticmethod
    async def read(
        db: AsyncSession,
        *,
        teacher: TeacherMembership,
        class_id: UUID,
        academic_session_id: UUID,
        academic_term_id: UUID,
        student_id: UUID | None = None,
        student_ids: list[UUID] | None = None,
    ) -> TeacherBroadsheetResponse | TeacherBroadsheetStudentResult:
        await ReportCommentService._require_class_teacher_capability(db, teacher, class_id=class_id)
        if student_id is not None:
            return await TeacherBroadsheetService._read_cached_student(
                db,
                actor=teacher,
                class_id=class_id,
                academic_session_id=academic_session_id,
                academic_term_id=academic_term_id,
                student_id=student_id,
            )
        return await TeacherBroadsheetService._read(
            db,
            tenant_id=teacher.tenant_id,
            teacher=teacher,
            class_id=class_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
            student_id=student_id,
            student_ids=student_ids,
        )

    @staticmethod
    async def read_admin_student(
        db: AsyncSession,
        *,
        actor: TenantAdmin,
        class_id: UUID,
        academic_session_id: UUID,
        academic_term_id: UUID,
        student_id: UUID,
    ) -> TeacherBroadsheetStudentResult:
        return await TeacherBroadsheetService._read_cached_student(
            db,
            actor=actor,
            class_id=class_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
            student_id=student_id,
        )

    @staticmethod
    async def _read_cached_student(
        db: AsyncSession,
        *,
        actor: TenantAdmin | TeacherMembership,
        class_id: UUID,
        academic_session_id: UUID,
        academic_term_id: UUID,
        student_id: UUID,
    ) -> TeacherBroadsheetStudentResult:
        tenant_id = actor.tenant_id
        teacher = actor if isinstance(actor, TeacherMembership) else None
        if get_redis() is None:
            result = await TeacherBroadsheetService._read(
                db,
                tenant_id=tenant_id,
                teacher=teacher,
                class_id=class_id,
                academic_session_id=academic_session_id,
                academic_term_id=academic_term_id,
                student_id=student_id,
            )
            assert isinstance(result, TeacherBroadsheetStudentResult)
            return result
        roster = (
            TeacherBroadsheetService._scope_students(
                tenant_id=tenant_id,
                academic_session_id=academic_session_id,
                class_id=class_id,
                teacher=teacher,
            )
            .where(Student.id == student_id)
            .subquery()
        )
        # Roster permission and photo ownership are always checked against the
        # database, even on a hit. A transfer never expands cached access.
        object_key = (
            select(MediaAsset.object_key)
            .where(
                *TeacherBroadsheetService._current_passport_predicates(tenant_id),
                MediaAsset.owner_id == roster.c.student_id,
            )
            .order_by(MediaAsset.created_at.desc(), MediaAsset.id.desc())
            .limit(1)
            .scalar_subquery()
        )
        # Use the same period validation/error as an uncached read.
        await TeacherBroadsheetService._period(
            db,
            tenant_id=tenant_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
        )
        student = (await db.execute(select(roster.c.passport_photo_url, object_key))).one_or_none()
        if student is None:
            raise NotFoundException("Student not found in this class and academic session.")

        async def load() -> TeacherBroadsheetStudentResult:
            result = await TeacherBroadsheetService._read(
                db,
                tenant_id=tenant_id,
                teacher=teacher,
                class_id=class_id,
                academic_session_id=academic_session_id,
                academic_term_id=academic_term_id,
                student_id=student_id,
                include_passport=False,
            )
            assert isinstance(result, TeacherBroadsheetStudentResult)
            return result

        result = await cached_authorized_read(
            db=db,
            tenant_id=tenant_id,
            domain="broadsheet",
            actor_role="teacher" if teacher is not None else "tenant_admin",
            actor_id=actor.id,
            resource="locked_student",
            params={
                "class": class_id,
                "session": academic_session_id,
                "term": academic_term_id,
                "student": student_id,
            },
            ttl=300,
            response_model=TeacherBroadsheetStudentResult,
            fetch=load,
        )
        passport_url = _directory_passport_url(student[0])
        if passport_url is None and student[1] is not None:
            passport_url = (await _sign_student_passports({student_id: student[1]})).get(student_id)
        return result.model_copy(update={"passport_photo_url": passport_url})

    @staticmethod
    async def _read(
        db: AsyncSession,
        *,
        tenant_id: UUID,
        class_id: UUID,
        academic_session_id: UUID,
        academic_term_id: UUID,
        teacher: TeacherMembership | None = None,
        student_id: UUID | None = None,
        student_ids: list[UUID] | None = None,
        include_passport: bool = True,
    ) -> TeacherBroadsheetResponse | TeacherBroadsheetStudentResult:
        period = await TeacherBroadsheetService._period(
            db,
            tenant_id=tenant_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
        )
        scoped_students = TeacherBroadsheetService._scope_students(
            tenant_id=tenant_id,
            teacher=teacher,
            class_id=class_id,
            academic_session_id=academic_session_id,
        )
        if student_id is not None:
            scoped_students = scoped_students.where(Student.id == student_id)

        else:
            scoped_students = scoped_students.where(Student.id.in_(student_ids or []))

        roster = scoped_students.cte("broadsheet_roster")
        # Match the media repository's newest-current ordering. Keep the join
        # anchored to the already authorized students, not to caller-supplied IDs.
        passports = (
            select(MediaAsset.owner_id, MediaAsset.object_key)
            .join(roster, roster.c.student_id == MediaAsset.owner_id)
            .where(*TeacherBroadsheetService._current_passport_predicates(tenant_id))
            .distinct(MediaAsset.owner_id)
            .order_by(MediaAsset.owner_id, MediaAsset.created_at.desc(), MediaAsset.id.desc())
            .subquery()
        )
        passport_join = passports.c.owner_id == roster.c.student_id
        results = (
            select(
                StudentSubjectResult.id,
                StudentSubjectResult.student_id,
                StudentSubjectResult.assessment_scheme_id,
                StudentSubjectResult.curriculum_subject_id,
                Subject.id.label("subject_id"),
                Subject.name.label("subject_name"),
                StudentSubjectResult.total_score,
                StudentSubjectResult.grade,
            )
            .join(Subject, Subject.id == StudentSubjectResult.subject_id)
            .where(
                Subject.tenant_id == tenant_id,
                StudentSubjectResult.tenant_id == tenant_id,
                StudentSubjectResult.academic_session_id == academic_session_id,
                StudentSubjectResult.academic_term_id == academic_term_id,
                StudentSubjectResult.status == AcademicResultStatus.LOCKED,
            )
        )
        if teacher is not None:
            results = results.where(StudentSubjectResult.class_id == class_id)
        if student_id is not None:
            results = results.where(StudentSubjectResult.student_id == student_id)
        else:
            results = results.where(StudentSubjectResult.student_id.in_(student_ids or []))
        results = results.subquery()
        result_join = results.c.student_id == roster.c.student_id
        if student_id is None:
            rows = (
                await db.execute(
                    select(
                        roster.c.student_id,
                        roster.c.passport_photo_url,
                        passports.c.object_key,
                        results.c.subject_id,
                        results.c.curriculum_subject_id,
                        results.c.subject_name,
                        results.c.total_score,
                        results.c.grade,
                    )
                    .select_from(roster)
                    .outerjoin(results, result_join)
                    .outerjoin(passports, passport_join)
                    .order_by(
                        results.c.subject_name,
                        results.c.curriculum_subject_id,
                        results.c.student_id,
                    )
                )
            ).all()
            subjects = {
                row.curriculum_subject_id: TeacherBroadsheetSubject(
                    curriculum_subject_id=row.curriculum_subject_id,
                    subject_id=row.subject_id,
                    subject_name=row.subject_name,
                )
                for row in rows
                if row.curriculum_subject_id is not None
            }
            directory_urls = {
                row.student_id: url
                for row in rows
                if (url := _directory_passport_url(row.passport_photo_url)) is not None
            }
            signed_urls = await _sign_student_passports(
                {
                    row.student_id: row.object_key
                    for row in rows
                    if row.student_id not in directory_urls and row.object_key is not None
                }
            )
            return TeacherBroadsheetResponse(
                subjects=list(subjects.values()),
                student_photo_urls={**signed_urls, **directory_urls},
                marks=[
                    TeacherBroadsheetMark(
                        student_id=row.student_id,
                        curriculum_subject_id=row.curriculum_subject_id,
                        score=row.total_score,
                        grade=row.grade,
                    )
                    for row in rows
                    if row.curriculum_subject_id is not None
                ],
            )

        rows = (
            await db.execute(
                select(
                    roster,
                    passports.c.object_key,
                    results,
                    AssessmentComponent.name.label("component_name"),
                    AssessmentComponent.maximum_score,
                    StudentAssessmentScore.score,
                )
                .select_from(roster)
                .outerjoin(results, result_join)
                .outerjoin(passports, passport_join)
                .outerjoin(
                    StudentAssessmentScore,
                    and_(
                        StudentAssessmentScore.tenant_id == tenant_id,
                        StudentAssessmentScore.student_subject_result_id == results.c.id,
                    ),
                )
                .outerjoin(
                    AssessmentComponent,
                    and_(
                        AssessmentComponent.tenant_id == tenant_id,
                        AssessmentComponent.id == StudentAssessmentScore.assessment_component_id,
                        AssessmentComponent.assessment_scheme_id == results.c.assessment_scheme_id,
                    ),
                )
                .order_by(results.c.subject_name, results.c.id, AssessmentComponent.position)
            )
        ).all()
        if not rows:
            raise NotFoundException("Student not found in this class and academic session.")
        student = rows[0]
        subjects: dict[UUID, TeacherBroadsheetSubjectResult] = {}
        for row in rows:
            if row.id is None:
                continue
            subject = subjects.setdefault(
                row.id,
                TeacherBroadsheetSubjectResult(
                    result_id=row.id,
                    curriculum_subject_id=row.curriculum_subject_id,
                    subject_id=row.subject_id,
                    subject_name=row.subject_name,
                    score=row.total_score,
                    grade=row.grade,
                    components=[],
                ),
            )
            if row.component_name is not None:
                subject.components.append(
                    TeacherBroadsheetComponent(
                        name=row.component_name,
                        score=row.score,
                        maximum_score=row.maximum_score,
                    )
                )
        passport_url = None
        if include_passport:
            passport_url = _directory_passport_url(student.passport_photo_url)
            if passport_url is None and student.object_key is not None:
                passport_url = (
                    await _sign_student_passports({student_id: student.object_key})
                ).get(student_id)
        return TeacherBroadsheetStudentResult(
            passport_photo_url=passport_url,
            student_name=" ".join(part for part in (student.first_name, student.last_name) if part)
            or student.admission_number,
            admission_number=student.admission_number,
            class_name=f"{student.level_name} {student.arm_label}".strip(),
            academic_session_name=period.session_name,
            academic_term_name=period.term_name.value,
            results=list(subjects.values()),
        )
