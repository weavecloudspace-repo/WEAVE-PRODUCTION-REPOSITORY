"""Published class positions, evidence copies, and teacher metrics on PostgreSQL."""

from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import event, select

from app.core.exceptions import ConflictException
from app.modules.metrics.service import MetricsService
from app.modules.report_cards import rank_reissue
from app.modules.report_cards.bulk_schemas import ReportCardBulkPublishRequest
from app.modules.report_cards.bulk_service import BulkReportCardService
from app.modules.report_cards.models import ReportCard, ReportCardStatus
from app.modules.report_cards.repository import ReportCardRepository
from app.modules.report_cards.service import ReportCardService
from app.modules.student_academics.models import (
    AcademicResultStatus,
    StudentAssessmentScore,
    StudentSubjectResult,
)
from app.shared.mixins import utc_now
from tests.integration.tma.test_comment_authoritative_transactions import seed_locked
from tests.integration.tma.test_report_publication_integrity import save_comment


def scope(w):
    return dict(
        class_id=w.rooms[0].id, academic_session_id=w.session.id, academic_term_id=w.term.id
    )


async def add_peer(w, grade, score, status=AcademicResultStatus.LOCKED):
    person, enrollment = await w.student()
    now = utc_now()
    result = await w.add(
        StudentSubjectResult(
            tenant_id=w.tenant.id,
            student_id=person.id,
            student_enrollment_id=enrollment.id,
            subject_id=w.subject.id,
            teacher_membership_id=w.teachers[0].id,
            teacher_assignment_id=w.teaching[0].id,
            curriculum_subject_id=w.cs.id,
            grading_scale_id=grade.id,
            assessment_scheme_id=w.scheme.id,
            grade="A",
            total_score=Decimal(score),
            status=status,
            recorded_by_actor_type="teacher",
            recorded_by_actor_id=w.teachers[0].id,
            submitted_at=now,
            submitted_by_actor_type="teacher",
            submitted_by_actor_id=w.teachers[0].id,
            approved_at=now,
            approved_by_admin_id=w.admin.id,
            locked_at=now,
            locked_by_admin_id=w.admin.id,
            **scope(w),
        )
    )
    await w.add(
        StudentAssessmentScore(
            tenant_id=w.tenant.id,
            student_subject_result_id=result.id,
            assessment_component_id=w.component.id,
            score=Decimal(score),
        )
    )
    return person


async def current(w, student):
    return await ReportCardRepository.get_current_published(
        w.db, w.tenant.id, student.id, w.session.id, w.term.id
    )


@pytest.mark.parametrize("bulk", [False, True])
async def test_third_to_first_reissues_only_changed_peers_and_preserves_other_drafts(
    tma_world, bulk, monkeypatch
):
    w = tma_world
    john, _, grade = await seed_locked(w)
    david, sarah, mary = [await add_peer(w, grade, mark) for mark in (18, 17, 14)]
    drafts = []
    for person in (john, david, sarah, mary):
        await save_comment(w, person.id)
        drafts.append(
            await ReportCardService.generate_for_student(
                w.db,
                w.admin,
                student_id=person.id,
                academic_session_id=w.session.id,
                academic_term_id=w.term.id,
                principal_comment="Keep the issued comment.",
            )
        )
    for item in drafts:
        await ReportCardService.publish(w.db, w.admin, item.id)
    original = await ReportCardService.get(w.db, w.admin, drafts[1].id)
    assert original.position == 1
    pending = await ReportCardService.regenerate(w.db, w.admin, original.id)
    private = await w.db.get(ReportCard, pending.id)
    private.average_score = Decimal(100)
    private.principal_comment = "Not approved for release."
    result = await w.db.scalar(
        select(StudentSubjectResult).where(StudentSubjectResult.student_id == john.id)
    )
    score = await w.db.scalar(
        select(StudentAssessmentScore).where(
            StudentAssessmentScore.student_subject_result_id == result.id
        )
    )
    score.score = result.total_score = Decimal(19)
    await w.db.flush()
    await save_comment(w, john.id)
    revision = await ReportCardService.regenerate(w.db, w.admin, drafts[0].id)
    with pytest.raises(ConflictException) as review:
        await ReportCardService.publish(w.db, w.admin, revision.id)
    impact = review.value.payload
    assert impact["conflict_code"] == "report_rank_confirmation"
    assert impact["affected_count"] == 2 and impact["position"] == 1
    assert (await current(w, john)).position == 3
    if bulk:
        response = await BulkReportCardService.publish(
            w.db,
            w.admin,
            ReportCardBulkPublishRequest(**scope(w), confirmation="BULK_PUBLISH_REPORT_CARDS"),
            target_ids=[revision.id],
        )
        assert response.processed == 1
    else:
        with pytest.raises(ConflictException):
            await ReportCardService.publish(w.db, w.admin, revision.id, rank_confirmation="0" * 64)
        with monkeypatch.context() as mp:
            mp.setattr(
                rank_reissue, "_copy_evidence", AsyncMock(side_effect=RuntimeError("copy failed"))
            )
            with pytest.raises(RuntimeError, match="copy failed"):
                async with w.db.begin_nested():
                    await ReportCardService.publish(
                        w.db,
                        w.admin,
                        revision.id,
                        rank_confirmation=impact["rank_confirmation"],
                        commit=False,
                    )
        assert (await current(w, david)).id == original.id
        assert (await current(w, john)).position == 3
        await ReportCardService.publish(
            w.db, w.admin, revision.id, rank_confirmation=impact["rank_confirmation"]
        )
    latest = [await current(w, student) for student in (john, david, sarah, mary)]
    assert [row.position for row in latest] == [1, 2, 3, 4]
    assert all(row.position_out_of == 4 for row in latest)
    assert latest[3].id == drafts[3].id
    assert latest[1].replaces_report_card_id == original.id
    assert latest[2].replaces_report_card_id == drafts[2].id
    copy = await ReportCardService.get(w.db, w.admin, latest[1].id)
    assert copy.principal_comment == original.principal_comment
    assert copy.class_teacher_comment == original.class_teacher_comment
    assert copy.average_score == original.average_score == 90
    assert copy.lines[0].id != original.lines[0].id
    assert copy.lines[0].components == original.lines[0].components
    assert copy.lines[0].components[0].score == 18
    await w.db.refresh(private)
    assert private.status == ReportCardStatus.DRAFT and private.version > copy.version
    assert private.principal_comment == "Not approved for release."
    old = await w.db.get(ReportCard, original.id, populate_existing=True)
    assert old.position == 1 and old.superseded_at is not None


