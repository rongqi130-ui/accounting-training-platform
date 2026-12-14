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

from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache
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


PERIOD_UNAVAILABLE = "期间不可用"


def _read_period(book):
    """账套内容快照中的会计期间。

    快照把期间存为扁平的 `period_start` / `period_end`（由 dynamic_ledgers
    校验），并非嵌套的 `period` 字典。这里只读这两个字段。

    取不到时返回 None，由调用方显示“期间不可用”。**不使用账套创建时间
    或当前日期兜底**——那会把“2026 年 1 月的账”显示成创建当月，与报表
    接口返回的可信期间互相矛盾。
    """
    content = CaseContent.objects.filter(book=book).only("company").first()
    if content is None or not isinstance(content.company, dict):
        return None
    start = content.company.get("period_start")
    end = content.company.get("period_end")
    if not start or not end:
        return None
    return {"start": str(start), "end": str(end)}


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
            .filter(created_by=request.user, status=AccountingBook.Status.READY, student_task__isnull=True)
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
            .filter(pk=book_id, created_by=request.user, status=AccountingBook.Status.READY, student_task__isnull=True)
            .select_related("resource")
            .first())
    if book is None:
        raise Http404("无法访问该动态账套。")
    return book


def _period_display(period):
    """模板直接可用的期间文案；缺失时明确标注不可用。"""
    if not period:
        return PERIOD_UNAVAILABLE
    return f"{period['start']} 至 {period['end']}"


def _render(request, book_id, kind, student_book=None):
    book = student_book or _pick_book(request, book_id)
    student = student_book is not None
    api_namespace = "student_api" if student else "reports"
    ui_namespace = "student_ui" if student else "accounting_ui"
    title = book.source_version.title if student else (book.resource.title if book.resource_id else str(book.pk))
    period = _read_period(book)
    report_api = reverse(f"{api_namespace}:state", args=[book_id])
    return render(request, "teaching/reports_ui/report.html", {
        "accounting_page": "reports",
        "report_kind": kind,
        "report_title": TITLES[kind],
        "columns": COLUMNS[kind],
        "book": {
            "id": str(book.pk),
            "company": _company_of(book),
            "title": title,
            "book_status": book.status,
            "period": period or {"start": None, "end": None},
            "period_text": _period_display(period),
            "period_available": period is not None,
        },
        "book_options": [] if student else _book_options(request, book.pk, kind),
        "student_task": book.student_task if student else None,
        "mock_note": "",
        "display_only": "0",
        # 正式后端地址：state / 两表 / 追溯全部走 `reports:` 命名空间。
        "state_url": report_api,
        "report_url": reverse(f"{api_namespace}:{'balance-sheet' if kind == BALANCE else 'income-statement'}",
                              args=[book_id]),
        "sibling_url": reverse(
            f"{api_namespace}:{'balance-sheet' if _sibling(kind) == BALANCE else 'income-statement'}",
            args=[book_id]),
        "trace_url": reverse(f"{api_namespace}:trace", args=[book_id]),
        "balance_sheet_page": reverse(f"{ui_namespace}:report-balance-sheet", args=[book_id]),
        "income_statement_page": reverse(f"{ui_namespace}:report-income-statement", args=[book_id]),
        "index_url": reverse("task", args=[book.student_task_id]) if student else reverse("accounting_ui:index"),
    })


@resource_teacher
@require_GET
def balance_sheet(request, book_id):
    return _render(request, book_id, BALANCE)


@resource_teacher
@require_GET
def income_statement(request, book_id):
    return _render(request, book_id, INCOME)


@login_required
@never_cache
@require_GET
def student_report(request, book_id, kind):
    from .dynamic_training_views import automatic_book

    return _render(request, book_id, kind, student_book=automatic_book(request, book_id))
