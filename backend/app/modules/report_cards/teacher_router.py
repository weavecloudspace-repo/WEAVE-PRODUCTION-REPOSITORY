"""Read-only published report cards for the teacher's active assigned classes."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, TypeAlias
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel
from sqlalchemy import Select, and_, func, select

from app.core.dependencies.db import DbSession
from app.core.dependencies.route_guards import get_current_teacher
from app.core.exceptions import NotFoundException
from app.modules.classes.models import AcademicLevel, ArmLabel, ClassRoom
from app.modules.report_cards.models import ReportCard, ReportCardStatus
from app.modules.report_cards.report_media import ReportMediaKind
from app.modules.report_cards.repository import report_student_name
from app.modules.report_cards.router import (
    _brand_detail,
    _prevent_report_card_cache,
    _report_media_response,
)
from app.modules.report_cards.schemas import ReportCardResponse
from app.modules.report_cards.service import ReportCardService
from app.modules.student_academics.models import AcademicSession, AcademicTerm
from app.modules.students.models import Student
from app.modules.teachers.models import Teacher

router = APIRouter(prefix="/teachers/me/academic/report-cards", tags=["Teacher Report Cards"])
CurrentTeacher: TypeAlias = Annotated[Teacher, Depends(get_current_teacher)]


class TeacherReportCardRow(BaseModel):
    id: UUID
    student_name: str
    admission_number: str
    class_name: str
    academic_session_name: str
    academic_term_name: str
    average_score: Decimal
    published_at: datetime


class TeacherReportCardPage(BaseModel):
    items: list[TeacherReportCardRow]
    total: int


class FilterOption(BaseModel):
    id: UUID
    name: str


class TermOption(FilterOption):
    academic_session_id: UUID


class TeacherReportCardFilters(BaseModel):
    classes: list[FilterOption]
    sessions: list[FilterOption]
    terms: list[TermOption]


def _class_scope(teacher: Teacher):
    # The assignment is resolved from live rows for every request, not from a
    # filter supplied by the caller or from the historical teacher snapshot.
    return (
        ClassRoom.tenant_id == teacher.tenant_id,
        ClassRoom.teacher_membership_id == teacher.id,
        ClassRoom.is_active.is_(True),
        ClassRoom.archived_at.is_(None),
    )


def _scoped_cards(teacher: Teacher, *entities) -> Select[tuple[Any, ...]]:
    return (
        select(*entities)
        .select_from(ReportCard)
        .join(ClassRoom, ClassRoom.id == ReportCard.class_id)
        .join(Student, Student.id == ReportCard.student_id)
        .join(AcademicSession, AcademicSession.id == ReportCard.academic_session_id)
        .join(
            AcademicTerm,
            and_(
                AcademicTerm.id == ReportCard.academic_term_id,
                AcademicTerm.academic_session_id == AcademicSession.id,
            ),
        )
        .where(
            *_class_scope(teacher),
            ReportCard.tenant_id == teacher.tenant_id,
            Student.tenant_id == teacher.tenant_id,
            Student.is_archived.is_(False),
            AcademicSession.tenant_id == teacher.tenant_id,
            AcademicTerm.tenant_id == teacher.tenant_id,
            ReportCard.status == ReportCardStatus.PUBLISHED,
            ReportCard.superseded_at.is_(None),
        )
    )


async def _assigned_published_card(
    db: DbSession, teacher: Teacher, report_card_id: UUID
) -> ReportCard:
    card = await db.scalar(
        _scoped_cards(teacher, ReportCard).where(ReportCard.id == report_card_id)
    )
    if card is None:
        raise NotFoundException("Report card not found.")
    return card


@router.get("/filters", response_model=TeacherReportCardFilters)
async def get_teacher_report_card_filters(
    db: DbSession,
    teacher: CurrentTeacher,
    response: Response,
) -> TeacherReportCardFilters:
    _prevent_report_card_cache(response)
    classes = (
        await db.execute(
            select(ClassRoom.id, AcademicLevel.name, ArmLabel.label)
            .select_from(ClassRoom)
            .join(AcademicLevel, AcademicLevel.id == ClassRoom.academic_level_id)
            .join(ArmLabel, ArmLabel.id == ClassRoom.arm_label_id)
            .where(
                *_class_scope(teacher),
                AcademicLevel.tenant_id == teacher.tenant_id,
                ArmLabel.tenant_id == teacher.tenant_id,
            )
            .order_by(AcademicLevel.name, ArmLabel.label, ClassRoom.id)
        )
    ).all()
    periods = (
        await db.execute(
            _scoped_cards(
                teacher,
                AcademicSession.id,
                AcademicSession.name,
                AcademicSession.start_date,
                AcademicTerm.id,
                AcademicTerm.name,
                AcademicTerm.start_date,
            )
            .distinct()
            .order_by(
                AcademicSession.start_date.desc(),
                AcademicTerm.start_date.desc(),
                AcademicSession.id,
                AcademicTerm.id,
            )
        )
    ).all()
    sessions = {}
    terms = []
    for session_id, session_name, _, term_id, term_name, _ in periods:
        sessions.setdefault(session_id, FilterOption(id=session_id, name=session_name))
        terms.append(
            TermOption(
                id=term_id,
                name=term_name.value.replace("_", " ").title(),
                academic_session_id=session_id,
            )
        )
    return TeacherReportCardFilters(
        classes=[
            FilterOption(id=room_id, name=f"{level} {arm}") for room_id, level, arm in classes
        ],
        sessions=list(sessions.values()),
        terms=terms,
    )


@router.get("", response_model=TeacherReportCardPage)
async def list_teacher_report_cards(
    db: DbSession,
    teacher: CurrentTeacher,
    response: Response,
    class_id: UUID | None = Query(default=None),
    academic_session_id: UUID | None = Query(default=None),
    academic_term_id: UUID | None = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=25, ge=1, le=100),
) -> TeacherReportCardPage:
    _prevent_report_card_cache(response)
    filters = [
        field == value
        for field, value in (
            (ReportCard.class_id, class_id),
            (ReportCard.academic_session_id, academic_session_id),
            (ReportCard.academic_term_id, academic_term_id),
        )
        if value is not None
    ]
    total = await db.scalar(_scoped_cards(teacher, func.count()).where(*filters))
    rows = (
        await db.execute(
            _scoped_cards(
                teacher,
                ReportCard.id,
                Student.first_name,
                Student.last_name,
                Student.admission_number,
                ReportCard.class_name_snapshot,
                AcademicSession.name,
                AcademicTerm.name,
                ReportCard.average_score,
                ReportCard.published_at,
            )
            .where(*filters)
            .order_by(ReportCard.published_at.desc(), ReportCard.id.desc())
            .offset(skip)
            .limit(limit)
        )
    ).all()
    return TeacherReportCardPage(
        total=int(total or 0),
        items=[
            TeacherReportCardRow(
                id=card_id,
                student_name=report_student_name(first_name, last_name),
                admission_number=admission_number,
                class_name=class_name or "Class",
                academic_session_name=session_name,
                academic_term_name=term_name.value.replace("_", " ").title(),
                average_score=average_score,
                published_at=published_at,
            )
            for (
                card_id,
                first_name,
                last_name,
                admission_number,
                class_name,
                session_name,
                term_name,
                average_score,
                published_at,
            ) in rows
        ],
    )


@router.get(
    "/{report_card_id}",
    response_model=ReportCardResponse,
    response_model_exclude={
        "teacher_comment_source_id",
        "principal_comment_source_template_id",
        "published_by",
    },
)
async def get_teacher_report_card(
    report_card_id: UUID, db: DbSession, teacher: CurrentTeacher, response: Response
) -> ReportCardResponse:
    _prevent_report_card_cache(response)
    card = await _assigned_published_card(db, teacher, report_card_id)
    return await _brand_detail(
        db,
        tenant_id=teacher.tenant_id,
        card=await ReportCardService._response(db, card, authorized_reader=("teacher", teacher.id)),
    )


@router.get("/{report_card_id}/media/{kind}", response_class=Response)
async def get_teacher_report_card_media(
    report_card_id: UUID, kind: ReportMediaKind, db: DbSession, teacher: CurrentTeacher
) -> Response:
    card = await _assigned_published_card(db, teacher, report_card_id)
    return await _report_media_response(db, tenant_id=teacher.tenant_id, card=card, kind=kind)
