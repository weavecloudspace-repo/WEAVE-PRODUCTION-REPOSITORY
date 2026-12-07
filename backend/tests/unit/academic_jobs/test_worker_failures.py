"""Ensure durable failure classification and private worker telemetry."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException, status

from app.modules.academic_jobs import worker
from app.modules.subscriptions.service import SubscriptionFeatureService
from app.modules.subscriptions.subscription_enums import FeatureCode


@pytest.fixture
def handlers(monkeypatch):
    failure = AsyncMock(return_value=True)
    wake = AsyncMock()
    capture = Mock()
    monkeypatch.setattr(worker, "_mark_failed", failure)
    monkeypatch.setattr(worker, "_wake_next_schools", wake)
    monkeypatch.setattr(worker, "capture_exception", capture)
    return failure, wake, capture


@pytest.mark.asyncio
async def test_plan_downgrade_is_a_nonretryable_job_failure(monkeypatch, handlers):
    tenant_id, job_id = uuid4(), uuid4()
    failure, wake, capture = handlers
    check_feature = AsyncMock(
        return_value=SimpleNamespace(
            allowed=False,
            plan="private plan metadata",
            status=SimpleNamespace(value="private subscription status"),
            reason="private reason",
        )
    )
    monkeypatch.setattr(SubscriptionFeatureService, "check_feature", check_feature)

    async def step(tenant, job, revision):
        await worker.operations.ensure_entitlement(None, tenant)

    monkeypatch.setattr(worker, "_step", step)
    context = {}
    await worker.process_academic_job(context, str(tenant_id), str(job_id), 3)

    check_feature.assert_awaited_once_with(None, tenant_id, FeatureCode.BULK_ACADEMIC_OPERATIONS)
    failure.assert_awaited_once_with(
        tenant_id,
        job_id,
        3,
        message="Bulk academic operations are not available on your current plan.",
        retryable=False,
    )
    wake.assert_awaited_once_with(context)
    capture.assert_not_called()


@pytest.mark.asyncio
async def test_unexpected_worker_error_reports_stack_without_private_details(monkeypatch, handlers):
    tenant_id, job_id = uuid4(), uuid4()
    failure, wake, capture = handlers

    async def step(*_):
        try:
            raise ValueError("private academic data")
        except ValueError as cause:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"feature": "unrelated_feature", "message": "private detail"},
            ) from cause

    monkeypatch.setattr(worker, "_step", step)
    context = {}
    await worker.process_academic_job(context, str(tenant_id), str(job_id), 5)

    failure.assert_awaited_once_with(
        tenant_id,
        job_id,
        5,
        message="The job could not finish. Retry to resume the remaining records.",
        retryable=True,
    )
    wake.assert_awaited_once_with(context)
    capture.assert_called_once()
    safe_error = capture.call_args.args[0]
    assert str(safe_error) == "Unexpected academic job chunk failure"
    assert safe_error.__traceback__ is not None
    assert safe_error.__cause__ is None
    assert safe_error.__context__ is None
    assert capture.call_args.kwargs == {
        "tags": {"operation": "academic_job_chunk", "error_type": "HTTPException"}
    }
