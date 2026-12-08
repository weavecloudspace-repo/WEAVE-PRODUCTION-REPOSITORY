from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.modules.communications.enums import (
    CommunicationActorType,
    NotificationSourceType,
    NotificationStatus,
)
from app.modules.communications.models import NotificationDelivery
from app.modules.communications.notification_service import NotificationService
from app.modules.communications.recipient_resolver import ResolvedRecipient


def _db_stub() -> SimpleNamespace:
    return SimpleNamespace(info={})


@pytest.mark.asyncio
async def test_notification_status_mutation_is_recipient_scoped(monkeypatch) -> None:
    actor = SimpleNamespace(id=uuid.uuid4(), tenant_id=uuid.uuid4())
    delivery = NotificationDelivery(
        tenant_id=actor.tenant_id,
        recipient_actor_type=CommunicationActorType.TENANT_ADMIN,
        recipient_actor_id=actor.id,
        source_type=NotificationSourceType.SYSTEM_EVENT,
        source_id=uuid.uuid4(),
        title="Bulk import completed",
        preview="10 rows imported.",
    )
    db = _db_stub()

    async def get_notification_for_actor(_db, **kwargs):
        assert kwargs["actor_type"] == CommunicationActorType.TENANT_ADMIN
        assert kwargs["actor_id"] == actor.id
        return delivery

    async def save(_db, row):
        return row

    monkeypatch.setattr(
        "app.modules.communications.notification_service.CommunicationRepository.get_notification_for_actor",
        get_notification_for_actor,
    )
    monkeypatch.setattr(
        "app.modules.communications.notification_service.CommunicationRepository.save",
        save,
    )
    monkeypatch.setattr(
        "app.modules.communications.notification_service.actor_type_for",
        lambda _actor: CommunicationActorType.TENANT_ADMIN,
    )
    monkeypatch.setattr(
        "app.modules.communications.notification_service.actor_tenant_id",
        lambda item: item.tenant_id,
    )

    updated = await NotificationService.update_status(
        db,
        actor=actor,
        notification_id=uuid.uuid4(),
        status=NotificationStatus.ACKNOWLEDGED,
    )

    assert updated.status == NotificationStatus.ACKNOWLEDGED
    assert updated.read_at is not None
    assert updated.acknowledged_at is not None
    queued = db.info["weave_pending_realtime_messages"]
    assert len(queued) == 1
    assert queued[0].event.type == "notification.updated"
    assert queued[0].event.data["source_type"] == "system_event"


@pytest.mark.asyncio
async def test_notification_dismissal_does_not_destroy_source(monkeypatch) -> None:
    actor = SimpleNamespace(id=uuid.uuid4(), tenant_id=uuid.uuid4())
    delivery = NotificationDelivery(
        tenant_id=actor.tenant_id,
        recipient_actor_type=CommunicationActorType.TENANT_ADMIN,
        recipient_actor_id=actor.id,
        source_type=NotificationSourceType.NOTICE,
        source_id=uuid.uuid4(),
        title="School update",
        preview="Assembly starts at 8.",
    )
    db = _db_stub()

    async def get_notification_for_actor(_db, **_kwargs):
        return delivery

    async def save(_db, row):
        return row

    monkeypatch.setattr(
        "app.modules.communications.notification_service.CommunicationRepository.get_notification_for_actor",
        get_notification_for_actor,
    )
    monkeypatch.setattr(
        "app.modules.communications.notification_service.CommunicationRepository.save",
        save,
    )
    monkeypatch.setattr(
        "app.modules.communications.notification_service.actor_type_for",
        lambda _actor: CommunicationActorType.TENANT_ADMIN,
    )
    monkeypatch.setattr(
        "app.modules.communications.notification_service.actor_tenant_id",
        lambda item: item.tenant_id,
    )

    updated = await NotificationService.update_status(
        db,
        actor=actor,
        notification_id=delivery.id,
        status=NotificationStatus.DISMISSED,
    )

    assert updated.status == NotificationStatus.DISMISSED
    assert updated.dismissed_at is not None
    assert updated.source_id == delivery.source_id
    queued = db.info["weave_pending_realtime_messages"]
    assert len(queued) == 1
    assert queued[0].event.type == "notification.dismissed"
    assert queued[0].event.data["source_type"] == "notice"


