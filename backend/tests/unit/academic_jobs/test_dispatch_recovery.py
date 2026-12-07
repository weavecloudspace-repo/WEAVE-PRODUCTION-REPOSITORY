from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from arq.constants import result_key_prefix

from app.modules.academic_jobs import dispatch as transport


@pytest.mark.parametrize("legacy_result", [False, True])
async def test_recover_only_bypasses_an_old_terminal_delivery(monkeypatch, legacy_result):
    tenant_id, job_id = uuid4(), uuid4()
    pool = AsyncMock()
    pool.enqueue_job.return_value = None  # ARQ deduplication
    pool.exists.return_value = legacy_result
    monkeypatch.setattr(transport, "time", lambda: 120)
    await transport.dispatch(tenant_id, job_id, 4, pool=pool, recover=True)

    base = f"academic:{job_id}:4"
    pool.exists.assert_awaited_once_with(result_key_prefix + base)
    calls = pool.enqueue_job.await_args_list
    assert [call.kwargs["_job_id"] for call in calls] == (
        [base, f"{base}:recover:2"] if legacy_result else [base]
    )
    assert all(
        call.args == ("process_academic_job", str(tenant_id), str(job_id), 4) for call in calls
    )