@pytest.mark.parametrize("size", [1, 24])
async def test_rank_reissue_uses_bounded_sql_for_tied_peers(tma_world, size):
    w = tma_world

    async def add_card(mark, status):
        person, _ = await w.student()
        return await w.add(
            ReportCard(
                tenant_id=w.tenant.id,
                student_id=person.id,
                total_score=mark,
                average_score=mark,
                generated_by_actor_type="tenant_admin",
                generated_by_actor_id=w.admin.id,
                position=1,
                position_out_of=size + 1,
                status=status,
                published_at=utc_now() if status == ReportCardStatus.PUBLISHED else None,
                published_by=w.admin.id if status == ReportCardStatus.PUBLISHED else None,
                **scope(w),
            )
        )

    draft = await add_card(95, ReportCardStatus.DRAFT)
    peers = [await add_card(80, ReportCardStatus.PUBLISHED) for _ in range(size)]
    ranks = rank_reissue.PublicationRanks([draft, *peers])
    conn = (await w.db.connection()).sync_connection
    statements = []

    def record(_conn, _cursor, statement, *args):
        statements.append(statement.split()[0])

    event.listen(conn, "before_cursor_execute", record)
    try:
        await ranks.reconcile(
            w.db, w.admin, draft, utc_now(), confirmation=None, batch_ids={draft.id}
        )
        await w.db.flush()
    finally:
        event.remove(conn, "before_cursor_execute", record)
    assert statements.count("SELECT") == 1
    assert len(statements) <= 9, statements
    assert all(ranks.official[peer.student_id].position == 2 for peer in peers)


async def test_teacher_submission_progress_and_locked_performance(tma_world, monkeypatch):
    w = tma_world
    _, _, grade = await seed_locked(w)
    for status, mark in [
        (AcademicResultStatus.DRAFT, 14),
        (AcademicResultStatus.SUBMITTED, 17),
        (AcademicResultStatus.APPROVED, 18),
    ]:
        await add_peer(w, grade, mark, status)

    async def uncached(key, fetcher):
        return await fetcher()

    monkeypatch.setattr(MetricsService, "_cached_dashboard", uncached)
    dashboard = await MetricsService.teacher_dashboard(w.db, w.teachers[0].id, w.tenant.id)
    assert dashboard.stats["result_rows_submitted"] == 3
    assert dashboard.stats["result_rows_locked"] == 1
    assert dashboard.stats["pending_score_rows"] == 1
    assert dashboard.stats["result_completion_percent"] == 75
    assert [point.value for point in dashboard.charts["performance_trend"]] == [15]
    assert sum(point.value for point in dashboard.charts["grade_distribution"]) == 1
    other = await MetricsService.teacher_dashboard(w.db, w.teachers[1].id, w.tenant.id)
    assert not other.charts["performance_trend"]
