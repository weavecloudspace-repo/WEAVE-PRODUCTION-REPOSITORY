"""Batch overview regression coverage: academic rules and bounded reads."""

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.core.exceptions import ConflictException
from app.modules.report_cards import cache as cache_module
from app.modules.report_cards import overview_batch as batch
from app.modules.report_cards.cache import ReportReadinessCache
from app.modules.report_cards.comment_models import TeacherCommentStatus
from app.modules.report_cards.readiness_service import (
    ReportReadinessService,
    StudentResultReadiness,
)
from app.modules.student_academics.curriculum_service import (
    CurriculumResolutionService,
    ResolvedCurriculumSubject,
)
from app.modules.student_academics.repository import StudentAcademicRepository


def _rows(*, scalars=(), rows=()):
    result = MagicMock()
    result.scalars.return_value = list(scalars)
    result.all.return_value = list(rows)
    return result


def _subject(elective=False):
    return ResolvedCurriculumSubject(
        curriculum_subject_id=uuid4(),
        subject_id=uuid4(),
        academic_level_department_id=None,
        is_elective=elective,
        elective_group_id=None,
        is_general=True,
    )


def _enrollment(student_id, class_id):
    return SimpleNamespace(id=uuid4(), student_id=student_id, class_id=class_id)


def _snapshot(percentage="70.00", complete=True):
    return StudentResultReadiness(
        expected_count=2,
        locked_count=2 if complete else 1,
        missing_subject_names=() if complete else ("Mathematics",),
        performance_percentage=Decimal(percentage) if complete else None,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("student_count", [1, 50])
async def test_cold_curriculum_and_missing_subject_queries_are_page_wide(
    monkeypatch, student_count
):
    tenant_id, session_id, term_id, class_id = (uuid4() for _ in range(4))
    students = {uuid4() for _ in range(student_count)}
    compulsory = _subject()
    elective = _subject(elective=True)
    participant = next(iter(students))
    enrollments = {key: _enrollment(key, class_id) for key in students}
    term = AsyncMock(return_value=SimpleNamespace(academic_session_id=session_id))
    curriculum = AsyncMock(return_value={class_id: [compulsory, elective]})
    score_batch = AsyncMock(return_value={})
    monkeypatch.setattr(CurriculumResolutionService, "_term", term)
    monkeypatch.setattr(CurriculumResolutionService, "resolve_classes_subjects", curriculum)
    monkeypatch.setattr(
        StudentAcademicRepository, "list_result_component_scores_batch", score_batch
    )
    db = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                _rows(rows=[(participant, elective.curriculum_subject_id)]),
                _rows(),
                _rows(rows=[(compulsory.subject_id, "English"), (elective.subject_id, "Music")]),
            ]
        )
    )

    snapshots = await batch._cold_snapshots(
        db, tenant_id, session_id, term_id, students, enrollments
    )

    assert set(snapshots) == students
    assert snapshots[participant].missing_subject_names == ("English", "Music")
    assert snapshots[participant].expected_count == 2
    assert all(
        snapshots[key].expected_count == 1 and snapshots[key].missing_subject_names == ("English",)
        for key in students - {participant}
    )
    assert all(not item.complete for item in snapshots.values())
    term.assert_awaited_once()
    curriculum.assert_awaited_once_with(
        db,
        tenant_id=tenant_id,
        class_ids={class_id},
        academic_term_id=term_id,
        skip_unresolvable=False,
    )
    score_batch.assert_awaited_once_with(db, tenant_id, [])
    assert db.execute.await_count == 3
    sql = str(db.execute.await_args_list[0].args[0])
    assert "student_assessment_scores.score IS NOT NULL" in sql
    assert "student_assessment_scores.tenant_id =" in sql
    for call in db.execute.await_args_list:
        assert tenant_id in call.args[0].compile().params.values()


