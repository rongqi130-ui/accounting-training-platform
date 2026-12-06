from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from basic_accounting.case_a01 import build_reports, voucher_rows
from basic_accounting.forms import voucher_forms

from .access import student_required
from .catalog import CASE_CATEGORIES, CATEGORIES, available_cases
from .grading import grading_details
from .models import PracticeAttempt
from .services import CompletedAttempt, DraftConflict, owned_attempts, save_attempt, start_attempt


class RevisionForm(forms.Form):
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)


def vouchers_from(rows):
    return {source.code: form.voucher() for source, form in rows}


def practice_forms(data, vouchers, *, submitting):
    rows = voucher_forms(data, vouchers, submitting=submitting)
    for _, form in rows:
        for name in ("debit_amount", "credit_amount"):
            # Keep the typed text recoverable even while a decimal amount is incomplete.
            form.fields[name].widget = forms.TextInput(attrs={"inputmode": "decimal"})
    return rows


@never_cache
@student_required
@require_GET
def home(request):
    drafts = owned_attempts(request.user).filter(completed_at__isnull=True).order_by("-updated_at")
    return render(request, "practice/home.html", {"drafts": drafts})


@student_required
@require_GET
def catalog(request):
    active_cases = owned_attempts(request.user).filter(completed_at__isnull=True).values_list("case_id", flat=True)
    query = request.GET.get("q", "").strip()[:120]
    category = request.GET.get("category", "")
    cases = [
        (case, CATEGORIES[CASE_CATEGORIES[case.code, case.version]])
        for case in available_cases(category, query)
    ]
    return render(request, "practice/catalog.html", {
        "cases": cases, "active_cases": set(active_cases), "categories": CATEGORIES,
        "category": category, "query": query,
    })


@student_required
@require_POST
def start(request, case_id):
    case = get_object_or_404(available_cases(), pk=case_id)
    attempt = start_attempt(request.user, case)
    return redirect("practice:edit", attempt_id=attempt.pk)


@never_cache
@student_required
@require_GET
def history(request):
    completed = owned_attempts(request.user).filter(completed_at__isnull=False).order_by("-completed_at", "-pk")
    page = Paginator(completed, 20).get_page(request.GET.get("page"))
    return render(request, "practice/history.html", {"page": page})


@never_cache
@student_required
@require_POST
def autosave(request, attempt_id):
    attempt = get_object_or_404(owned_attempts(request.user), pk=attempt_id)
    if attempt.completed_at is not None:
        return JsonResponse({"status": "completed"}, status=409)
    revision = RevisionForm(request.POST)
    rows = practice_forms(request.POST, attempt.vouchers, submitting=False)
    valid_rows = [form.is_valid() for _, form in rows]
    if not revision.is_valid() or not all(valid_rows):
        return JsonResponse({"status": "invalid"}, status=400)
    try:
        attempt = save_attempt(
            attempt.pk, request.user, vouchers_from(rows), revision.cleaned_data["revision"],
            submit=False, replay=request.POST.get("replay") == "1",
        )
    except PracticeAttempt.DoesNotExist as error:
        raise Http404 from error
    except CompletedAttempt:
        return JsonResponse({"status": "completed"}, status=409)
    except DraftConflict:
        return JsonResponse({"status": "conflict"}, status=409)
    return JsonResponse({"status": "saved", "revision": attempt.revision})


@never_cache
@student_required
@require_http_methods(["GET", "POST"])
def edit(request, attempt_id):
    attempt = get_object_or_404(owned_attempts(request.user), pk=attempt_id)
    if attempt.completed_at:
        return redirect("practice:result", attempt_id=attempt.pk)

    posted = request.POST if request.method == "POST" else None
    action = request.POST.get("action")
    revision = RevisionForm(posted, initial={"revision": attempt.revision})
    rows = practice_forms(posted, attempt.vouchers, submitting=action == "submit")
    if posted is not None:
        valid_rows = [form.is_valid() for _, form in rows]
        if action not in ("save", "submit"):
            revision.add_error(None, "请选择保存进度或提交评分。")
        elif revision.is_valid() and all(valid_rows):
            try:
                save_attempt(
                    attempt.pk, request.user, vouchers_from(rows),
                    revision.cleaned_data["revision"], submit=action == "submit",
                )
            except PracticeAttempt.DoesNotExist as error:
                raise Http404 from error
            except DraftConflict:
                revision.add_error(None, "练习内容已更新，请刷新后再操作。")
            else:
                if action == "submit":
                    return redirect("practice:result", attempt_id=attempt.pk)
                messages.success(request, "实训进度已保存。")
                return redirect("practice:home")
        if action == "submit" and owned_attempts(request.user).filter(
            pk=attempt.pk, completed_at__isnull=False,
        ).exists():
            return redirect("practice:result", attempt_id=attempt.pk)

    return render(request, "practice/edit.html", {
        "attempt": attempt, "rows": rows, "revision": revision, "has_post": posted is not None,
    })


@never_cache
@student_required
@require_GET
def result(request, attempt_id):
    attempts = owned_attempts(request.user)
    attempt = get_object_or_404(attempts, pk=attempt_id, completed_at__isnull=False)
    pending = attempts.filter(case_id=attempt.case_id, completed_at__isnull=True).first()
    return render(request, "practice/result.html", {
        "attempt": attempt, "pending": pending,
        "vouchers": voucher_rows(attempt.vouchers),
        "reports": build_reports(attempt.vouchers, attempt.opening_balances),
        "details": grading_details(attempt),
    })


@never_cache
@student_required
@require_GET
def mistakes(request):
    completed = owned_attempts(request.user).filter(completed_at__isnull=False, score__lt=100)
    page = Paginator(completed.order_by("-completed_at", "-pk"), 20).get_page(request.GET.get("page"))
    for attempt in page:
        attempt.mistake_count = sum(item["score"] < item["maximum"] for item in grading_details(attempt))
    return render(request, "practice/mistakes.html", {"page": page})


@never_cache
@student_required
@require_GET
def mistake_detail(request, attempt_id):
    attempt = get_object_or_404(owned_attempts(request.user), pk=attempt_id, completed_at__isnull=False, score__lt=100)
    details = [item for item in grading_details(attempt) if item["score"] < item["maximum"]]
    return render(request, "practice/mistake_detail.html", {"attempt": attempt, "details": details})
