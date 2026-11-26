"""Map every DRF/Django API error onto the envelope from ARCHITECTURE.md §6."""
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework import exceptions
from rest_framework.views import exception_handler as drf_exception_handler


def _code_for(exc) -> str:
    if isinstance(exc, Http404):
        return "not_found"
    if isinstance(exc, DjangoPermissionDenied):
        return "permission_denied"
    if isinstance(exc, exceptions.APIException):
        codes = exc.get_codes()
        if isinstance(codes, str):
            return codes
        return exc.default_code
    return "error"


def api_exception_handler(exc, context):
    response = drf_exception_handler(exc, context)
    if response is None:
        return None  # Unhandled: Django's handler500 returns the envelope.

    request = context.get("request")
    details: dict = {}

    if isinstance(exc, exceptions.ValidationError):
        code = "validation_error"
        message = "The request is invalid."
        details = response.data if isinstance(response.data, dict) else {"errors": response.data}
    else:
        code = _code_for(exc)
        data = response.data if isinstance(response.data, dict) else {}
        message = str(data.get("detail", "")) or "Request failed."
        if isinstance(exc, exceptions.Throttled) and exc.wait is not None:
            details = {"retry_after_seconds": int(exc.wait)}

    response.data = {
        "error": {
            "code": code,
            "message": message,
            "request_id": getattr(request, "request_id", None)
            or getattr(getattr(request, "_request", None), "request_id", None),
            "details": details,
        }
    }
    return response