@pytest.mark.asyncio
async def test_cold_weighted_performance_and_zero_scores(monkeypatch):
    tenant_id, session_id, term_id, student_id = (uuid4() for _ in range(4))
    first, second = _subject(), _subject()
    expected = AsyncMock(return_value={student_id: [first, second]})
    monkeypatch.setattr(batch, "_expected_curricula", expected)
    results = [
        SimpleNamespace(
            id=uuid4(),
            student_id=student_id,
            curriculum_subject_id=item.curriculum_subject_id,
            total_score=Decimal(score),
        )
        for item, score in [(first, "0"), (second, "75")]
    ]
    scores = {
        results[0].id: [(SimpleNamespace(id=uuid4(), maximum_score=Decimal("50")), None)],
        results[1].id: [(SimpleNamespace(id=uuid4(), maximum_score=Decimal("100")), None)],
    }
    score_batch = AsyncMock(return_value=scores)
    monkeypatch.setattr(
        StudentAcademicRepository, "list_result_component_scores_batch", score_batch
    )
    db = SimpleNamespace(execute=AsyncMock(return_value=_rows(scalars=results)))

    snapshots = await batch._cold_snapshots(db, tenant_id, session_id, term_id, {student_id}, {})

    assert snapshots[student_id].complete
    assert snapshots[student_id].performance_percentage == Decimal("50.00")
    assert snapshots[student_id].ready
    score_batch.assert_awaited_once_with(db, tenant_id, results)
    db.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_comment_override_precedence_and_stale_comment_batch_update():
    tenant_id, session_id, term_id, class_id, teacher_id = (uuid4() for _ in range(5))
    valid, stale, incomplete, overridden, missing, wrong_teacher = (uuid4() for _ in range(6))
    students = [valid, stale, incomplete, overridden, missing, wrong_teacher]
    enrollments = {key: _enrollment(key, class_id) for key in students}
    classroom = SimpleNamespace(id=class_id, teacher_membership_id=teacher_id)

    def comment(key, average="70.00", teacher=teacher_id):
        return SimpleNamespace(
            student_id=key,
            student_enrollment_id=enrollments[key].id,
            class_id=class_id,
            teacher_membership_id=teacher,
            average_snapshot=Decimal(average),
            grade_snapshot="A",
            status=TeacherCommentStatus.SUBMITTED,
        )

    valid_comment = comment(valid)
    stale_comment = comment(stale, "69")
    incomplete_comment = comment(incomplete)
    old_teacher_comment = comment(wrong_teacher, teacher=uuid4())
    admin_id = uuid4()
    override = SimpleNamespace(
        student_id=overridden,
        admin_id=admin_id,
        student_enrollment_id=enrollments[overridden].id,
        class_id=class_id,
    )
    prior_override = SimpleNamespace(**(vars(override) | {"admin_id": uuid4()}))
    moved_override = SimpleNamespace(**(vars(override) | {"class_id": uuid4()}))
    snapshots = {key: _snapshot(complete=key not in {incomplete, overridden}) for key in students}
    db = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                _rows(scalars=[classroom]),
                _rows(scalars=[moved_override, override, prior_override]),
                _rows(
                    scalars=[valid_comment, stale_comment, incomplete_comment, old_teacher_comment]
                ),
            ]
        ),
        add_all=MagicMock(),
        flush=AsyncMock(),
    )

    statuses, override_authors = await batch._teacher_statuses(
        db,
        tenant_id,
        session_id,
        term_id,
        snapshots,
        enrollments,
    )

    assert statuses[valid] == statuses[overridden] == "submitted_or_overridden"
    assert override_authors == {overridden: admin_id}
    override_query = str(db.execute.await_args_list[1].args[0])
    assert "withdrawn_at IS NULL" in override_query
    assert "created_at DESC" in override_query and "id DESC" in override_query
    assert all(
        statuses[key] == "needs_review" for key in [stale, incomplete, missing, wrong_teacher]
    )
    assert stale_comment.status == incomplete_comment.status == TeacherCommentStatus.NEEDS_REVIEW
    assert valid_comment.status == old_teacher_comment.status == TeacherCommentStatus.SUBMITTED
    assert set(map(id, db.add_all.call_args.args[0])) == {
        id(stale_comment),
        id(incomplete_comment),
    }
    db.flush.assert_awaited_once()
    assert db.execute.await_count == 3


def test_principal_default_range_validation_and_zero_percent():
    snapshot = _snapshot(percentage="0")
    default = SimpleNamespace(
        minimum_score=Decimal("0"), maximum_score=Decimal("49"), is_default=True
    )
    alternate = SimpleNamespace(
        minimum_score=Decimal("0"), maximum_score=Decimal("49"), is_default=False
    )
    overlap = SimpleNamespace(
        minimum_score=Decimal("0"), maximum_score=Decimal("60"), is_default=True
    )
    assert batch._principal_available(snapshot, [default, alternate])
    assert not batch._principal_available(snapshot, [])
    assert not batch._principal_available(_snapshot(complete=False), [default])
    with pytest.raises(ConflictException, match="exactly one default"):
        batch._principal_available(snapshot, [alternate])
    with pytest.raises(ConflictException, match="Overlapping"):
        batch._principal_available(snapshot, [default, overlap])


