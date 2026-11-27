from celery import shared_task

from . import services


@shared_task(name="audit.dispatch_outbox")
def dispatch_outbox() -> int:
    return services.dispatch_outbox()
