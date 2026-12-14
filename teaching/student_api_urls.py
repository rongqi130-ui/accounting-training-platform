"""Separated student book routes reuse shared accounting views with student scope."""
from django.urls import path

from . import book_views, ledger_views, report_views, voucher_views
from .reports.report_service import BALANCE, INCOME

app_name = "student_api"
book = "<uuid:book_id>/"
voucher = book + "vouchers/<uuid:voucher_id>/"
student = {"student": True}

urlpatterns = [
    path(book, book_views.detail, student, name="detail"),
    path(book + "context/", voucher_views.context, student, name="context"),
    path(book + "vouchers/", voucher_views.collection, student, name="vouchers"),
    path(voucher, voucher_views.detail, student, name="voucher-detail"),
    path(voucher + "reopen/", voucher_views.reopen, student, name="voucher-reopen"),
    path(voucher + "discard/", voucher_views.discard, student, name="voucher-discard"),
    path(book + "attachments/<int:attachment_id>/", voucher_views.attachment, student, name="attachment"),
    path(book + "ledgers/account/", ledger_views.ledger_view, {**student, "kind": "account"}, name="ledger-account"),
    path(book + "ledgers/general/", ledger_views.ledger_view, {**student, "kind": "general"}, name="ledger-general"),
    path(book + "ledgers/trial-balance/", ledger_views.ledger_view, {**student, "kind": "trial_balance"},
         name="ledger-trial_balance"),
    path(book + "reports/state/", report_views.report_endpoint, {**student, "action": "state"}, name="state"),
    path(book + "reports/balance-sheet/", report_views.report_endpoint, {**student, "action": BALANCE},
         name="balance-sheet"),
    path(book + "reports/income-statement/", report_views.report_endpoint, {**student, "action": INCOME},
         name="income-statement"),
    path(book + "reports/trace/", report_views.report_endpoint, {**student, "action": "trace"}, name="trace"),
]
