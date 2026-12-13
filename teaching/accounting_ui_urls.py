from django.urls import path

from . import accounting_ui_views as views
from . import report_pages

app_name = "accounting_ui"

urlpatterns = [
    path("books/", views.index, name="index"),
    path("books/initialize/<int:resource_id>/", views.initialize, name="initialize"),
    path("books/<uuid:book_id>/", views.overview, name="overview"),
    path("books/<uuid:book_id>/ledgers/account/", views.account_ledger, name="account-ledger"),
    path("books/<uuid:book_id>/ledgers/general/", views.book_ledger,
         {"kind": "general"}, name="general-ledger"),
    path("books/<uuid:book_id>/ledgers/trial-balance/", views.book_ledger,
         {"kind": "trial_balance"}, name="trial-balance"),
    # 正式 K0 报表页面：读取真实账套与 /api/reports/ 正式接口。
    path("books/<uuid:book_id>/reports/balance-sheet/", report_pages.balance_sheet,
         name="report-balance-sheet"),
    path("books/<uuid:book_id>/reports/income-statement/", report_pages.income_statement,
         name="report-income-statement"),
    path("books/<uuid:book_id>/vouchers/", views.vouchers, name="voucher-list"),
    path("books/<uuid:book_id>/vouchers/new/", views.voucher_editor, name="voucher-new"),
    path("books/<uuid:book_id>/vouchers/<uuid:voucher_id>/edit/", views.voucher_editor, name="voucher-edit"),
]
