"""One consistent error shape for the whole API:

    {"code": "location_occupied", "detail": "B2 is already occupied.", "fields": {...optional...}}

`code` is stable and machine-readable (the UI switches on it); `detail` is human-readable.
"""
import logging

from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger(__name__)


class ApiError(exceptions.APIException):
    """A business-rule failure (wrong state, not allowed, conflict...)."""

    status_code = status.HTTP_400_BAD_REQUEST

    def __init__(self, code, detail, status_code=None, fields=None):
        super().__init__(detail=detail, code=code)
        if status_code is not None:
            self.status_code = status_code
        self.fields = fields


def _field_errors(detail):
    if isinstance(detail, dict):
        return {
            key: [str(m) for m in (value if isinstance(value, list) else [value])]
            for key, value in detail.items()
        }
    items = detail if isinstance(detail, list) else [detail]
    return {"non_field_errors": [str(m) for m in items]}


def api_exception_handler(exc, context):
    response = drf_exception_handler(exc, context)
    if response is None:  # a real bug: log it, hide internals from the client
        logger.exception("Unhandled error", exc_info=exc)
        return Response(
            {"code": "server_error", "detail": "Something went wrong on the server."},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    if isinstance(exc, exceptions.ValidationError):
        response.data = {
            "code": "validation_error",
            "detail": "Please correct the highlighted fields.",
            "fields": _field_errors(exc.detail),
        }
        return response
    detail = response.data.get("detail", "") if isinstance(response.data, dict) else ""
    body = {"code": getattr(detail, "code", "error"), "detail": str(detail)}
    if getattr(exc, "fields", None):
        body["fields"] = exc.fields
    response.data = body
    return response
