from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from teaching.models import Task

from .case_b01 import APPLICATION_REFERENCE, OPENING_BANK, OPENING_CAPITAL, PAYABLE, RECEIPT_REFERENCE
from .forms import ApplicationForm, AssignmentForm, NoteForm, ReceiptForm
from .models import Exercise
from .services import ROLES, available_actions, latest_application, run_action, workbench_tasks


@login_required
@require_http_methods(["GET", "POST"])
def workbench(request, task_id):
    task = get_object_or_404(workbench_tasks(request.user), pk=task_id)
    exercise = Exercise.objects.filter(task=task).select_related("maker", "reviewer", "cashier").first()
    application = latest_application(exercise) if exercise else None
    actions = available_actions(task, exercise, request.user)
    initial = {"revision": exercise.revision if exercise else 0}
    posted = request.POST if request.method == "POST" else None
    action = posted.get("action") if posted is not None else next(iter(actions), None)
    duplicate = (
        action == "pay" and exercise and exercise.cashier_id == request.user.pk
        and exercise.stage == Exercise.Stage.PAID
    )
    if posted is not None and action not in actions and not duplicate:
        messages.error(request, "当前岗位或流程状态不能执行此操作。")
        return redirect("finance_roles:workbench", task_id=task_id)

    form = None

    if action == "assign":
        if exercise:
            initial.update({role: getattr(exercise, f"{role}_id") for role in ROLES})
        form = AssignmentForm(task, posted, initial=initial)
    elif action == "apply":
        initial["amount"] = PAYABLE
        if application:
            initial.update(purpose=application.purpose, supporting_note=application.supporting_note)
        form = ApplicationForm(posted, initial=initial)
    elif action == "pay":
        form = ReceiptForm(posted, initial=initial)
    elif action:
        form = NoteForm(posted, initial=initial)

    if posted is not None and form.is_valid():
        try:
            message = run_action(task_id, request.user, action, form.cleaned_data)
        except Task.DoesNotExist as error:
            raise Http404 from error
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, message)
            return redirect("finance_roles:workbench", task_id=task_id)

    return render(request, "finance_roles/workbench.html", {
        "task": task, "exercise": exercise, "actions": actions, "form": form,
        "application": application, "posting": getattr(exercise, "posting", None),
        "history": exercise.handoffs.select_related("actor", "application") if exercise else (),
        "request_reference": APPLICATION_REFERENCE, "receipt_reference": RECEIPT_REFERENCE,
        "opening_bank": OPENING_BANK, "opening_capital": OPENING_CAPITAL, "payable": PAYABLE,
    })
