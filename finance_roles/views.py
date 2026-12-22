from django.conf import settings
from teaching.commands_queue import queue
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from teaching.models import Task

from teaching.batches import batch

from .case_b01 import APPLICATION_REFERENCE, OPENING_BANK, OPENING_CAPITAL, PAYABLE, RECEIPT_REFERENCE
from .forms import ApplicationForm, AssignmentForm, NoteForm, ReceiptForm
from .models import Exercise, Handoff
from .services import ROLES, available_actions, latest_application, run_action, workbench_tasks


@login_required
@require_http_methods(["GET", "POST"])
def workbench(request, task_id):
    task = get_object_or_404(workbench_tasks(request.user), pk=task_id)
    exercise = Exercise.objects.filter(task=task).select_related("maker", "reviewer", "cashier").first()
    records = exercise.handoffs.select_related("actor", "application").order_by("-pk") if exercise else ()
    history = batch(records, request.GET.get("page", 1) if request.method == "GET" else 1, request=request, section="rows")
    if request.method == "GET" and request.GET.get("section") == "rows":
        return render(request, "finance_roles/handoffs.html", {"history": history})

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
            if settings.DRAFT_KAFKA_ENABLED:
                data = {field: posted.get(field, "") for field in form.fields}
                return queue(request, "roles", task_id, action, data, request.path)
            message = run_action(task_id, request.user, action, form.cleaned_data)
        except Task.DoesNotExist as error:
            raise Http404 from error
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, message)
            return redirect("finance_roles:workbench", task_id=task_id)

    teacher = request.user.pk == task.publication.classroom.teacher_id
    role = "任课教师" if teacher else "小组成员"
    if exercise and not teacher:
        for key, label in ROLES.items():
            if getattr(exercise, f"{key}_id") == request.user.pk:
                role = label + "岗"
                break
    stage = exercise.stage if exercise else None
    step = {
        None: 1, Exercise.Stage.READY: 2, Exercise.Stage.RETURNED: 2,
        Exercise.Stage.REVIEW: 3, Exercise.Stage.PAYMENT: 4, Exercise.Stage.PAID: 5,
    }[stage]
    note = ""
    if stage == Exercise.Stage.RETURNED:
        note = records.filter(action=Handoff.Action.RETURNED).values_list("note", flat=True).first()
    elif stage == Exercise.Stage.PAID and task.status == Task.Status.RETURNED:
        note = task.events.filter(status=Task.Status.RETURNED).order_by("-pk").values_list("body", flat=True).first()
    return render(request, "finance_roles/workbench.html", {
        "is_owner": teacher, "role_label": role, "step": step, "return_note": note,
        "steps": ("分配岗位", "制单申请", "审核付款", "出纳登记", "教师评阅"),
        "task": task, "exercise": exercise, "actions": actions, "form": form,
        "application": application, "posting": getattr(exercise, "posting", None),
        "history": history,
        "request_reference": APPLICATION_REFERENCE, "receipt_reference": RECEIPT_REFERENCE,
        "opening_bank": OPENING_BANK, "opening_capital": OPENING_CAPITAL, "payable": PAYABLE,
    })
