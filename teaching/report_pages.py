"""正式 K0 报表页面：读取真实账套与正式报表 API。

与隔离模拟页面的区别
--------------------
* 账套来自数据库（`AccountingBook`），仅限当前教师本人且状态为 ready；
* 页面注入的 API 地址全部指向正式路由 `reports:`（`/api/reports/`），
  不引用 `teaching.reports_ui`（隔离模拟注册表）；
* 页面不再出现“隔离模拟数据”提示；
* 模板沿用已验收的 `teaching/reports_ui/report.html`，视觉设计不变。

隔离模拟环境（`teaching.reports_ui`）保留为测试工具，通过
`platform_config/urls_reports_ui.py` 单独挂载，不进入正式 URLConf。
"""

from datetime import date

from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET

from .models import AccountingBook, CaseContent
from .resource_views import resource_teacher

BALANCE = "balance_sheet"
INCOME = "income_statement"

TITLES = {BALANCE: "资产负债表", INCOME: "利润表"}
COLUMNS = {
    BALANCE: (("closing", "期末余额"), ("year_opening", "年初余额")),
    INCOME: (("period", "本期金额"), ("ytd", "本年累计金额")),
}


def _period_text(period):
    if not period:
        return "—"
    start, end = period.get("start"), period.get("end")
    if not start or not end:
        return "—"
    return f"{start} 至 {end}"


def _read_period(book):
    """账套会计期间来自内容快照，读不到时以创建日期所在月兜底显示。"""
    content = CaseContent.objects.filter(book=book).only("company", "opening_balances").first()
    if content is not None and isinstance(content.company, dict):
        period = content.company.get("period")
        if isinstance(period, dict) and period.get("start") and period.get("end"):
            return {"start": period["start"], "end": period["end"]}
    created = book.created_at.date() if book.created_at else date.today()
    return {"start": created.replace(day=1).isoformat(), "end": created.isoformat()}


def _company_of(book):
    content = CaseContent.objects.filter(book=book).only("company").first()
    if content is not None and isinstance(content.company, dict):
        name = content.company.get("name") or content.company.get("company")
        if name:
            return str(name)
    return book.resource.title if book.resource_id else "动态账套"


def _book_options(request, current_id, kind):
    """教师本人已就绪账套，供页面顶部下拉切换。"""
    rows = (AccountingBook.objects
            .filter(created_by=request.user, status=AccountingBook.Status.READY)
            .select_related("resource")
            .order_by("-created_at")[:50])
    options = []
    for book in rows:
        label = book.resource.title if book.resource_id else str(book.pk)
        options.append({
            "id": str(book.pk),
            "label": label,
            "url": reverse("accounting_ui:report-balance-sheet", args=[book.pk]) if kind == BALANCE
            else reverse("accounting_ui:report-income-statement", args=[book.pk]),
            "current": str(book.pk) == str(current_id),
        })
    return options


def _sibling(kind):
    return INCOME if kind == BALANCE else BALANCE


def _pick_book(request, book_id):
    """只允许访问本人账套；他人账套与不存在同样返回 404，不泄露存在性。"""
    book = (AccountingBook.objects
            .filter(pk=book_id, created_by=request.user, status=AccountingBook.Status.READY)
            .select_related("resource")
            .first())
    if book is None:
        raise Http404("无法访问该动态账套。")
    return book


def _render(request, book_id, kind):
    book = _pick_book(request, book_id)
    report_api = reverse("reports:state", args=[book_id])
    return render(request, "teaching/reports_ui/report.html", {
        "accounting_page": "reports",
        "report_kind": kind,
        "report_title": TITLES[kind],
        "columns": COLUMNS[kind],
        "book": {
            "id": str(book.pk),
            "company": _company_of(book),
            "title": book.resource.title if book.resource_id else str(book.pk),
            "book_status": book.status,
            "period": _read_period(book),
        },
        "book_options": _book_options(request, book.pk, kind),
        "mock_note": "",
        "display_only": "0",
        # 正式后端地址：state / 两表 / 追溯全部走 `reports:` 命名空间。
        "state_url": report_api,
        "report_url": reverse(f"reports:{'balance-sheet' if kind == BALANCE else 'income-statement'}",
                              args=[book_id]),
        "sibling_url": reverse(
            f"reports:{'balance-sheet' if _sibling(kind) == BALANCE else 'income-statement'}",
            args=[book_id]),
        "trace_url": reverse("reports:trace", args=[book_id]),
        "balance_sheet_page": reverse("accounting_ui:report-balance-sheet", args=[book_id]),
        "income_statement_page": reverse("accounting_ui:report-income-statement", args=[book_id]),
        "index_url": reverse("accounting_ui:index"),
    })


@resource_teacher
@require_GET
def balance_sheet(request, book_id):
    return _render(request, book_id, BALANCE)


@resource_teacher
@require_GET
def income_statement(request, book_id):
    return _render(request, book_id, INCOME)
