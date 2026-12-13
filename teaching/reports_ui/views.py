"""Teacher-facing K0 report pages served from the isolated mock contract."""

from functools import wraps

from django.http import Http404, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET

from ..resource_views import resource_teacher
from ..services import is_teacher
from . import mock_registry as mock

COLUMNS = {
    "balance_sheet": (("closing", "期末余额"), ("year_opening", "年初余额")),
    "income_statement": (("period", "本期金额"), ("ytd", "本年累计金额")),
}
TITLES = {"balance_sheet": "资产负债表", "income_statement": "利润表"}
MOCK_NOTE = "动态账套报表（K0）· 隔离模拟接口，未连接正式报表后端。"


def _json(payload, status=200):
    response = JsonResponse(payload, status=status, json_dumps_params={"ensure_ascii": False},
                            content_type="application/json; charset=utf-8")
    response["Cache-Control"] = "private, no-store"
    return response


def _error(code, message, field=None, params=None):
    return {"error": {"code": code, "message": message, "field": field, "params": params or {}}}


def _api(view):
    @wraps(view)
    def guarded(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return _json(_error("not_authenticated", "请先登录后再读取报表。"), 401)
        if not is_teacher(request.user):
            return _json(_error("book_not_found", "无法访问该动态账套。"), 404)
        return view(request, *args, **kwargs)

    return guarded


@require_GET
@_api
def template_api(request):
    return _json(mock.template())


@require_GET
@_api
def state_api(request, book_id):
    body = mock.state(book_id)
    if body is None:
        return _json(_error("book_not_found", "无法访问该动态账套。"), 404)
    return _json(body)


@require_GET
@_api
def report_api(request, book_id, kind):
    if kind not in COLUMNS:
        return _json(_error("book_not_found", "无法访问该动态账套。"), 404)
    status, body = mock.report(book_id, kind, request.GET.get("state_digest") or None)
    if status == 404:
        return _json(_error("book_not_found", "无法访问该动态账套。"), 404)
    return _json(body, status)


@require_GET
@_api
def trace_api(request, book_id):
    params = request.GET
    kind = params.get("report")
    item = params.get("item")
    column = params.get("column")
    digest = params.get("state_digest")
    if kind not in COLUMNS:
        return _json(_error("invalid_parameters", "追溯请求缺少或错填报表类型。", "report"), 400)
    if not item:
        return _json(_error("invalid_parameters", "追溯请求缺少项目。", "item"), 400)
    if not column:
        return _json(_error("invalid_parameters", "追溯请求缺少列。", "column"), 400)
    if not digest:
        return _json(_error("invalid_parameters", "追溯请求缺少数据版本。", "state_digest"), 400)
    if column not in dict(COLUMNS[kind]):
        return _json(_error("invalid_parameters", "请求列与报表类型不匹配。", "column"), 400)
    status, body = mock.trace(book_id, kind=kind, item=item, column=column, state_digest=digest)
    if status == 404:
        return _json(_error("book_not_found", "无法访问该动态账套。"), 404)
    return _json(body, status)


def _sibling(kind):
    return "income_statement" if kind == "balance_sheet" else "balance_sheet"


def _page(request, book_id, kind):
    if kind not in TITLES:
        raise Http404("报表类型不存在。")
    book = mock.book(book_id)
    if book is None:
        raise Http404("无法访问该动态账套。")
    options = [{
        "id": row["id"],
        "label": f"{row['title']} · {row['company']}",
        "url": reverse("reports_ui:report-page", args=[row["id"], kind]),
        "current": row["id"] == book["id"],
    } for row in mock.books()]
    return render(request, "teaching/reports_ui/report.html", {
        "report_kind": kind,
        "report_title": TITLES[kind],
        "columns": COLUMNS[kind],
        "book": book,
        # 模板统一读取 period_text / period_available；模拟账套的期间来自其自身数据。
        "period_text": (f"{book['period']['start']} 至 {book['period']['end']}"
                        if book.get("period", {}).get("start") else "期间不可用"),
        "period_available": bool(book.get("period", {}).get("start")),
        "book_options": options,
        "is_mock": True,
        "mock_note": MOCK_NOTE,
        "display_only": "1" if book["display_only"] else "0",
        "state_url": reverse("reports_ui:state", args=[book_id]),
        "report_url": reverse("reports_ui:report-data", args=[book_id, kind]),
        "sibling_url": reverse("reports_ui:report-data", args=[book_id, _sibling(kind)]),
        "trace_url": reverse("reports_ui:trace", args=[book_id]),
        "balance_sheet_page": reverse("reports_ui:report-page", args=[book_id, "balance_sheet"]),
        "income_statement_page": reverse("reports_ui:report-page", args=[book_id, "income_statement"]),
        "index_url": reverse("accounting_ui:index"),
    })


@resource_teacher
@require_GET
def report_page(request, book_id, kind):
    return _page(request, book_id, kind)
