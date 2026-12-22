"""Student task workspace and teacher review of immutable submissions."""
from uuid import UUID, uuid4

from django.conf import settings
from .commands_queue import queue
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpResponseNotAllowed, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.timezone import now
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from . import accounting_ui_views as workspace
from . import book_api as api
from .batches import batch
from .case_design import DOCUMENT_FIELDS, DOCUMENT_TYPES
from .dynamic_training import (
    assessment_limit, available_return, report_draft, report_schema, return_to_student,
    save_report, score_policy, submit, teacher_task,
)
from .models import DynamicAssignment, Task
from .reports.state import read_report_state
from .student_access import StudentBookAccess, task_is_open
from .teaching_publish import initialize_student_book
from .teaching_publish_views import student_task_or_404


def _workspace_book(request, book_id):
    try:
        return get_object_or_404(
            StudentBookAccess(request.user).books().select_related("student_task__publication__dynamic_assignment",
                                                                  "student_task__publication__case"), pk=book_id,
        )
    except PermissionDenied as error:
        raise Http404 from error


def automatic_book(request, book_id):
    book = _workspace_book(request, book_id)
    if book.student_task.publication.dynamic_assignment.report_mode != DynamicAssignment.ReportMode.AUTOMATIC:
        raise Http404
    return book


@login_required
@never_cache
@require_GET
def book_page(request, book_id, page, voucher_id=None, kind=None):
    book = _workspace_book(request, book_id)
    task = book.student_task
    writable = task_is_open(task)
    if page == "voucher_editor" and voucher_id is None and not writable:
        return redirect("student_ui:voucher-list", book_id=book_id)
    links = workspace._voucher_links(book_id, api_namespace="student_api", ui_namespace="student_ui")
    links.pop("book_id")
    context = workspace._book_navigation(book_id, namespace="student_ui")
    context.update(links)
    report_url = (reverse("student_ui:report-balance-sheet", args=[book_id])
                  if task.publication.dynamic_assignment.report_mode == DynamicAssignment.ReportMode.AUTOMATIC
                  else reverse("student_report_draft", args=[task.pk]))
    context.update(student_task=task, task_writable=writable, report_page=report_url,
                   task_url=reverse("task", args=[task.pk]))
    if page in ("account_ledger", "book_ledger"):
        context["ledger_query"] = reverse(f"student_api:ledger-{kind}", args=[book_id])
        if page == "book_ledger":
            context.update(ledger_kind=kind, ledger_title="动态总账" if kind == "general" else "试算平衡表")
    if page == "voucher_editor":
        context["voucher_id"] = str(voucher_id) if voucher_id else None
    return workspace._workspace(request, page, book_id=str(book_id), **context)


def task_page(request, task, *, teacher):
    if request.method != "GET":
        return HttpResponseNotAllowed(["GET"])
    if teacher:
        try:
            task = teacher_task(request.user, task.pk)
        except (PermissionDenied, Task.DoesNotExist) as error:
            raise Http404 from error
    else:
        task = student_task_or_404(request, task.pk)
    assignment = task.publication.dynamic_assignment
    records = task.dynamic_submissions.select_related("event").defer("snapshot", "grading")
    returns = task.events.filter(status=Task.Status.RETURNED).order_by("-pk")
    visible_scores = teacher or assignment.mode == DynamicAssignment.Mode.PRACTICE or now() >= assignment.ends_at
    section = request.GET.get("section")
    if section in ("submissions", "return_events"):
        return render(request, f"teaching/{section}_rows.html", {
            section: batch(records if section == "submissions" else returns, request.GET.get("page", 1), request=request, section=section),
            "task": task, "teacher": teacher, "assignment": assignment, "visible_scores": visible_scores,
        })
    submissions = batch(records, request=request, section="submissions")
    count = submissions.paginator.count
    effective = None
    if visible_scores and count:
        if score_policy(assignment) == DynamicAssignment.ScorePolicy.HIGHEST:
            effective = records.exclude(score=None).order_by("-score", "-attempt").first()
        else:
            effective = submissions[0]
    book = getattr(task, "student_book", None) if teacher else StudentBookAccess(request.user).books().filter(
        student_task=task,
    ).first()
    source = None if teacher else task.publication.case.content_snapshot
    documents = [
        {**document, "kind_label": DOCUMENT_TYPES[document["kind"]][0], "display_fields": [
            (DOCUMENT_FIELDS[name][0], value) for name, value in document["fields"].items()
        ]}
        for document in source.source_documents
    ] if not teacher else []
    limit = assessment_limit(assignment)
    writable = task_is_open(task)
    return render(request, "teaching/dynamic_task_detail.html", {
        "task": task, "assignment": assignment, "teacher": teacher, "book": book, "source": source, "documents": documents,
        "submissions": submissions, "visible_scores": visible_scores, "effective": effective,
        "return_events": batch(returns, request=request, section="return_events"),
        "can_return": teacher and available_return(task, count), "writable": writable,
        "can_submit": writable and book and (not limit or count < limit),
        "attempt_limit": limit, "request_key": uuid4(),
    })


@login_required
@require_POST
def start(request, task_id):
    try:
        book, _ = initialize_student_book(request.user, task_id)
    except (PermissionDenied, Task.DoesNotExist) as error:
        raise Http404 from error
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
        return redirect("task", task_id=task_id)
    return redirect("student_ui:overview", book_id=book.pk)


