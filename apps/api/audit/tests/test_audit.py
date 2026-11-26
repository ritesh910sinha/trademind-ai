from datetime import timedelta

import pytest
from django.db import connection, transaction
from django.test import RequestFactory
from django.utils import timezone

from audit import services
from audit.models import AppendOnlyError, AuditEvent, OutboxEvent

pytestmark = pytest.mark.django_db


def test_record_audit_captures_request_context(make_tenant):
    tenant = make_tenant()
    request = RequestFactory().get("/", REMOTE_ADDR="203.0.113.7", HTTP_X_FORWARDED_FOR="1.2.3.4")
    request.request_id = "req-123"

    event = services.record_audit("thing.done", request=request, tenant=tenant, subject=tenant, metadata={"k": 1})

    assert event.request_id == "req-123"
    assert event.ip_address == "203.0.113.7"  # forwarded header is not trusted
    assert event.subject_type == "tenancy.tenant"
    assert event.subject_id == str(tenant.id)


def test_audit_events_cannot_be_changed_or_deleted():
    event = services.record_audit("thing.done")
    event.action = "tampered"
    with pytest.raises(AppendOnlyError):
        event.save()
    with pytest.raises(AppendOnlyError):
        event.delete()
    with pytest.raises(AppendOnlyError):
        AuditEvent.objects.filter(pk=event.pk).update(action="tampered")
    with pytest.raises(AppendOnlyError):
        AuditEvent.objects.all().delete()


@pytest.mark.skipif(connection.vendor != "postgresql", reason="database trigger is PostgreSQL-only")
def test_database_blocks_raw_audit_updates():
    event = services.record_audit("thing.done")
    with pytest.raises(Exception, match="append-only"):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("UPDATE audit_events SET action = 'x' WHERE id = %s", [event.pk])
    with pytest.raises(Exception, match="append-only"):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("DELETE FROM audit_events WHERE id = %s", [event.pk])


@pytest.fixture
def handlers(monkeypatch):
    registry: dict = {}
    monkeypatch.setattr(services, "OUTBOX_HANDLERS", registry)
    return registry


def test_outbox_delivers_due_events(handlers):
    received = []
    handlers["demo.topic"] = lambda payload, event: received.append(payload)
    services.enqueue_outbox("demo.topic", {"n": 1})

    assert services.dispatch_outbox() == 1
    event = OutboxEvent.objects.get()
    assert event.status == OutboxEvent.Status.DONE
    assert event.processed_at is not None
    assert received == [{"n": 1}]


def test_outbox_retries_with_backoff_then_fails(handlers):
    def boom(payload, event):
        raise RuntimeError("downstream unavailable")

    handlers["demo.topic"] = boom
    event = services.enqueue_outbox("demo.topic", {})

    services.dispatch_outbox()
    event.refresh_from_db()
    assert event.status == OutboxEvent.Status.PENDING
    assert event.attempts == 1
    assert event.available_at > timezone.now()
    assert "downstream unavailable" in event.last_error

    for _ in range(services.MAX_OUTBOX_ATTEMPTS - 1):
        OutboxEvent.objects.filter(pk=event.pk).update(available_at=timezone.now() - timedelta(seconds=1))
        services.dispatch_outbox()
    event.refresh_from_db()
    assert event.status == OutboxEvent.Status.FAILED
    assert event.attempts == services.MAX_OUTBOX_ATTEMPTS


def test_outbox_skips_events_not_yet_due(handlers):
    handlers["demo.topic"] = lambda payload, event: None
    OutboxEvent.objects.create(topic="demo.topic", available_at=timezone.now() + timedelta(minutes=5))
    assert services.dispatch_outbox() == 0


def test_outbox_unknown_topic_fails(handlers):
    services.enqueue_outbox("nobody.listens", {})
    services.dispatch_outbox()
    event = OutboxEvent.objects.get()
    assert event.status == OutboxEvent.Status.FAILED
    assert "No handler" in event.last_error


def test_dispatch_task_runs():
    from audit.tasks import dispatch_outbox

    assert dispatch_outbox.apply().get() == 0
