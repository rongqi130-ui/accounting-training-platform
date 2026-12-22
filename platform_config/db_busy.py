"""Return a clear 503 when a lock wait or deadlock escapes a view."""
from django.http import HttpResponse, JsonResponse

from .db_errors import is_lock_contention


class DatabaseBusyMiddleware:
    """Convert uncaught MySQL lock contention into a retryable 503 response.

    The service layer already translates the common write paths and retries
    safe idempotent transactions; this middleware is the boundary of last
    resort for HTML views so a deadlock never surfaces as an opaque 500.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if not is_lock_contention(exception):
            return None
        if request.path.startswith("/api/"):
            response = JsonResponse({"error": {
                "code": "db_busy",
                "message": "系统繁忙，请稍后重试。",
                "field": None,
                "params": {"retry_after": 1},
            }}, status=503)
        else:
            response = HttpResponse(
                "系统繁忙，请稍后重试。", status=503, content_type="text/plain; charset=utf-8",
            )
        response["Retry-After"] = "1"
        return response