@pytest.mark.asyncio
async def test_system_event_failure_does_not_escape_source_transaction() -> None:
    class NestedTransaction:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

    class FailingDatabase:
        info = {}

        @staticmethod
        def begin_nested():
            return NestedTransaction()

        async def execute(self, _statement):
            raise RuntimeError("notification schema mismatch")

    tenant_id = uuid.uuid4()
    recipient_id = uuid.uuid4()
    deliveries = await NotificationService.deliver_system_event(
        FailingDatabase(),
        recipients=[
            ResolvedRecipient(
                actor_type=CommunicationActorType.TENANT_ADMIN,
                actor_id=recipient_id,
                tenant_id=tenant_id,
                label="Tenant admin",
            )
        ],
        source_type=NotificationSourceType.BULK_IMPORT,
        source_id=uuid.uuid4(),
        title="Bulk import completed",
        preview="The import completed successfully.",
        action_path="/admin/imports/history/job-id",
        tenant_id=tenant_id,
    )

    assert deliveries == []


@pytest.mark.asyncio
async def test_notification_creation_queues_exact_actor_realtime_signal(monkeypatch) -> None:
    recipient_id = uuid.uuid4()
    tenant_id = uuid.uuid4()
    queued = []

    class Result:
        @staticmethod
        def scalar_one_or_none():
            return None

    class Database:
        info = {}

        async def execute(self, _statement):
            return Result()

        @staticmethod
        def add(_row):
            return None

        @staticmethod
        async def flush():
            return None

    monkeypatch.setattr(
        "app.modules.communications.notification_service.RealtimePublisher.defer_to_actor",
        lambda _db, **kwargs: queued.append(kwargs),
    )

    deliveries = await NotificationService.deliver(
        Database(),
        recipients=[
            ResolvedRecipient(
                actor_type=CommunicationActorType.TENANT_ADMIN,
                actor_id=recipient_id,
                tenant_id=tenant_id,
                label="Tenant admin",
            )
        ],
        source_type=NotificationSourceType.SYSTEM_EVENT,
        source_id=uuid.uuid4(),
        title="Ready",
        preview="Persisted state changed.",
        action_path=None,
        tenant_id=tenant_id,
    )

    assert len(deliveries) == 1
    assert queued[0]["event_type"] == "notification.created"
    assert queued[0]["actor_type"] == "tenant_admin"
    assert queued[0]["actor_id"] == recipient_id
    assert queued[0]["tenant_id"] == tenant_id


@pytest.mark.asyncio
async def test_batch_dismiss_emits_one_scoped_event_only_for_changed_ids(monkeypatch) -> None:
    actor = SimpleNamespace(id=uuid.uuid4(), tenant_id=uuid.uuid4())
    actor_type = CommunicationActorType.TENANT_ADMIN
    ids = [uuid.uuid4(), uuid.uuid4(), uuid.uuid4()]
    changed = ids[:2]
    db = _db_stub()

    async def dismiss_batch(_db, **kwargs):
        assert kwargs["actor_type"] == actor_type
        assert kwargs["actor_id"] == actor.id
        assert kwargs["tenant_id"] == actor.tenant_id
        assert kwargs["notification_ids"] == ids
        return changed

    monkeypatch.setattr(
        "app.modules.communications.notification_service.CommunicationRepository.dismiss_notification_batch",
        dismiss_batch,
    )
    monkeypatch.setattr(
        "app.modules.communications.notification_service.actor_type_for", lambda _actor: actor_type
    )
    monkeypatch.setattr(
        "app.modules.communications.notification_service.actor_tenant_id",
        lambda _actor: actor.tenant_id,
    )
    await NotificationService.dismiss_batch(db, actor=actor, notification_ids=ids)
    queued = db.info["weave_pending_realtime_messages"]
    assert len(queued) == 1
    assert queued[0].event.type == "notification.dismissed"
    assert queued[0].event.data == {"notification_ids": [str(item) for item in changed]}

    # Repeating a clear after the first one committed should not send another event.
    changed.clear()
    await NotificationService.dismiss_batch(db, actor=actor, notification_ids=ids)
    assert len(queued) == 1


@pytest.mark.asyncio
async def test_read_does_not_restore_a_dismissed_notification(monkeypatch) -> None:
    actor = SimpleNamespace(id=uuid.uuid4())
    actor_type = CommunicationActorType.TENANT_ADMIN
    delivery = NotificationDelivery(status=NotificationStatus.DISMISSED)

    async def get_notification_for_actor(_db, **kwargs):
        assert kwargs["for_update"] is True
        return delivery

    monkeypatch.setattr(
        "app.modules.communications.notification_service.CommunicationRepository.get_notification_for_actor",
        get_notification_for_actor,
    )
    monkeypatch.setattr(
        "app.modules.communications.notification_service.actor_type_for", lambda _actor: actor_type
    )
    db = _db_stub()
    result = await NotificationService.update_status(
        db, actor=actor, notification_id=uuid.uuid4(), status=NotificationStatus.READ
    )
    assert result.status == NotificationStatus.DISMISSED
    assert db.info == {}
