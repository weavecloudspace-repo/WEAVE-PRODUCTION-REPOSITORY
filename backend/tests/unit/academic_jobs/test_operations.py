from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql

from app.core.exceptions import BadRequestException
from app.modules.academic_jobs import operations
from app.modules.report_cards.bulk_service import BulkReportCardService
from app.modules.report_cards.models import ReportCardStatus
from app.modules.report_cards.repository import ReportCardRepository
from app.modules.report_cards.school_stamp import StampSnapshot
from app.modules.report_cards.service import ReportCardService
from app.modules.student_academics import bulk_results_router as results
from app.modules.student_academics.models import AcademicResultStatus
from app.modules.student_academics.service import StudentAcademicService


def scope():
    return {
        "class_id": uuid4(),
        "academic_session_id": uuid4(),
        "academic_term_id": uuid4(),
    }


def session():
    return SimpleNamespace(
        begin_nested=MagicMock(return_value=AsyncMock()),
        commit=AsyncMock(),
        scalar=AsyncMock(),
        scalars=AsyncMock(),
    )


def result_action(period):
    return operations.validate_payload(
        "result.transition",
        {
            **period,
            "target_status": "submitted",
            "confirmation": "BULK_TRANSITION_RESULTS",
        },
    )


def test_job_generation_rejects_single_student_or_unverified_args():
    period = scope()
    with pytest.raises(BadRequestException, match="requires a class"):
        operations.validate_payload(
            "report.generate", {**period, "student_id": uuid4(), "class_id": None}
        )
    with pytest.raises(BadRequestException, match="Invalid details"):
        operations.validate_payload("report.publish", {**period, "confirmation": "no"})
    with pytest.raises(BadRequestException, match="Unknown academic job"):
        operations.validate_payload("report.regenerate", period)


