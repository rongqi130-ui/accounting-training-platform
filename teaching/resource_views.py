from functools import wraps
from uuid import uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, F, OuterRef, Q
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .batches import batch
from .models import Case, CaseAssessment, CaseCategory, CaseContent, CaseDocumentAttachment, CaseResource, Publication, Task
from .resource_forms import CategoryForm, ResourceFilterForm, ResourceForm, visible_categories
from .scoring_rules import bind_rules
from .services import is_teacher


def navigation(request):
    return {"can_manage_resources": is_teacher(request.user)}


def resource_teacher(view):
    @never_cache
    @login_required
    @wraps(view)
    def guarded(request, *args, **kwargs):
        if not is_teacher(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return guarded


def visible_resources(user):
    return CaseResource.objects.filter(Q(creator=user) | Q(creator__isnull=True))


def editable_drafts(user):
    return CaseResource.objects.filter(creator=user, status=CaseResource.Status.DRAFT).filter(
        ~Exists(Case.objects.filter(resource_id=OuterRef("pk"), teaching_release__isnull=True)),
    )


@resource_teacher
@require_GET
def index(request):
    resources = visible_resources(request.user)
    partial = request.GET.get("section") == "resources"
    counts = {} if partial else dict(resources.order_by().values("status").annotate(total=Count("pk")).values_list("status", "total"))
    filters = ResourceFilterForm(request.user, request.GET or None)
    if filters.is_bound:
        filters.is_valid()
        terms = filters.cleaned_data
        if query := terms.get("q"):
            resources = resources.filter(
                Q(code__icontains=query) | Q(title__icontains=query)
                | Q(description__icontains=query) | Q(course__icontains=query)
                | Q(objectives__icontains=query),
            )
        if category := terms.get("category"):
            resources = resources.filter(category=category)
        if status := terms.get("status"):
            resources = resources.filter(status=status)
    page = batch(resources.select_related("category").order_by("-updated_at", "-pk"), request.GET.get("page", 1), request=request, section="resources")
    template = "index_rows" if request.GET.get("section") == "resources" else "index"
    return render(request, f"teaching/resources/{template}.html", {
        "filters": filters, "page": page, "statistics": [
            (label, counts.get(code, 0)) for code, label in CaseResource.Status.choices
        ],
    })


@resource_teacher
@require_GET
def detail(request, resource_id):
    resource = get_object_or_404(visible_resources(request.user).select_related("category", "creator"), pk=resource_id)
    versions = resource.versions.select_related("teaching_release").defer(
        "teaching_release__metadata", "teaching_release__standard_reports",
    ).order_by("-version", "code")
    publications = Publication.objects.filter(
        case__resource=resource, classroom__teacher=request.user,
    )
    return render(request, "teaching/resources/detail.html", {
        "resource": resource, "versions": versions,
        "publication_count": publications.count(),
        "task_count": Task.objects.filter(publication__in=publications).count(),
        "can_edit": editable_drafts(request.user).filter(pk=resource_id).exists(),
    })


@resource_teacher
@require_http_methods(["GET", "POST"])
def create(request):
    form = ResourceForm(request.user, request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        resource = form.save(commit=False)
        resource.creator = request.user
        try:
            resource.save()
        except IntegrityError:
            form.add_error("code", "无法保存该编号，请核对是否已使用。")
        else:
            messages.success(request, "案例草稿已保存。")
            return redirect("resources:detail", resource_id=resource.pk)
    return render(request, "teaching/resources/edit.html", {"form": form, "heading": "新建案例"})


@resource_teacher
@require_http_methods(["GET", "POST"])
def edit(request, resource_id):
    drafts = editable_drafts(request.user)
    resource = get_object_or_404(drafts, pk=resource_id)
    form = ResourceForm(request.user, request.POST if request.method == "POST" else None, instance=resource)
    response_status = 200
    if request.method == "POST" and form.is_valid():
        values = {name: getattr(form.instance, name) for name in ResourceForm.Meta.fields}
        try:
            updated = drafts.filter(pk=resource_id, revision=form.cleaned_data["revision"]).update(
                **values, revision=F("revision") + 1, updated_at=timezone.now(),
            )
        except IntegrityError:
            form.add_error("code", "无法保存该编号，请核对是否已使用。")
        else:
            if updated:
                messages.success(request, "案例草稿已保存。")
                return redirect("resources:detail", resource_id=resource_id)
            form.add_error(None, "草稿已更新或归档。请核对最新内容后再编辑。")
            response_status = 409
    return render(request, "teaching/resources/edit.html", {
        "form": form, "resource": resource, "heading": "编辑案例",
    }, status=response_status)


@resource_teacher
@require_POST
def copy(request, resource_id):
    with transaction.atomic():
        source = get_object_or_404(editable_drafts(request.user).select_for_update(), pk=resource_id)
        values = {name: getattr(source, name) for name in ResourceForm.Meta.fields}
        # Keep any copied draft separate from its source and its future runnable versions.
        suffix = "-COPY-" + uuid4().hex[:8].upper()
        values["code"] = source.code[:20 - len(suffix)] + suffix
        values["title"] = source.title[:115] + "（副本）"
        duplicate = CaseResource.objects.create(creator=request.user, **values)
        if content := CaseContent.objects.filter(draft=source).first():
            duplicated_content = CaseContent.objects.create(
                draft=duplicate, company=content.company, accounts=content.accounts,
                opening_balances=content.opening_balances, transactions=content.transactions,
                source_documents=content.source_documents,
            )
            if assessment := CaseAssessment.objects.filter(content=content).first():
                CaseAssessment.objects.create(
                    content=duplicated_content, reference_answers=assessment.reference_answers,
                    scoring_rules=bind_rules(duplicated_content, assessment.scoring_rules)
                    if isinstance(assessment.scoring_rules, dict) and "scope" in assessment.scoring_rules
                    else assessment.scoring_rules,
                )
            CaseDocumentAttachment.objects.bulk_create([
                CaseDocumentAttachment(
                    content=duplicated_content, document_id=file.document_id, name=file.name,
                    content_type=file.content_type, data=file.data,
                ) for file in content.document_attachments.all()
            ])
    messages.success(request, "已复制为独立的案例草稿。")
    return redirect("resources:edit", resource_id=duplicate.pk)


@resource_teacher
@require_POST
def archive(request, resource_id):
    archived = editable_drafts(request.user).filter(pk=resource_id).update(
        status=CaseResource.Status.ARCHIVED, revision=F("revision") + 1, updated_at=timezone.now(),
    )
    if not archived:
        return redirect("resources:detail", resource_id=get_object_or_404(
            CaseResource.objects.filter(creator=request.user, status=CaseResource.Status.ARCHIVED), pk=resource_id,
        ).pk)
    messages.success(request, "案例已归档，可在资源中心筛选查看。")
    return redirect("resources:detail", resource_id=resource_id)


@resource_teacher
@require_http_methods(["GET", "POST"])
def categories(request, category_id=None):
    category = None
    if category_id is not None:
        category = get_object_or_404(CaseCategory.objects.filter(creator=request.user), pk=category_id)
    form = CategoryForm(
        request.user, request.POST if request.method == "POST" else None, instance=category,
    )
    if request.method == "POST" and form.is_valid():
        item = form.save(commit=False)
        item.creator = request.user
        try:
            # Keep the outer transaction usable when the unique index wins
            # a concurrent create/rename race (including under MySQL).
            with transaction.atomic():
                if category is None:
                    item.save()
                else:
                    item.save(update_fields=["name"])
        except IntegrityError:
            form.add_error("name", "无法保存该名称，请核对是否已使用。")
        else:
            messages.success(request, "案例分类已保存。")
            return redirect("resources:categories")
    page = batch(visible_categories(request.user).order_by("name", "pk"), request.GET.get("page", 1), request=request, section="categories")
    template = "category_rows" if request.method == "GET" and request.GET.get("section") == "categories" else "categories"
    return render(request, f"teaching/resources/{template}.html", {
        "form": form, "category": category, "categories": page,
    })


@resource_teacher
@require_POST
def category_status(request, category_id):
    category = get_object_or_404(CaseCategory.objects.filter(creator=request.user), pk=category_id)
    status = request.POST.get("status")
    if status not in {"archive", "activate"}:
        return HttpResponseBadRequest("未知的分类操作。")
    CaseCategory.objects.filter(pk=category.pk, creator=request.user).update(archived=status == "archive")
    messages.success(request, "分类状态已更新。")
    return redirect("resources:categories")
