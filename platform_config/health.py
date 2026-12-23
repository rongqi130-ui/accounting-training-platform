"""Unauthenticated liveness and readiness probes for reverse proxies and orchestrators.

``/healthz`` only proves the WSGI worker can answer and never touches the
database.  ``/readyz`` runs ``SELECT 1`` so a database outage removes the
instance from rotation without killing the process.  Neither endpoint exposes
business data, requires a session or has side effects.
"""
import logging

from django.db import connection
from django.http import HttpResponse
from django.views.decorators.http import require_http_methods

logger = logging.getLogger(__name__)


def _text_response(body, status=200):
    response = HttpResponse(body, status=status, content_type="text/plain; charset=utf-8")
    response["Cache-Control"] = "no-store"
    return response


@require_http_methods(["GET", "HEAD"])
def healthz(request):
    """Liveness probe: process is able to serve HTTP, no database access."""
    return _text_response("ok\n")


@require_http_methods(["GET", "HEAD"])
def readyz(request):
    """Readiness probe: the database answers a trivial query."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception as exc:  # noqa: BLE001 - any database failure means not ready
        logger.warning("readiness probe failed: %s", exc.__class__.__name__)
        return _text_response("unavailable\n", status=503)
    return _text_response("ready\n")
