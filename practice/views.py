from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from basic_accounting.case_a01 import build_reports, voucher_rows
from basic_accounting.forms import voucher_forms

from .access import student_required
from .models import PracticeAttempt
from .services import available_cases, owned_attempts, save_attempt, start_attempt


class RevisionForm(forms.Form):
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)


@student_required
@require_GET
def home(request):
    drafts = owned_attempts(request.user).filter(completed_at__isnull=True).order_by("-updated_at")
    return render(request, "practice/home.html", {"drafts": drafts})


@student_required
@require_GET
def catalog(request):
    active_cases = owned_attempts(request.user).filter(completed_at__isnull=True).values_list("case_id", flat=True)
    return render(request, "practice/catalog.html", {
        "cases": available_cases(), "active_cases": set(active_cases),
    })


@student_required
@require_POST
def start(request, case_id):
    case = get_object_or_404(available_cases(), pk=case_id)
    attempt = start_attempt(request.user, case)
    return redirect("practice:edit", attempt_id=attempt.pk)


@student_required
@require_GET
def history(request):
    completed = owned_attempts(request.user).filter(completed_at__isnull=False).order_by("-completed_at", "-pk")
    page = Paginator(completed, 20).get_page(request.GET.get("page"))
    return render(request, "practice/history.html", {"page": page})


@student_required
@require_http_methods(["GET", "POST"])
def edit(request, attempt_id):
    attempt = get_object_or_404(owned_attempts(request.user), pk=attempt_id)
    if attempt.completed_at:
        return redirect("practice:result", attempt_id=attempt.pk)

    posted = request.POST if request.method == "POST" else None
    action = request.POST.get("action")
    revision = RevisionForm(posted, initial={"revision": attempt.revision})
    rows = voucher_forms(posted, attempt.vouchers, submitting=action == "submit")
    if posted is not None:
        valid_rows = [form.is_valid() for _, form in rows]
        if action not in ("save", "submit"):
            revision.add_error(None, "请选择保存进度或提交评分。")
        elif revision.is_valid() and all(valid_rows):
            try:
                save_attempt(
                    attempt.pk, request.user, {source.code: form.voucher() for source, form in rows},
                    revision.cleaned_data["revision"], submit=action == "submit",
                )
            except PracticeAttempt.DoesNotExist as error:
                raise Http404 from error
            except ValidationError as error:
                revision.add_error(None, error)
            else:
                if action == "submit":
                    return redirect("practice:result", attempt_id=attempt.pk)
                messages.success(request, "实训进度已保存。")
                return redirect("practice:home")

    return render(request, "practice/edit.html", {"attempt": attempt, "rows": rows, "revision": revision})


@student_required
@require_GET
def result(request, attempt_id):
    attempt = get_object_or_404(owned_attempts(request.user), pk=attempt_id, completed_at__isnull=False)
    return render(request, "practice/result.html", {
        "attempt": attempt, "vouchers": voucher_rows(attempt.vouchers),
        "reports": build_reports(attempt.vouchers, attempt.opening_balances),
    })
