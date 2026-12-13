"""隔离模拟环境的 URLConf（3B-3-UI-01 测试工具）。

**不进入正式 URLConf。** 正式页面与 API 由 `teaching.accounting_ui_urls`
（页面）和 `teaching.report_urls`（`/api/reports/`）提供。

模拟路由整体挂在 `mock/reports_ui/` 前缀下，避免与正式 `/api/reports/`
同名同形而产生静默覆盖：正式路由先注册会吞掉模拟路由，模拟路由的
`<str:kind>` 通配又会吃掉正式的字面路径。
"""

from django.urls import path

from .reports_ui import views

app_name = "reports_ui"

urlpatterns = [
    path("mock/reports_ui/api/reports/template/", views.template_api, name="template"),
    path("mock/reports_ui/api/reports/books/<uuid:book_id>/state/", views.state_api, name="state"),
    path("mock/reports_ui/api/reports/books/<uuid:book_id>/trace/", views.trace_api, name="trace"),
    path("mock/reports_ui/api/reports/books/<uuid:book_id>/<str:kind>/", views.report_api,
         name="report-data"),
    path("mock/reports_ui/accounting/books/<uuid:book_id>/reports/<str:kind>/", views.report_page,
         name="report-page"),
]