@pytest.mark.asyncio
async def test_results_snapshot_uses_same_tenant_and_class_session_term_and_assignment(monkeypatch):
    db, tenant_id, target_id, assignment_id = session(), uuid4(), uuid4(), uuid4()
    period = scope()
    payload = result_action({**period, "teacher_assignment_id": assignment_id})
    db.scalar.return_value = period["class_id"]
    db.scalars.return_value = SimpleNamespace(all=lambda: [target_id])
    monkeypatch.setattr(operations, "ensure_entitlement", AsyncMock())
    validate = AsyncMock()
    monkeypatch.setattr(results.BulkResultLifecycleService, "_validate_period", validate)

    returned = await operations.select_targets(
        db, SimpleNamespace(tenant_id=tenant_id), "result.transition", payload
    )

    assert returned == [target_id]
    validate.assert_awaited_once_with(db, tenant_id, payload)
    stmt = db.scalars.await_args.args[0].compile(dialect=postgresql.dialect())
    query = str(stmt)
    assert "SELECT public.student_subject_results.id" in query
    for field in (
        "tenant_id",
        "class_id",
        "academic_session_id",
        "academic_term_id",
        "teacher_assignment_id",
        "status",
    ):
        assert f"student_subject_results.{field} =" in query
    assert {
        tenant_id,
        assignment_id,
        *period.values(),
        AcademicResultStatus.DRAFT,
    }.issubset(stmt.params.values())
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_result_chunk_accounts_for_no_longer_eligible_targets(monkeypatch):
    db, tenant_id, missing_id = session(), uuid4(), uuid4()
    actor = SimpleNamespace(tenant_id=tenant_id)
    period = scope()
    payload = result_action(period)
    load = AsyncMock(return_value=[])
    monkeypatch.setattr(operations, "ensure_entitlement", AsyncMock())
    monkeypatch.setattr(results, "acquire_academic_lifecycle_lock", AsyncMock())
    monkeypatch.setattr(results.TMAAcademicGuard, "lock", AsyncMock())
    monkeypatch.setattr(results.BulkResultLifecycleService, "_validate_period", AsyncMock())
    monkeypatch.setattr(results.BulkResultLifecycleService, "_load_scope", load)

    outcome = await operations.execute_batch(db, actor, "result.transition", payload, [missing_id])

    assert outcome == {missing_id: "Result no longer matches this job scope or status."}
    assert load.await_args.kwargs["target_ids"] == [missing_id]
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_result_worker_does_not_swallow_infrastructure_failure(monkeypatch):
    db, tenant_id, target_id = session(), uuid4(), uuid4()
    actor = SimpleNamespace(tenant_id=tenant_id)
    payload = result_action(scope())
    result = SimpleNamespace(id=target_id, status=AcademicResultStatus.DRAFT)
    monkeypatch.setattr(operations, "ensure_entitlement", AsyncMock())
    monkeypatch.setattr(results, "acquire_academic_lifecycle_lock", AsyncMock())
    monkeypatch.setattr(results.TMAAcademicGuard, "lock", AsyncMock())
    monkeypatch.setattr(results.BulkResultLifecycleService, "_validate_period", AsyncMock())
    monkeypatch.setattr(
        results.BulkResultLifecycleService, "_load_scope", AsyncMock(return_value=[result])
    )
    monkeypatch.setattr(
        StudentAcademicService,
        "_ensure_forward_result_transition",
        MagicMock(side_effect=RuntimeError("database unavailable")),
    )

    with pytest.raises(RuntimeError, match="database unavailable"):
        await operations.execute_batch(db, actor, "result.transition", payload, [target_id])
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_generation_preserves_scope_and_defers_ranking_to_finalization(monkeypatch):
    db, actor = session(), SimpleNamespace(tenant_id=uuid4())
    period = scope()
    first, second = uuid4(), uuid4()
    payload = operations.validate_payload("report.generate", period)
    generate = AsyncMock(side_effect=[(object(), True), BadRequestException("No locked results.")])
    lock = AsyncMock()
    ranks = AsyncMock()
    monkeypatch.setattr(operations, "ensure_entitlement", AsyncMock())
    monkeypatch.setattr(ReportCardService, "generate_or_refresh_for_student", generate)
    monkeypatch.setattr(ReportCardService, "_lock_academic_evidence", lock)
    monkeypatch.setattr(ReportCardService, "_apply_class_positions", ranks)

    refreshed = set()
    journal = {}
    outcomes = await operations.execute_batch(
        db,
        actor,
        "report.generate",
        payload,
        [first, second],
        refreshed_targets=refreshed,
        undo_evidence=journal,
    )
    assert outcomes == {first: None, second: "No locked results."}
    assert refreshed == {first} and not journal
    for call in generate.await_args_list:
        assert call.kwargs["expected_class_id"] == period["class_id"]
        assert call.kwargs["academic_session_id"] == period["academic_session_id"]
        assert call.kwargs["academic_term_id"] == period["academic_term_id"]
    ranks.assert_not_awaited()

    await operations.finalize_job(db, actor, "report.generate", payload)
    lock.assert_awaited_once_with(db, actor.tenant_id)
    ranks.assert_awaited_once_with(
        db,
        actor.tenant_id,
        period["class_id"],
        period["academic_session_id"],
        period["academic_term_id"],
    )
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_publish_chunk_does_not_run_on_stale_class_or_commit(monkeypatch):
    db, actor = session(), SimpleNamespace(id=uuid4(), tenant_id=uuid4())
    period = scope()
    payload = operations.validate_payload(
        "report.publish", {**period, "confirmation": "BULK_PUBLISH_REPORT_CARDS"}
    )
    in_scope, moved = uuid4(), uuid4()
    original = SimpleNamespace(
        id=in_scope, status=ReportCardStatus.DRAFT, superseded_at=None, **period
    )
    moved_card = SimpleNamespace(
        id=moved,
        status=ReportCardStatus.DRAFT,
        superseded_at=None,
        **{**period, "class_id": uuid4()},
    )
    publish = AsyncMock()
    db.flush = AsyncMock()
    audit = AsyncMock()
    monkeypatch.setattr(operations, "ensure_entitlement", AsyncMock())
    monkeypatch.setattr(ReportCardService, "_lock_academic_evidence", AsyncMock())
    monkeypatch.setattr(
        ReportCardRepository, "get_by_id", AsyncMock(side_effect=[original, moved_card])
    )
    monkeypatch.setattr(ReportCardService, "publish", publish)
    monkeypatch.setattr(BulkReportCardService, "_scope_cards", AsyncMock(return_value=[]))
    reconcile = AsyncMock()
    monkeypatch.setattr(
        "app.modules.report_cards.bulk_service.PublicationRanks.reconcile", reconcile
    )
    monkeypatch.setattr(BulkReportCardService, "_audit", audit)

    stamp = StampSnapshot(asset_id=uuid4())
    outcomes = await operations.execute_batch(
        db, actor, "report.publish", payload, [in_scope, moved], stamp=stamp
    )

    assert outcomes[in_scope] is None
    assert outcomes[moved] == "Report card no longer matches this job scope."
    publish.assert_awaited_once_with(
        db, actor, in_scope, commit=False, stamp=stamp, defer_batch_ranking=True
    )
    reconcile.assert_awaited_once()
    assert reconcile.await_args.kwargs["batch_ids"] == {in_scope}
    assert audit.await_args.kwargs["action"] == "bulk_publish"
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "status", "expected_reason"),
    [
        ("report.archive", ReportCardStatus.PUBLISHED, "Published report revisions are immutable"),
        ("report.reopen", ReportCardStatus.PUBLISHED, "Only archived drafts can be reopened"),
    ],
)
async def test_report_lifecycle_chunk_never_mutates_published_card(
    monkeypatch,
    kind,
    status,
    expected_reason,
):
    db, actor = session(), SimpleNamespace(id=uuid4(), tenant_id=uuid4())
    period = scope()
    kind_suffix = kind.split(".")[-1].upper()
    payload = operations.validate_payload(
        kind,
        {
            **period,
            "confirmation": f"BULK_{kind_suffix}_REPORT_CARDS",
            "reason": "Correct assessment metadata",
        },
    )
    target = uuid4()
    report = SimpleNamespace(id=target, status=status, superseded_at=None, **period)
    save, audit = AsyncMock(), AsyncMock()
    monkeypatch.setattr(operations, "ensure_entitlement", AsyncMock())
    monkeypatch.setattr(
        "app.modules.report_cards.bulk_service.acquire_academic_lifecycle_lock", AsyncMock()
    )
    monkeypatch.setattr(ReportCardRepository, "get_by_id", AsyncMock(return_value=report))
    monkeypatch.setattr(ReportCardRepository, "save", save)
    monkeypatch.setattr(BulkReportCardService, "_audit", audit)

    outcomes = await operations.execute_batch(db, actor, kind, payload, [target])

    assert expected_reason in outcomes[target]
    assert report.status == ReportCardStatus.PUBLISHED
    save.assert_not_awaited()
    audit.assert_not_awaited()
    db.commit.assert_not_awaited()
