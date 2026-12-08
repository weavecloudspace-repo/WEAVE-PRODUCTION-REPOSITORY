from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.queue import heavy_worker
from app.modules.bulk_imports import live_service
from app.modules.bulk_imports.models import ImportJobStatus
from app.modules.communications.notification_service import NotificationService


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "row_status, expected_status", [("created", "completed"), ("failed", "failed")]
)
async def test_legacy_queue_message_finishes_with_jobs_event_only(
    monkeypatch, row_status, expected_status
):
    tenant_id, actor_id, job_id = uuid4(), uuid4(), uuid4()
    job = SimpleNamespace(
        id=job_id,
        tenant_id=tenant_id,
        status=ImportJobStatus.PROCESSING,
        total_rows=1,
        processed_rows=1,
        successful_rows=int(row_status == "created"),
        failed_rows=int(row_status == "failed"),
        metadata_json={
            "notify_on_completion": True,
            "result_rows": [{"row_number": 2, "status": row_status}],
        },
    )
    db = SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock())

    @asynccontextmanager
    async def session():
        yield db

    async def update(*, db, import_job, job_update):
        for key, value in job_update.model_dump(exclude_unset=True).items():
            setattr(import_job, key, ImportJobStatus(value) if key == "status" else value)
        return import_job

    monkeypatch.setattr(heavy_worker, "AsyncSessionLocal", session)
    monkeypatch.setattr(
        live_service.ImportJobRepository, "get_job_by_id", AsyncMock(return_value=job)
    )
    monkeypatch.setattr(live_service.ImportJobRepository, "update_job", update)
    monkeypatch.setattr(
        live_service.TenantAdminRepository, "get_by_id", AsyncMock(return_value=object())
    )
    monkeypatch.setattr(
        live_service.TenantRepository, "get_by_id", AsyncMock(return_value=object())
    )
    monkeypatch.setattr(
        live_service.ImportStagedRowRepository,
        "list_by_job",
        AsyncMock(return_value=[SimpleNamespace(row_number=2)]),
    )
    monkeypatch.setattr(
        live_service.SubscriptionFeatureService, "invalidate_tenant_subscription_state", AsyncMock()
    )
    monkeypatch.setattr(live_service.AuthIdentityService, "invalidate_after_commit", AsyncMock())
    monkeypatch.setattr(
        live_service.RealtimePublisher, "publish_deferred_after_commit", AsyncMock()
    )
    monkeypatch.setattr(live_service.RealtimePublisher, "to_tenant_admins", AsyncMock())
    event = AsyncMock()
    monkeypatch.setattr(live_service.RealtimePublisher, "to_actor", event)
    inbox = AsyncMock()
    monkeypatch.setattr(NotificationService, "deliver_system_event", inbox)

    # Old messages may still have a true notification flag in Redis.
    outcome = await heavy_worker.process_bulk_import_job(
        {}, str(job_id), str(tenant_id), str(actor_id), True
    )
    assert outcome["status"] == expected_status
    assert db.commit.await_count == 2
    assert event.await_args.kwargs == {
        "event_type": f"bulk_import.{expected_status}",
        "actor_type": "tenant_admin",
        "actor_id": actor_id,
        "tenant_id": tenant_id,
        "data": {
            "job_id": str(job_id),
            "status": expected_status,
            "processed_rows": 1,
            "total_rows": 1,
        },
    }
    inbox.assert_not_awaited()
