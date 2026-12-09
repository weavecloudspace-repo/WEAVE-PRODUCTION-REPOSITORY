"""Native academic invalidation: exact scope, rollback and delivery ordering."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.modules.academic_sync import delivery
from app.modules.academic_sync.events import AcademicChange
from app.modules.academic_sync.generations import GLOBAL_GENERATION_KEY, generation_key
from app.modules.academic_sync.model_events import (
    CHANGE_KEY,
    GENERATION_KEY,
    checkpoint_nested,
    discard_on_rollback,
    queue_change,
    queue_orm_changes,
)
from app.modules.student_academics.models import StudentSubjectResult


def _score_change(tenant_id, class_id):
    return AcademicChange(
        tenant_id, frozenset({"results"}), class_id, uuid4(), uuid4(), uuid4()
    )


def test_score_change_rotates_only_affected_class():
    session = SimpleNamespace(info={})
    tenant_id, class_id, unrelated = uuid4(), uuid4(), uuid4()
    change = _score_change(tenant_id, class_id)
    queue_change(session, change)
    queue_change(session, change)
    assert session.info[GENERATION_KEY] == {
        generation_key(tenant_id, f"results:class:{class_id}")
    }
    assert generation_key(tenant_id, f"results:class:{unrelated}") not in session.info[
        GENERATION_KEY
    ]
    assert session.info[CHANGE_KEY] == {change}


def test_new_result_does_not_rotate_global_generation():
    tenant_id, class_id = uuid4(), uuid4()
    with Session() as session:
        session.add(
            StudentSubjectResult(
                tenant_id=tenant_id,
                class_id=class_id,
                student_id=uuid4(),
                academic_term_id=uuid4(),
                teacher_membership_id=uuid4(),
                status="draft",
            )
        )
        queue_orm_changes(session)
        assert GLOBAL_GENERATION_KEY not in session.info[GENERATION_KEY]
        assert session.info[GENERATION_KEY] == {
            generation_key(tenant_id, f"results:class:{class_id}")
        }


def test_nested_and_outer_rollbacks_discard_queued_changes():
    session = SimpleNamespace(info={})
    tenant_id = uuid4()
    first = _score_change(tenant_id, uuid4())
    second = _score_change(tenant_id, uuid4())
    queue_change(session, first)
    nested = SimpleNamespace(nested=True)
    checkpoint_nested(session, nested)
    queue_change(session, second)
    discard_on_rollback(session, nested)
    assert session.info[CHANGE_KEY] == {first}
    discard_on_rollback(session, SimpleNamespace(nested=False, parent=None))
    assert CHANGE_KEY not in session.info
    assert GENERATION_KEY not in session.info


@pytest.mark.asyncio
@pytest.mark.parametrize("available", [True, False])
async def test_realtime_only_follows_successful_invalidation(monkeypatch, available):
    session = SimpleNamespace(info={})
    change = _score_change(uuid4(), uuid4())
    queue_change(session, change)
    calls = []

    async def invalidate(keys):
        assert keys
        calls.append("invalidate")
        return available

    async def publish(changes, *, origin):
        assert changes == {change}
        calls.append("publish")

    monkeypatch.setattr(delivery, "invalidate_generations", invalidate)
    monkeypatch.setattr(delivery, "publish_academic_changes", publish)
    await delivery.flush_academic_changes(session)
    assert calls == (["invalidate", "publish"] if available else ["invalidate"])
    assert not delivery.has_pending_academic_changes(session)


@pytest.mark.asyncio
async def test_native_commit_failure_does_not_publish(monkeypatch):
    from app.core.cache.events import commit_with_cache_events

    session = SimpleNamespace(info={}, commit=AsyncMock(side_effect=RuntimeError("rollback")))
    queue_change(session, _score_change(uuid4(), uuid4()))
    publish = AsyncMock()
    monkeypatch.setattr(delivery, "publish_academic_changes", publish)
    with pytest.raises(RuntimeError, match="rollback"):
        await commit_with_cache_events(session)
    publish.assert_not_awaited()