@pytest.mark.asyncio
async def test_mixed_cache_hits_compute_only_misses(monkeypatch):
    tenant_id, session_id, term_id, hit, miss, malformed = (uuid4() for _ in range(6))
    cached_snapshot = _snapshot(percentage="0")
    miss_snapshot = _snapshot(complete=False)
    get_many = AsyncMock(
        return_value={
            hit: ReportReadinessService.snapshot_payload(cached_snapshot),
            malformed: {"performance_percentage": "invalid"},
        }
    )
    set_many = AsyncMock()
    enrollments = AsyncMock(return_value={})
    cold = AsyncMock(return_value={miss: miss_snapshot, malformed: miss_snapshot})
    admin_id = uuid4()
    statuses = AsyncMock(
        return_value=(
            {hit: "submitted_or_overridden", miss: "submitted_or_overridden", malformed: "missing"},
            {hit: admin_id, miss: uuid4()},
        )
    )
    monkeypatch.setattr(ReportReadinessCache, "get_many", get_many)
    monkeypatch.setattr(ReportReadinessCache, "set_many", set_many)
    monkeypatch.setattr(batch, "_enrollments", enrollments)
    monkeypatch.setattr(batch, "_cold_snapshots", cold)
    monkeypatch.setattr(batch, "_teacher_statuses", statuses)
    db = SimpleNamespace(execute=AsyncMock(return_value=_rows()))
    actor = SimpleNamespace(tenant_id=tenant_id, id=admin_id)

    output = await batch.ReportOverviewBatch.resolve(
        db,
        actor,
        student_ids={hit, miss, malformed},
        academic_session_id=session_id,
        academic_term_id=term_id,
    )

    assert output[hit].result == cached_snapshot
    assert output[hit].admin_commented is True
    assert output[miss].admin_commented is output[malformed].admin_commented is False
    assert output[miss].result == output[malformed].result == miss_snapshot
    assert cold.await_args.args[4] == {miss, malformed}
    assert set(set_many.await_args.args[0]) == {miss, malformed}
    get_many.assert_awaited_once()
    set_many.assert_awaited_once()
    enrollments.assert_awaited_once()
    statuses.assert_awaited_once()
    assert db.execute.await_count == 1


@pytest.mark.asyncio
async def test_cache_batch_keeps_keys_ttl_and_fail_open(monkeypatch):
    tenant_id, session_id, term_id, first, second = (uuid4() for _ in range(5))
    pipeline = MagicMock()
    pipeline.execute = AsyncMock()
    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=pipeline)
    context.__aexit__ = AsyncMock(return_value=False)
    redis = MagicMock()
    redis.pipeline.return_value = context
    redis.mget = AsyncMock(return_value=['{"expected_count":2}', "broken-json"])
    monkeypatch.setattr(cache_module, "get_redis", lambda: redis)
    scope = {
        "tenant_id": tenant_id,
        "academic_session_id": session_id,
        "academic_term_id": term_id,
    }
    cached = await ReportReadinessCache.get_many(student_ids={first, second}, **scope)
    assert cached == {min(first, second): {"expected_count": 2}}
    await ReportReadinessCache.set_many({first: {"expected_count": 2}}, **scope)
    assert pipeline.set.call_args.args[0] == cache_module._context_key(student_id=first, **scope)
    assert pipeline.set.call_args.kwargs["ex"] == cache_module.READINESS_CACHE_TTL_SECONDS
    pipeline.execute.assert_awaited_once()
    redis.mget.side_effect = RuntimeError("Redis unavailable")
    assert await ReportReadinessCache.get_many(student_ids={first}, **scope) == {}
    pipeline.execute.side_effect = RuntimeError("Redis unavailable")
    await ReportReadinessCache.set_many({first: {"expected_count": 2}}, **scope)


@pytest.mark.asyncio
async def test_empty_page_skips_all_io():
    db = SimpleNamespace(execute=AsyncMock())
    assert (
        await batch.ReportOverviewBatch.resolve(
            db,
            SimpleNamespace(),
            student_ids=set(),
            academic_session_id=uuid4(),
            academic_term_id=uuid4(),
        )
        == {}
    )
    db.execute.assert_not_awaited()
