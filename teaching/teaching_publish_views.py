from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import content_disposition_header
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .accounting_books import BOOK_FIELDS
from .case_design import find_record
from .models import CaseResource, PublishedCase, Task
from .reports.report_service import BALANCE, INCOME
from .resource_views import editable_drafts, resource_teacher
from .teaching_publish import (
    PublicationBlocked, assign_case, assigned_task, check_case, initialize_student_book, publish_case,
)
from .teaching_publish_forms import AssignmentForm, ReleaseForm


@resource_teacher
@require_http_methods(["GET", "POST"])
def release_case(request, resource_id):
    resource = get_object_or_404(editable_drafts(request.user), pk=resource_id)
    form = ReleaseForm(request.POST if request.method == "POST" else None, initial={"revision": resource.revision})
    status = 200
    diagnostics = None
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                version = publish_case(request.user, resource_id, form.cleaned_data["revision"])
            except PublicationBlocked as error:
                diagnostics = error.diagnostics
                status = 422
            except ValidationError as error:
                form.add_error(None, error)
                status = 409
            else:
                messages.success(request, "案例版本已发布。")
                return redirect("resources:released_version", resource_id=resource_id, version_id=version.pk)
    if diagnostics is None:
        try:
            resource, diagnostics = check_case(request.user, resource_id)
        except CaseResource.DoesNotExist as error:
            raise Http404 from error
    if status == 409:
        form = ReleaseForm(initial={"revision": resource.revision})
        messages.error(request, "发布未完成。请查看当前修订的检查结果后重试。")
    elif not form.is_bound:
        form = ReleaseForm(initial={"revision": resource.revision})
    release = resource.teaching_releases.filter(draft_revision=resource.revision).only("version_id").first()
    return render(request, "teaching/resources/release.html", {
        "resource": resource, "form": form, "diagnostics": diagnostics, "release": release,
        "can_publish": not release and not any(row["level"] == "blocking" for row in diagnostics),
    }, status=status)


@resource_teacher
@require_GET
def released_version(request, resource_id, version_id):
    release = get_object_or_404(PublishedCase.objects.select_related("version"), version_id=version_id,
                                resource_id=resource_id, resource__creator=request.user)
    return render(request, "teaching/resources/released_version.html", {
        "release": release, "balance": release.standard_reports[BALANCE], "income": release.standard_reports[INCOME],
    })


@resource_teacher
@require_http_methods(["GET", "POST"])
def assign(request):
    form = AssignmentForm(
        request.user, request.POST if request.method == "POST" else None,
        initial={"case": request.GET.get("case"), "classroom": request.GET.get("classroom")},
    )
    if request.method == "POST" and form.is_valid():
        try:
            assignment = assign_case(request.user, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "动态实训任务已布置。")
            return redirect("classroom", classroom_id=assignment.publication.classroom_id)
    return render(request, "teaching/dynamic_assignment.html", {"form": form},
                  status=400 if request.method == "POST" else 200)


def student_task_or_404(request, task_id):
    try:
        return assigned_task(request.user, task_id)
    except (Task.DoesNotExist, PermissionDenied) as error:
        raise Http404 from error


@never_cache
@require_GET
def student_case(request, task_id):
    task = student_task_or_404(request, task_id)
    version = task.publication.case
    assignment = task.publication.dynamic_assignment
    snapshot = version.content_snapshot
    materials = {field: getattr(snapshot, field) for field in BOOK_FIELDS}
    materials["source_documents"] = [
        {**doc, "attachment_url": reverse("student_case_attachment", args=[task_id, doc["id"]])
         if doc.get("has_attachment") else None}
        for doc in snapshot.source_documents
    ]
    book = getattr(task, "student_book", None)
    return JsonResponse({
        "task": {"id": task.pk, "title": assignment.title, "instructions": assignment.instructions,
                 "starts_at": assignment.starts_at, "ends_at": assignment.ends_at, "mode": assignment.mode,
                 "report_mode": assignment.report_mode, "status": task.status},
        "case": {"id": version.pk, "code": version.code, "version": version.version, "title": version.title,
                 "instructions": version.instructions},
        "materials": materials, "book_id": book.pk if book else None,
        "initialize_book_url": reverse("student_initialize_book", args=[task_id]),
    })


@never_cache
@require_GET
def student_attachment(request, task_id, document_id):
    source = student_task_or_404(request, task_id).publication.case.content_snapshot
    document = find_record(source.source_documents, str(document_id))
    if not document or not document.get("has_attachment"):
        raise Http404
    item = get_object_or_404(source.document_attachments, document_id=document_id)
    response = HttpResponse(item.data, content_type=item.content_type)
    response["Content-Disposition"] = content_disposition_header(True, item.name)
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@require_POST
def student_initialize(request, task_id):
    try:
        book, created = initialize_student_book(request.user, task_id)
    except (Task.DoesNotExist, PermissionDenied) as error:
        raise Http404 from error
    except ValidationError as error:
        return JsonResponse({"errors": error.messages}, status=409)
    return JsonResponse({"book_id": book.pk}, status=201 if created else 200)
