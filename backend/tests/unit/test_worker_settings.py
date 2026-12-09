from __future__ import annotations

from unittest.mock import AsyncMock, Mock

import pytest

from app.config.settings import Settings, settings
from app.core.queue import general_worker, heavy_worker
from app.core.queue.arq import GENERAL_QUEUE_NAME, HEAVY_QUEUE_NAME
from app.core.queue.general_worker import WorkerSettings as GeneralWorkerSettings
from app.core.queue.heavy_worker import WorkerSettings as HeavyWorkerSettings


def _function_names(worker_settings) -> set[str]:
    return {
        (getattr(function, "name", None) or function.__name__)
        for function in worker_settings.functions
    }


def test_general_worker_registration_imports_cleanly() -> None:
    assert GeneralWorkerSettings.queue_name == GENERAL_QUEUE_NAME
    assert _function_names(GeneralWorkerSettings) == {
        "process_email_outbox_batch",
        "process_attendance_retention_job",
        "process_subscription_lifecycle_job",
        "process_pending_payment_reconciliation_job",
    }
    assert GeneralWorkerSettings.cron_jobs
    assert GeneralWorkerSettings.max_jobs == 3
    assert GeneralWorkerSettings.health_check_key


def test_heavy_worker_registration_imports_cleanly() -> None:
    assert HeavyWorkerSettings.queue_name == HEAVY_QUEUE_NAME
    assert _function_names(HeavyWorkerSettings) == {
        "process_academic_job",
        "process_bulk_import_job",
        "process_session_progression_job",
        "process_cbt_result_rollback_job",
        "process_tma_cancellation_job",
        "process_tma_zero_grading_job",
    }
    assert HeavyWorkerSettings.max_jobs == settings.HEAVY_WORKER_MAX_JOBS
    assert Settings.model_fields["HEAVY_WORKER_MAX_JOBS"].default == 1
    assert HeavyWorkerSettings.job_timeout == 3600
    assert HeavyWorkerSettings.health_check_key


@pytest.mark.asyncio
@pytest.mark.parametrize("module", [general_worker, heavy_worker])
async def test_worker_initializes_and_closes_shared_redis(monkeypatch, module):
    connect = AsyncMock()
    close = AsyncMock()
    dispose = AsyncMock()
    flush = AsyncMock()
    monkeypatch.setattr(module, "connect_redis", connect)
    monkeypatch.setattr(module, "close_redis", close)
    monkeypatch.setattr(module, "initialize_sentry", Mock())
    monkeypatch.setattr(module, "engine", Mock(dispose=dispose))
    monkeypatch.setattr(module, "flush_sentry", flush)

    await module.WorkerSettings.on_startup({})
    connect.assert_awaited_once_with()
    await module.WorkerSettings.on_shutdown({})
    close.assert_awaited_once_with()
    dispose.assert_awaited_once_with()
    flush.assert_awaited_once_with()
