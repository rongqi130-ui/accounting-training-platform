from django.urls import path

from .dynamic_training_views import book_page
from .report_pages import student_report
from .reports.report_service import BALANCE, INCOME

app_name = "student_ui"
book = "<uuid:book_id>/"
urlpatterns = [
    path(book, book_page, {"page": "overview"}, name="overview"),
    path(book + "vouchers/", book_page, {"page": "voucher_list"}, name="voucher-list"),
    path(book + "vouchers/new/", book_page, {"page": "voucher_editor"}, name="voucher-new"),
    path(book + "vouchers/<uuid:voucher_id>/edit/", book_page, {"page": "voucher_editor"}, name="voucher-edit"),
    path(book + "ledgers/account/", book_page, {"page": "account_ledger", "kind": "account"}, name="account-ledger"),
    path(book + "ledgers/general/", book_page, {"page": "book_ledger", "kind": "general"}, name="general-ledger"),
    path(book + "ledgers/trial-balance/", book_page,
         {"page": "book_ledger", "kind": "trial_balance"}, name="trial-balance"),
    path(book + "reports/balance-sheet/", student_report, {"kind": BALANCE}, name="report-balance-sheet"),
    path(book + "reports/income-statement/", student_report, {"kind": INCOME}, name="report-income-statement"),
]
