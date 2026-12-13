"""Formal report data routes."""

from django.urls import path

from .report_views import report_endpoint
from .reports.report_service import BALANCE, INCOME

app_name = "reports"

urlpatterns = [
    path("template/", report_endpoint, {"action": "template"}, name="template"),
    path("books/<uuid:book_id>/state/", report_endpoint, {"action": "state"}, name="state"),
    path("books/<uuid:book_id>/balance-sheet/", report_endpoint, {"action": BALANCE}, name="balance-sheet"),
    path("books/<uuid:book_id>/income-statement/", report_endpoint, {"action": INCOME}, name="income-statement"),
    path("books/<uuid:book_id>/trace/", report_endpoint, {"action": "trace"}, name="trace"),
]
