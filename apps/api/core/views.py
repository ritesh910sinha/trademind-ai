from django.http import JsonResponse
from django.views.decorators.http import require_GET

from . import health


def error_response(request, status: int, code: str, message: str, details=None) -> JsonResponse:
    """Stable error envelope from ARCHITECTURE.md §6."""
    return JsonResponse(
        {
            "error": {
                "code": code,
                "message": message,
                "request_id": getattr(request, "request_id", None),
                "details": details or {},
            }
        },
        status=status,
    )


@require_GET
def live(request):
    """Liveness: the process is up and serving requests. No dependency checks."""
    return JsonResponse({"status": "ok"})


@require_GET
def ready(request):
    """Readiness: required dependencies (PostgreSQL, Redis) are reachable."""
    checks = {
        "database": "ok" if health.check_database() else "unavailable",
        "redis": "ok" if health.check_redis() else "unavailable",
    }
    is_ready = all(value == "ok" for value in checks.values())
    return JsonResponse(
        {"status": "ok" if is_ready else "degraded", "checks": checks},
        status=200 if is_ready else 503,
    )


def not_found(request, exception=None):
    return error_response(request, 404, "not_found", "The requested resource was not found.")


def server_error(request):
    return error_response(request, 500, "internal_error", "An unexpected error occurred.")
