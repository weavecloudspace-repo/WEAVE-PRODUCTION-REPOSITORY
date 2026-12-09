import uuid
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import and_, exists, func, inspect, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.students.models import Student
from app.modules.report_cards.models import (
    ReportCard,
    ReportCardStatus,
    ReportCardSubjectComponent,
    ReportCardSubjectLine,
)

from app.modules.student_academics.models import AcademicSession, AcademicTerm


@dataclass(frozen=True, slots=True)
class ReportCardMetadata:
    student_name: str | None = None
    admission_number: str | None = None
    student_passport_photo_url: str | None = None
    academic_session_name: str | None = None
    academic_term_name: str | None = None


def report_student_name(first_name: str | None, last_name: str | None) -> str:
    return " ".join(part for part in (first_name, last_name) if part).strip()


class ReportCardRepository:
    @staticmethod
    async def create(db: AsyncSession, report_card: ReportCard) -> ReportCard:
        db.add(report_card)
        await db.flush()
        await db.refresh(report_card)
        return report_card

    @staticmethod
    async def create_line(db: AsyncSession, line: ReportCardSubjectLine) -> ReportCardSubjectLine:
        db.add(line)
        await db.flush()
        await db.refresh(line)
        return line

    @staticmethod
    async def create_component(
        db: AsyncSession, component: ReportCardSubjectComponent
    ) -> ReportCardSubjectComponent:
        db.add(component)
        await db.flush()
        return component

    @staticmethod
    async def get_by_id(
        db: AsyncSession,
        tenant_id: uuid.UUID,
        report_card_id: uuid.UUID,
        *,
        lock: bool = False,
    ) -> ReportCard | None:
        query = select(ReportCard).where(
            ReportCard.tenant_id == tenant_id,
            ReportCard.id == report_card_id,
        )
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return (await db.execute(query)).scalar_one_or_none()

    @staticmethod
    async def get_current_draft(
        db: AsyncSession,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
        *,
        lock: bool = False,
    ) -> ReportCard | None:
        query = select(ReportCard).where(
            ReportCard.tenant_id == tenant_id,
            ReportCard.student_id == student_id,
            ReportCard.academic_session_id == academic_session_id,
            ReportCard.academic_term_id == academic_term_id,
            ReportCard.status == ReportCardStatus.DRAFT,
            ReportCard.superseded_at.is_(None),
        )
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return (await db.execute(query)).scalar_one_or_none()

    @staticmethod
    async def get_current_published(
        db: AsyncSession,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> ReportCard | None:
        return (
            await db.execute(
                select(ReportCard).where(
                    ReportCard.tenant_id == tenant_id,
                    ReportCard.student_id == student_id,
                    ReportCard.academic_session_id == academic_session_id,
                    ReportCard.academic_term_id == academic_term_id,
                    ReportCard.status == ReportCardStatus.PUBLISHED,
                    ReportCard.superseded_at.is_(None),
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def next_version(
        db: AsyncSession,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> int:
        value = (
            await db.execute(
                select(func.max(ReportCard.version)).where(
                    ReportCard.tenant_id == tenant_id,
                    ReportCard.student_id == student_id,
                    ReportCard.academic_session_id == academic_session_id,
                    ReportCard.academic_term_id == academic_term_id,
                )
            )
        ).scalar_one_or_none()
        return int(value or 0) + 1

    @staticmethod
    async def list_cards(
        db: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
        student_id: uuid.UUID | None = None,
        class_id: uuid.UUID | None = None,
        academic_session_id: uuid.UUID | None = None,
        academic_term_id: uuid.UUID | None = None,
        status: ReportCardStatus | None = None,
        is_outdated: bool | None = None,
        record_state: Literal["current", "outdated", "superseded"] | None = None,
        published_only: bool = False,
        search: str | None = None,
    ) -> tuple[list[ReportCard], int]:
        filters = [ReportCard.tenant_id == tenant_id]
        if published_only:
            filters.extend(
                [
                    ReportCard.status == ReportCardStatus.PUBLISHED,
                    ReportCard.superseded_at.is_(None),
                ]
            )
        elif status is not None:
            filters.append(ReportCard.status == status)
        if student_id is not None:
            filters.append(ReportCard.student_id == student_id)
        if class_id is not None:
            filters.append(ReportCard.class_id == class_id)
        if academic_session_id is not None:
            filters.append(ReportCard.academic_session_id == academic_session_id)
        if academic_term_id is not None:
            filters.append(ReportCard.academic_term_id == academic_term_id)
        if record_state == "superseded":
            filters.append(ReportCard.superseded_at.is_not(None))
        elif record_state in ("current", "outdated"):
            filters.extend(
                [
                    ReportCard.superseded_at.is_(None),
                    ReportCard.status.in_([ReportCardStatus.DRAFT, ReportCardStatus.PUBLISHED]),
                    ReportCard.is_outdated.is_(record_state == "outdated"),
                ]
            )
        elif is_outdated is not None:
            filters.append(ReportCard.is_outdated.is_(is_outdated))

        search_term = (search or "").strip()
        if search_term:
            escaped = search_term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            pattern = f"%{escaped}%"
            filters.append(
                exists(
                    select(Student.id)
                    .where(
                        Student.id == ReportCard.student_id,
                        Student.tenant_id == tenant_id,
                        or_(
                            func.concat(Student.first_name, " ", Student.last_name).ilike(
                                pattern, escape="\\"
                            ),
                            Student.first_name.ilike(pattern, escape="\\"),
                            Student.last_name.ilike(pattern, escape="\\"),
                            Student.admission_number.ilike(pattern, escape="\\"),
                        ),
                    )
                    .correlate(ReportCard)
                )
            )

        total = (
            await db.execute(select(func.count()).select_from(ReportCard).where(*filters))
        ).scalar_one()
        rows = list(
            (
                await db.execute(
                    select(ReportCard)
                    .where(*filters)
                    .order_by(ReportCard.created_at.desc())
                    .offset(skip)
                    .limit(limit)
                )
            ).scalars()
        )
        return rows, int(total)

    @staticmethod
    async def get_listing_passport_urls(
        db: AsyncSession, tenant_id: uuid.UUID, student_ids: set[uuid.UUID]
    ) -> dict[uuid.UUID, str | None]:
        if not student_ids:
            return {}
        rows = await db.execute(
            select(Student.id, Student.passport_photo_url).where(
                Student.tenant_id == tenant_id,
                Student.is_archived.is_(False),
                Student.id.in_(student_ids),
            )
        )
        return {student_id: url for student_id, url in rows}

    @staticmethod
    async def get_listing_metadata(
        db: AsyncSession, tenant_id: uuid.UUID, card_ids: set[uuid.UUID]
    ) -> dict[uuid.UUID, ReportCardMetadata]:
        """Project live display fields for the authorized page, preserving archived-student policy."""
        if not card_ids:
            return {}
        rows = await db.execute(
            select(
                ReportCard.id,
                Student.id,
                Student.first_name,
                Student.last_name,
                Student.admission_number,
                Student.passport_photo_url,
                AcademicSession.name,
                AcademicTerm.name,
            )
            .select_from(ReportCard)
            .outerjoin(
                Student,
                and_(
                    Student.id == ReportCard.student_id,
                    Student.tenant_id == tenant_id,
                    Student.is_archived.is_(False),
                ),
            )
            .outerjoin(
                AcademicSession,
                and_(
                    AcademicSession.id == ReportCard.academic_session_id,
                    AcademicSession.tenant_id == tenant_id,
                ),
            )
            .outerjoin(
                AcademicTerm,
                and_(
                    AcademicTerm.id == ReportCard.academic_term_id,
                    AcademicTerm.tenant_id == tenant_id,
                ),
            )
            .where(ReportCard.tenant_id == tenant_id, ReportCard.id.in_(card_ids))
        )
        return {
            card_id: ReportCardMetadata(
                student_name=(
                    report_student_name(first_name, last_name) if student_id is not None else None
                ),
                admission_number=admission_number,
                student_passport_photo_url=photo_url,
                academic_session_name=session_name,
                academic_term_name=term_name.value if term_name is not None else None,
            )
            for (
                card_id,
                student_id,
                first_name,
                last_name,
                admission_number,
                photo_url,
                session_name,
                term_name,
            ) in rows.all()
        }

    @staticmethod
    async def list_lines_batch(
        db: AsyncSession, tenant_id: uuid.UUID, card_ids: set[uuid.UUID]
    ) -> dict[uuid.UUID, list[ReportCardSubjectLine]]:
        if not card_ids:
            return {}
        rows = await db.execute(
            select(ReportCardSubjectLine)
            .where(
                ReportCardSubjectLine.tenant_id == tenant_id,
                ReportCardSubjectLine.report_card_id.in_(card_ids),
            )
            .order_by(
                ReportCardSubjectLine.report_card_id.asc(),
                ReportCardSubjectLine.subject_name.asc(),
            )
        )
        output: dict[uuid.UUID, list[ReportCardSubjectLine]] = {}
        for row in rows.scalars():
            output.setdefault(row.report_card_id, []).append(row)
        return output

    @staticmethod
    async def list_lines(
        db: AsyncSession,
        tenant_id: uuid.UUID,
        report_card_id: uuid.UUID,
    ) -> list[ReportCardSubjectLine]:
        return list(
            (
                await db.execute(
                    select(ReportCardSubjectLine)
                    .where(
                        ReportCardSubjectLine.tenant_id == tenant_id,
                        ReportCardSubjectLine.report_card_id == report_card_id,
                    )
                    .order_by(ReportCardSubjectLine.subject_name.asc())
                )
            ).scalars()
        )

    @staticmethod
    async def list_line_components_batch(
        db: AsyncSession,
        tenant_id: uuid.UUID,
        line_ids: list[uuid.UUID],
    ) -> dict[uuid.UUID, list[ReportCardSubjectComponent]]:
        if not line_ids:
            return {}
        rows = list(
            (
                await db.execute(
                    select(ReportCardSubjectComponent)
                    .where(
                        ReportCardSubjectComponent.tenant_id == tenant_id,
                        ReportCardSubjectComponent.report_card_subject_line_id.in_(line_ids),
                    )
                    .order_by(
                        ReportCardSubjectComponent.report_card_subject_line_id.asc(),
                        ReportCardSubjectComponent.position.asc(),
                    )
                )
            ).scalars()
        )
        output: dict[uuid.UUID, list[ReportCardSubjectComponent]] = {}
        for row in rows:
            output.setdefault(row.report_card_subject_line_id, []).append(row)
        return output

    @staticmethod
    async def list_current_drafts_for_class_period(
        db: AsyncSession,
        tenant_id: uuid.UUID,
        class_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> list[ReportCard]:
        """Return one current ranking representative per student.

        During correction/reissue a student may temporarily have both an official
        published version and a replacement draft. Ranking must include that student
        only once and use the replacement draft's new average, while published
        positions themselves remain immutable. The historical method name is kept
        because this repository call is the ranking source used by the service.
        """

        rows = list(
            (
                await db.execute(
                    select(ReportCard).where(
                        ReportCard.tenant_id == tenant_id,
                        ReportCard.class_id == class_id,
                        ReportCard.academic_session_id == academic_session_id,
                        ReportCard.academic_term_id == academic_term_id,
                        ReportCard.superseded_at.is_(None),
                        ReportCard.status.in_([ReportCardStatus.DRAFT, ReportCardStatus.PUBLISHED]),
                    )
                )
            ).scalars()
        )
        by_student: dict[uuid.UUID, ReportCard] = {}
        for card in rows:
            current = by_student.get(card.student_id)
            if current is None or card.status == ReportCardStatus.DRAFT:
                by_student[card.student_id] = card
        return list(by_student.values())

    @staticmethod
    async def list_current_cards_for_class_period(
        db: AsyncSession,
        tenant_id: uuid.UUID,
        class_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> list[ReportCard]:
        return list(
            (
                await db.execute(
                    select(ReportCard).where(
                        ReportCard.tenant_id == tenant_id,
                        ReportCard.class_id == class_id,
                        ReportCard.academic_session_id == academic_session_id,
                        ReportCard.academic_term_id == academic_term_id,
                        ReportCard.superseded_at.is_(None),
                    )
                )
            ).scalars()
        )

    @staticmethod
    async def mark_outdated_for_student_period(
        db: AsyncSession,
        tenant_id: uuid.UUID,
        student_id: uuid.UUID,
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> None:
        cards = list(
            (
                await db.execute(
                    select(ReportCard).where(
                        ReportCard.tenant_id == tenant_id,
                        ReportCard.student_id == student_id,
                        ReportCard.academic_session_id == academic_session_id,
                        ReportCard.academic_term_id == academic_term_id,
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
    async def save(db: AsyncSession, report_card: ReportCard) -> ReportCard:
        # Published issuance snapshots are immutable. Ranking refreshes may include a
        # published card as context, but they must never rewrite its stored rank.
        if report_card.status == ReportCardStatus.PUBLISHED:
            state = inspect(report_card)
            for field in ("position", "position_out_of"):
                history = state.attrs[field].history
                if history.has_changes() and history.deleted:
                    setattr(report_card, field, history.deleted[0])
        db.add(report_card)
        await db.flush()
        await db.refresh(report_card)
        return report_card
