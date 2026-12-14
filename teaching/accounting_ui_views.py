"""Teacher-facing HTML pages backed by the published accounting book API."""

from uuid import UUID

from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Substr
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.crypto import salted_hmac
from django.views.decorators.http import require_GET

from .case_design import read_date
from .models import CaseContent, CaseResource
from .resource_views import resource_teacher


def _book_navigation(book_id, namespace="accounting_ui"):
    routes = {"overview_url": "overview", "list_url": "voucher-list", "editor_new": "voucher-new",
              "account_ledger_page": "account-ledger", "general_ledger_page": "general-ledger",
              "trial_balance_page": "trial-balance", "report_page": "report-balance-sheet"}
    return {field: reverse(f"{namespace}:{name}", args=[book_id]) for field, name in routes.items()}


def _workspace(request, page, **context):
    navigation = _book_navigation(context["book_id"]) if context.get("book_id") else {}
    return render(request, f"teaching/accounting_ui/{page}.html", {
        "accounting_page": page,
        "book_collection": reverse("books:collection"),
        "overview_pattern": reverse("accounting_ui:overview", args=[UUID(int=0)]),
        "initialize_pattern": reverse("accounting_ui:initialize", args=[0]),
        "resource_pattern": reverse("resources:detail", args=[0]),
        "actor_scope": salted_hmac("accounting-ui-tab", str(request.user.pk)).hexdigest(),
        **navigation,
        **context,
    })


@resource_teacher
@require_GET
def index(request):
    return _workspace(request, "index")


@resource_teacher
@require_GET
def overview(request, book_id):
    return _workspace(request, "overview", book_detail=reverse("books:detail", args=[book_id]),
                      book_id=str(book_id))


@resource_teacher
@require_GET
def account_ledger(request, book_id):
    return _workspace(
        request, "account_ledger", book_id=str(book_id),
        voucher_context=reverse("books:context", args=[book_id]),
        ledger_query=reverse("ledgers:account", args=[book_id]),
        editor_pattern=reverse("accounting_ui:voucher-edit", args=[book_id, UUID(int=0)]),
    )


@resource_teacher
@require_GET
def book_ledger(request, book_id, kind):
    return _workspace(
        request, "book_ledger", book_id=str(book_id), ledger_kind=kind,
        ledger_query=reverse(f"ledgers:{kind}", args=[book_id]),
        ledger_title="动态总账" if kind == "general" else "试算平衡表",
    )


def _voucher_links(book_id, api_namespace="books", ui_namespace="accounting_ui"):
    return {
        "book_id": str(book_id),
        "book_detail": reverse(f"{api_namespace}:detail", args=[book_id]),
        "voucher_collection": reverse(f"{api_namespace}:vouchers", args=[book_id]),
        "voucher_context": reverse(f"{api_namespace}:context", args=[book_id]),
        "voucher_pattern": reverse(f"{api_namespace}:voucher-detail", args=[book_id, UUID(int=0)]),
        "editor_new": reverse(f"{ui_namespace}:voucher-new", args=[book_id]),
        "editor_pattern": reverse(f"{ui_namespace}:voucher-edit", args=[book_id, UUID(int=0)]),
        "list_url": reverse(f"{ui_namespace}:voucher-list", args=[book_id]),
        "overview_url": reverse(f"{ui_namespace}:overview", args=[book_id]),
    }


@resource_teacher
@require_GET
def vouchers(request, book_id):
    # The page is a shell: every figure comes from the authorized voucher API,
    # so the display layer never derives totals or statuses of its own.
    return _workspace(request, "voucher_list", **_voucher_links(book_id))


@resource_teacher
@require_GET
def voucher_editor(request, book_id, voucher_id=None):
    context = _voucher_links(book_id)
    context.update(voucher_id=None if voucher_id is None else str(voucher_id))
    return _workspace(request, "voucher_editor", **context)


def _preview(content, *, field, value, label):
    name, start, end = content
    start, end = read_date(start), read_date(end)
    return {
        "field": field, "value": str(value), "label": label, "company": name or "",
        "period": f"{start.isoformat()} 至 {end.isoformat()}" if start and end and start <= end else "",
    }


@resource_teacher
@require_GET
def initialize(request, resource_id):
    resource = get_object_or_404(CaseResource, pk=resource_id, creator=request.user)
    options = []
    # Project only bounded preview fields. The initialization API validates the
    # complete snapshot, including source revision, assessment and attachments.
    if resource.status == CaseResource.Status.DRAFT:
        metadata = CaseContent.objects.annotate(
            preview_name=Substr(KeyTextTransform("name", "company"), 1, 120),
            preview_start=Substr(KeyTextTransform("period_start", "company"), 1, 11),
            preview_end=Substr(KeyTextTransform("period_end", "company"), 1, 11),
        )
        fields = ("preview_name", "preview_start", "preview_end")
        # Match the revision read with the preview to avoid presenting a newer
        # draft company alongside an older revision.
        draft = metadata.filter(draft_id=resource.pk, draft__revision=resource.revision,
                                draft__status=CaseResource.Status.DRAFT).values_list(*fields).first()
        if draft is not None:
            options.append(_preview(draft, field="draft_revision", value=resource.revision,
                                    label=f"当前草稿 · 修订 {resource.revision}"))
        versions = metadata.filter(version__resource=resource,
                                   version__resource__status=CaseResource.Status.DRAFT)
        for version_id, number, code, *preview in versions.order_by(
            "-version__version", "version__code", "version_id"
        ).values_list("version_id", "version__version", "version__code", *fields):
            options.append(_preview(preview, field="version_id", value=version_id,
                                    label=f"正式版本 · {code} 第 {number} 版"))
    return _workspace(request, "initialize", resource=resource, source_options=options)
