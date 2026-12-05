from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from teaching.models import Task
from teaching.services import visible_tasks

from .case_a01 import ACCOUNTS, SOURCES, build_reports, is_a01
from .forms import RevisionForm, VoucherForm
from .models import VoucherDraft, VoucherSubmission
from .services import save_workbook


@login_required
@require_http_methods(["GET", "POST"])
def edit(request, task_id):
    task = get_object_or_404(visible_tasks(request.user), pk=task_id, student=request.user)
    if not is_a01(task.publication.case):
        raise Http404
    if task.status not in (Task.Status.PENDING, Task.Status.RETURNED):
        return redirect("task", task_id=task_id)
    draft = VoucherDraft.objects.filter(task=task).first()
    latest = (
        VoucherSubmission.objects.filter(event__task=task).order_by("-event_id").first()
        if draft is None else None
    )
    previous = draft or latest
    posted = request.POST if request.method == "POST" else None
    action = request.POST.get("action")
    submitting = action == "submit"
    revision_form = RevisionForm(posted, initial={
        "revision": task.revision, "draft_version": draft.version if draft else 0,
    })
    rows = [
        (source, VoucherForm(
            posted, prefix=source.code,
            initial=previous.vouchers.get(source.code, {}) if previous else {},
            submitting=submitting,
        ))
        for source in SOURCES
    ]
    if request.method == "POST":
        valid_rows = [form.is_valid() for _, form in rows]
        if action not in ("save", "submit"):
            revision_form.add_error(None, "请选择保存草稿或提交凭证。")
        elif revision_form.is_valid() and all(valid_rows):
            try:
                save_workbook(
                    task_id, request.user, {source.code: form.voucher() for source, form in rows},
                    revision_form.cleaned_data["revision"], revision_form.cleaned_data["draft_version"],
                    submitting,
                )
            except Task.DoesNotExist as error:
                raise Http404 from error
            except ValidationError as error:
                revision_form.add_error(None, error)
            else:
                if submitting:
                    messages.success(request, "凭证已提交，账簿和报表已生成。")
                    return redirect("task", task_id=task_id)
                messages.success(request, "草稿已保存。")
                return redirect("basic_accounting:edit", task_id=task_id)
    return render(request, "basic_accounting/edit.html", {
        "task": task, "rows": rows, "revision_form": revision_form,
    })


@login_required
@require_GET
def submission(request, task_id, event_id):
    task = get_object_or_404(visible_tasks(request.user), pk=task_id)
    entry = get_object_or_404(
        VoucherSubmission.objects.select_related("event__actor"), event_id=event_id, event__task=task
    )
    vouchers = [
        {
            "source": source,
            "memo": entry.vouchers[source.code]["memo"],
            "debit": ACCOUNTS[entry.vouchers[source.code]["debit_account"]],
            "credit": ACCOUNTS[entry.vouchers[source.code]["credit_account"]],
            "amount": entry.vouchers[source.code]["debit_amount"],
        }
        for source in SOURCES
    ]
    return render(request, "basic_accounting/submission.html", {
        "task": task, "entry": entry, "vouchers": vouchers, "reports": build_reports(entry.vouchers),
    })
