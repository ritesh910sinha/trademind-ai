from collections.abc import Callable
from datetime import timedelta

from django.db import connection, transaction
from django.utils import timezone

from .models import AuditEvent, OutboxEvent

MAX_OUTBOX_ATTEMPTS = 5

# topic -> handler(payload, event). Later stages register handlers here.
OUTBOX_HANDLERS: dict[str, Callable[[dict, OutboxEvent], None]] = {}


def record_audit(action: str, *, request=None, tenant=None, actor=None, subject=None, metadata=None) -> AuditEvent:
    """Append an audit event. Never pass secrets, passwords or tokens in metadata."""
    request_id = ""
    ip_address = None
    if request is not None:
        request_id = getattr(request, "request_id", "") or ""
        # REMOTE_ADDR only: X-Forwarded-For is client-controlled unless a trusted proxy sets it.
        ip_address = request.META.get("REMOTE_ADDR") or None
        if tenant is None:
            tenant = getattr(request, "tenant", None)
    return AuditEvent.objects.create(
        tenant=tenant,
        actor=actor,
        action=action,
        subject_type=subject._meta.label_lower if subject is not None else "",
        subject_id=str(subject.pk) if subject is not None else "",
        request_id=request_id[:128],
        ip_address=ip_address,
        metadata=metadata or {},
    )


def enqueue_outbox(topic: str, payload: dict, *, tenant=None) -> OutboxEvent:
    """Call inside the transaction that makes the change, so both commit or neither does."""
    return OutboxEvent.objects.create(topic=topic, payload=payload, tenant=tenant)


def _backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(2**attempts * 5, 3600))


def dispatch_outbox(batch_size: int = 100) -> int:
    """Deliver due outbox events once. Returns how many events were attempted."""
    now = timezone.now()
    with transaction.atomic():
        qs = OutboxEvent.objects.filter(status=OutboxEvent.Status.PENDING, available_at__lte=now).order_by(
            "available_at", "created_at"
        )
        if connection.features.has_select_for_update_skip_locked:
            qs = qs.select_for_update(skip_locked=True)
        events = list(qs[:batch_size])

        for event in events:
            handler = OUTBOX_HANDLERS.get(event.topic)
            event.attempts += 1
            if handler is None:
                event.status = OutboxEvent.Status.FAILED
                event.last_error = f"No handler registered for topic '{event.topic}'."
            else:
                try:
                    with transaction.atomic():
                        handler(event.payload, event)
                except Exception as exc:  # noqa: BLE001 - recorded and retried
                    event.last_error = f"{type(exc).__name__}: {exc}"[:2000]
                    if event.attempts >= MAX_OUTBOX_ATTEMPTS:
                        event.status = OutboxEvent.Status.FAILED
                    else:
                        event.available_at = now + _backoff(event.attempts)
                else:
                    event.status = OutboxEvent.Status.DONE
                    event.processed_at = timezone.now()
                    event.last_error = ""
            event.save(update_fields=["status", "attempts", "available_at", "processed_at", "last_error"])
    return len(events)
