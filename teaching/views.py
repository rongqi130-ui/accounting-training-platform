from uuid import uuid4

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from basic_accounting.case_a01 import is_a01
from finance_roles.case_b01 import is_b01

from .forms import ClassroomForm, EnrollmentForm, PublishForm, TaskActionForm, TeamForm
from .models import Classroom, Task
from .services import TEACHER_GROUP, is_teacher, publish_tasks, record_task_action, save_enrollment, visible_tasks


@login_required
@require_GET
def dashboard(request):
    return render(request, "teaching/dashboard.html", {
        "classrooms": request.user.owned_classrooms.order_by("name"),
        "tasks": visible_tasks(request.user).exclude(
            publication__classroom__teacher=request.user
        ).select_related("finance_exercise", "publication__dynamic_assignment").order_by("-publication__created_at", "id"),
        "can_create": is_teacher(request.user),
    })


@login_required
@require_http_methods(["GET", "POST"])
def create_classroom(request):
    if not is_teacher(request.user):
        raise PermissionDenied
    form = ClassroomForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        classroom = form.save(commit=False)
        classroom.teacher = request.user
        classroom.save()
        return redirect("classroom", classroom_id=classroom.pk)
    return render(request, "teaching/create_classroom.html", {"form": form})


def classroom_page(request, classroom, *, team_form=None, enrollment_form=None, publish_form=None):
    return render(request, "teaching/classroom.html", {
        "classroom": classroom,
        "teams": classroom.teams.order_by("name"),
        "enrollments": classroom.enrollments.select_related("student", "team").order_by("student__username"),
        "tasks": visible_tasks(request.user).filter(publication__classroom=classroom)
        .select_related("finance_exercise", "publication__dynamic_assignment")
        .order_by("-publication__created_at", "id"),
        "team_form": team_form if team_form is not None else TeamForm(),
        "enrollment_form": enrollment_form if enrollment_form is not None else EnrollmentForm(classroom),
        "publish_form": publish_form if publish_form is not None
        else PublishForm(initial={"request_key": uuid4()}),
    })


@login_required
@require_GET
def classroom_detail(request, classroom_id):
    classroom = get_object_or_404(request.user.owned_classrooms, pk=classroom_id)
    return classroom_page(request, classroom)


@login_required
@require_POST
def add_team(request, classroom_id):
    classroom = get_object_or_404(request.user.owned_classrooms, pk=classroom_id)
    form = TeamForm(request.POST)
    if not form.is_valid():
        return classroom_page(request, classroom, team_form=form)
    _, created = classroom.teams.get_or_create(name=form.cleaned_data["name"])
    if not created:
        form.add_error("name", "该班已存在同名小组。")
        return classroom_page(request, classroom, team_form=form)
    return redirect("classroom", classroom_id=classroom.pk)


@login_required
@require_POST
def add_enrollment(request, classroom_id):
    classroom = get_object_or_404(request.user.owned_classrooms, pk=classroom_id)
    form = EnrollmentForm(classroom, request.POST)
    if not form.is_valid():
        return classroom_page(request, classroom, enrollment_form=form)

    student = get_user_model().objects.filter(
        username=form.cleaned_data["username"], is_active=True, is_staff=False
    ).exclude(groups__name=TEACHER_GROUP).first()
    if student is None or student.pk == request.user.pk:
        form.add_error("username", "未找到可添加的学生账号。")
        return classroom_page(request, classroom, enrollment_form=form)
    try:
        save_enrollment(classroom, student, form.cleaned_data["team"])
    except ValidationError as error:
        form.add_error("team", error)
        return classroom_page(request, classroom, enrollment_form=form)
    return redirect("classroom", classroom_id=classroom.pk)


@login_required
@require_POST
def publish(request, classroom_id):
    classroom = get_object_or_404(request.user.owned_classrooms, pk=classroom_id)
    form = PublishForm(request.POST)
    if form.is_valid():
        try:
            publish_tasks(classroom, form.cleaned_data["case"], form.cleaned_data["request_key"])
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "任务已发布。")
            return redirect("classroom", classroom_id=classroom.pk)
    return classroom_page(request, classroom, publish_form=form)


@login_required
@require_http_methods(["GET", "POST"])
def task_detail(request, task_id):
    task = get_object_or_404(visible_tasks(request.user).select_related("publication__dynamic_assignment"), pk=task_id)
    teacher = task.publication.classroom.teacher_id == request.user.pk
    if assignment := getattr(task.publication, "dynamic_assignment", None):
        if request.method == "POST":
            return HttpResponseNotAllowed(["GET"])
        return render(request, "teaching/dynamic_task_detail.html", {
            "task": task, "assignment": assignment, "teacher": teacher,
        })
    structured = is_a01(task.publication.case)
    role_based = is_b01(task.publication.case)
    can_submit = not teacher and task.status in (Task.Status.PENDING, Task.Status.RETURNED)
    if request.method == "POST" and role_based and not teacher:
        return redirect("finance_roles:workbench", task_id=task_id)
    if request.method == "POST" and structured and not teacher:
        if can_submit:
            return redirect("basic_accounting:edit", task_id=task_id)
        return redirect("task", task_id=task_id)
    form = TaskActionForm(
        request.POST if request.method == "POST" else None,
        initial={"revision": task.revision},
    )
    if request.method == "POST" and form.is_valid():
        try:
            record_task_action(
                task_id, request.user, request.POST.get("action"),
                form.cleaned_data["body"], form.cleaned_data["revision"],
            )
        except Task.DoesNotExist as error:
            raise Http404 from error
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
            return redirect("task", task_id=task_id)
        else:
            return redirect("task", task_id=task_id)
    return render(request, "teaching/task.html", {
        "task": task,
        "events": task.events.select_related("actor", "voucher_submission"),
        "form": form,
        "teacher": teacher,
        "can_review": teacher and task.status == Task.Status.SUBMITTED,
        "structured": structured,
        "role_based": role_based,
        "can_edit_vouchers": structured and can_submit,
        "can_submit": can_submit and not (structured or role_based),
    })
