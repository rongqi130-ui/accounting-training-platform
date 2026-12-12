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


def _workspace(request, page, **context):
    return render(request, f"teaching/accounting_ui/{page}.html", {
        "accounting_page": page,
        "book_collection": reverse("books:collection"),
        "overview_pattern": reverse("accounting_ui:overview", args=[UUID(int=0)]),
        "initialize_pattern": reverse("accounting_ui:initialize", args=[0]),
        "resource_pattern": reverse("resources:detail", args=[0]),
        "actor_scope": salted_hmac("accounting-ui-tab", str(request.user.pk)).hexdigest(),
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