def _revision(value):
    if not isinstance(value, (str, int)) or isinstance(value, bool) or not str(value).isascii() or not str(value).isdigit():
        raise ValidationError("请刷新任务页面后重试。")
    value = str(value)
    if len(value) > 10:
        raise ValidationError("请刷新任务页面后重试。")
    return int(value)


@login_required
@never_cache
@require_POST
def submit_task(request, task_id):
    try:
        key = UUID(request.POST.get("request_key", ""))
        revision = _revision(request.POST.get("revision"))
        if settings.DRAFT_KAFKA_ENABLED:
            student_task_or_404(request, task_id)
            return queue(request, "dynamic", task_id, "submit",
                         {"revision": revision, "request_key": str(key)}, reverse("task", args=[task_id]))
        submit(request.user, task_id, revision, key)
    except (PermissionDenied, Task.DoesNotExist) as error:
        raise Http404 from error
    except ValueError:
        messages.error(request, "提交标识无效，请刷新任务页面。")
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
    else:
        messages.success(request, "本次实训已提交，作答已锁定。")
    return redirect("task", task_id=task_id)


@login_required
@never_cache
@require_POST
def return_task(request, task_id):
    try:
        if settings.DRAFT_KAFKA_ENABLED:
            teacher_task(request.user, task_id)
            reason = request.POST.get("reason", "").strip()
            if not reason or len(reason) > 2000:
                raise ValidationError("请输入退回原因，最多 2000 个字符。")
            return queue(request, "dynamic", task_id, "return",
                         {"revision": _revision(request.POST.get("revision")), "reason": reason},
                         reverse("task", args=[task_id]))
        return_to_student(request.user, task_id, _revision(request.POST.get("revision")),
                          request.POST.get("reason", ""))
    except (PermissionDenied, Task.DoesNotExist) as error:
        raise Http404 from error
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
    else:
        messages.success(request, "本次实训已退回，学生可以继续实训。")
    return redirect("task", task_id=task_id)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def report_entry(request, task_id):
    task = student_task_or_404(request, task_id)
    assignment = task.publication.dynamic_assignment
    book = get_object_or_404(StudentBookAccess(request.user).books(), student_task=task)
    if assignment.report_mode != DynamicAssignment.ReportMode.INDEPENDENT:
        raise Http404
    if request.method == "POST":
        try:
            payload = api.read_json_body(request)
            api.require_object_keys(payload, {"revision", "amounts"}, ("revision", "amounts"))
            revision = save_report(request.user, task_id, _revision(payload["revision"]), payload["amounts"])
        except (PermissionDenied, Task.DoesNotExist) as error:
            raise Http404 from error
        except api.BookApiError as error:
            return api.error_response(error)
        except ValidationError as error:
            return JsonResponse({"errors": error.messages}, status=409 if getattr(error, "code", None) == "stale_task" else 422)
        return JsonResponse({"revision": revision})
    try:
        state = read_report_state(StudentBookAccess(request.user), book.pk)
    except ValidationError:
        state = None
    amounts = report_draft(task)
    schema = report_schema(task, state=state)
    for table in schema:
        for row in table["rows"]:
            for cell in row["cells"]:
                cell["amount"] = amounts.get(cell["key"], "")
    return render(request, "teaching/student_report_entry.html", {
        "task": task, "assignment": assignment, "reports": schema, "writable": task_is_open(task),
        "amounts": amounts,
    })


@login_required
@never_cache
@require_GET
def review_submission(request, task_id, attempt, *, student=False):
    if student:
        task = student_task_or_404(request, task_id)
    else:
        try:
            task = teacher_task(request.user, task_id)
        except (PermissionDenied, Task.DoesNotExist) as error:
            raise Http404 from error
    result = get_object_or_404(task.dynamic_submissions.select_related("event", "case_version"), attempt=attempt)
    config = result.snapshot["config"]
    reports = []
    labels = {"balance_sheet": "资产负债表", "income_statement": "利润表"}
    for kind, standard in result.snapshot.get("standard_reports", {}).items():
        if kind not in labels:
            continue
        actual = result.snapshot.get("derived_reports", {}).get(kind, {})
        own = {row["id"]: row["amounts"] for row in actual.get("items", [])}
        automatic = config["report_mode"] == DynamicAssignment.ReportMode.AUTOMATIC
        columns = standard["columns"] if not student or not automatic else actual.get("columns", [])
        rows = []
        for item in standard["items"]:
            for column in columns:
                key = column["key"]
                if column["available"]:
                    answer = result.snapshot["amounts"].get(f'{item["id"]}.{key}')
                    expected = own.get(item["id"], {}).get(key)
                    row = {"label": item["label"], "column": column["label"],
                           "submitted": expected if student and automatic else answer}
                    if not student:
                        row.update(expected=expected, standard=item["amounts"][key])
                    rows.append(row)
        if rows:
            reports.append({"title": labels[kind], "rows": rows})
    assignment = task.publication.dynamic_assignment
    visible_scores = not student or assignment.mode == DynamicAssignment.Mode.PRACTICE or now() >= assignment.ends_at
    scores = {"voucher_score": result.voucher_score, "report_score": result.report_score, "score": result.score}
    return render(request, "teaching/dynamic_submission_review.html", {
        "task": task, "attempt": result.attempt, "case_version": result.case_version, "submitted_at": result.event.created_at,
        "vouchers": result.snapshot["vouchers"], "reports": reports, "config": config,
        "scores": scores if visible_scores else None, "grading": None if student else result.grading,
        "student_view": student,
    })
