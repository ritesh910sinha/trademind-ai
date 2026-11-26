from celery import shared_task


@shared_task(name="core.ping")
def ping() -> str:
    """Trivial task used to confirm the worker is consuming the queue."""
    return "pong"
