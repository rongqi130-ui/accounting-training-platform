from uuid import uuid4

from django.conf import settings
from django.contrib import messages
from teaching.task_queue import enqueue
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q
from django.http import Http404
from django.urls import reverse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from basic_accounting.case_a01 import is_a01
from finance_roles.case_b01 import is_b01

from .batches import batch
from .classroom_management import populate_counts
from .forms import ClassroomForm, EnrollmentForm, PublishForm, TaskActionForm, TeamForm
from .grade_queries import effective_value, selected_submissions
from .models import Classroom, Task
from .services import TEACHER_GROUP, is_teacher, publish_tasks, record_task_action, save_enrollment, visible_tasks


@login_required
@require_GET
def dashboard(request):
    teacher = is_teacher(request.user)
    if request.user.is_superuser and not (teacher and request.session.get("platform_role") == "teacher"):
        return redirect("admin_home")
    tasks = visible_tasks(request.user).select_related(
        "finance_exercise", "publication__dynamic_assignment", "student_book"
    )
    selected = None
    if teacher:
        classes = request.user.owned_classrooms.filter(archived_at__isnull=True)
        tasks = tasks.filter(publication__classroom__teacher=request.user, publication__classroom__archived_at__isnull=True)
    else:
        classes = Classroom.objects.filter(enrollments__student=request.user, archived_at__isnull=True).select_related("teacher")
        tasks = tasks.exclude(publication__classroom__teacher=request.user)
        if request.GET.get("classroom"):
            try:
                key = int(request.GET["classroom"])
                if not 0 < key < 2**63:
                    raise Http404
            except ValueError:
                raise Http404
            selected = get_object_or_404(classes, pk=key)
            tasks = tasks.filter(publication__classroom=selected)

    section = request.GET.get("section")
    context = {"can_create": teacher, "selected": selected}
    lists = {
        "classrooms": classes.order_by("name", "pk"),
        "tasks": tasks.order_by("-publication__created_at", "pk"),
    }
    if section and section not in lists:
        raise Http404
    for name, records in lists.items():
        if section and name != section:
            continue
        page = batch(records, request.GET.get("page", 1) if section else 1, request=request, section=name)
        if teacher and name == "classrooms":
            populate_counts(page)
        context[name] = page
    template = f"teaching/dashboard_{section}.html" if section else "teaching/dashboard.html"
    return render(request, template, context)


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
    from .dynamic_training import score_policy

    tabs = {"students": "学生管理", "teams": "小组管理", "publish": "发布案例",
            "review": "作业考评", "grades": "成绩查询"}
    tab = request.GET.get("tab", "review")
    if team_form is not None:
        tab = "teams"
    elif enrollment_form is not None:
        tab = "students"
    elif publish_form is not None:
        tab = "publish"
    if tab not in tabs:
        raise Http404
    partial = request.method == "GET" and request.GET.get("section") == "detail"
    query = request.GET.get("q", "").strip()[:100]
    status = request.GET.get("status", "")
    tasks = visible_tasks(request.user).filter(publication__classroom=classroom)
    context = {
        "classroom": classroom, "can_create": is_teacher(request.user),
        "tab": tab, "tabs": tabs, "query": query, "status": status, "statuses": Task.Status.choices,
    }
    if not partial or tab == "publish":
        context.update(
            student_count=classroom.enrollments.count(), team_count=classroom.teams.count(),
            task_count=tasks.count(), team_form=team_form or TeamForm(),
            enrollment_form=enrollment_form or EnrollmentForm(classroom),
            publish_form=publish_form or PublishForm(initial={"request_key": uuid4()}),
        )
    if tab == "students":
        records = classroom.enrollments.select_related("student", "team").order_by("student__username", "pk")
        if request.GET.get("team"):
            try:
                team_id = int(request.GET["team"])
                if not 0 < team_id < 2**63:
                    raise Http404
            except ValueError:
                raise Http404
            context["selected_team"] = get_object_or_404(classroom.teams, pk=team_id)
            records = records.filter(team_id=team_id)
            if not partial:
                context["enrollment_form"].initial["team"] = team_id
        if query:
            records = records.filter(Q(student__username__icontains=query) | Q(team__name__icontains=query))
    elif tab == "teams":
        records = classroom.teams.annotate(size=Count("enrollment")).order_by("name", "pk")
        if query:
            records = records.filter(name__icontains=query)
    elif tab == "publish":
        return render(request, "teaching/dashboard.html", context)
    else:
        records = tasks.select_related("finance_exercise", "publication__dynamic_assignment", "student_book")
        if query:
            records = records.filter(
                Q(student__username__icontains=query) | Q(team__name__icontains=query)
                | Q(publication__case__title__icontains=query) | Q(publication__case__code__icontains=query)
                | Q(publication__dynamic_assignment__title__icontains=query)
            )
        if status in Task.Status.values:
            records = records.filter(status=status)
        records = records.order_by("-publication__created_at", "pk")
        if tab == "grades":
            records = records.annotate(selected_submission_id=effective_value("pk"))
    page = batch(records, request.GET.get("page", 1), request=request, section="detail")
    if tab == "grades":
        chosen = selected_submissions(page)
        for task in page:
            assignment = getattr(task.publication, "dynamic_assignment", None)
            if assignment:
                task.grade = chosen.get(task.selected_submission_id)
                task.policy_label = assignment.ScorePolicy(score_policy(assignment)).label
    context["rows"] = page
    return render(request, "teaching/classroom_rows.html" if partial else "teaching/dashboard.html", context)


@login_required
@require_GET
def classroom_detail(request, classroom_id):
    classroom = get_object_or_404(request.user.owned_classrooms, pk=classroom_id, archived_at__isnull=True)
    return classroom_page(request, classroom)


@login_required
@require_POST
def add_team(request, classroom_id):
    classroom = get_object_or_404(request.user.owned_classrooms, pk=classroom_id, archived_at__isnull=True)
    form = TeamForm(request.POST)
    if not form.is_valid():
        return classroom_page(request, classroom, team_form=form)
    _, created = classroom.teams.get_or_create(name=form.cleaned_data["name"])
    if not created:
        form.add_error("name", "该班已存在同名小组。")
        return classroom_page(request, classroom, team_form=form)
    return redirect(reverse("classroom", args=[classroom.pk]) + "?tab=teams")


@login_required
@require_POST
def add_enrollment(request, classroom_id):
    classroom = get_object_or_404(request.user.owned_classrooms, pk=classroom_id, archived_at__isnull=True)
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
    return redirect(reverse("classroom", args=[classroom.pk]) + "?tab=students")


@login_required
@require_POST
def publish(request, classroom_id):
    classroom = get_object_or_404(request.user.owned_classrooms, pk=classroom_id, archived_at__isnull=True)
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
    if getattr(task.publication, "dynamic_assignment", None):
        from .dynamic_training_views import task_page

        return task_page(request, task, teacher=teacher)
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
    queue_ticket = None
    if request.method == "POST" and form.is_valid():
        action, body, revision = request.POST.get("action"), form.cleaned_data["body"], form.cleaned_data["revision"]
        try:
            if settings.DRAFT_KAFKA_ENABLED:
                queue_ticket = enqueue(task, request.user, action, revision, body)
            else:
                record_task_action(task_id, request.user, action, body, revision)
                return redirect("task", task_id=task_id)
        except Task.DoesNotExist as error:
            raise Http404 from error
        except ValidationError as error:
            if settings.DRAFT_KAFKA_ENABLED:
                form.add_error(None, error)
            else:
                messages.error(request, " ".join(error.messages))
                return redirect("task", task_id=task_id)
    partial = request.method == "GET" and request.GET.get("section") == "events"
    records = task.events.select_related("actor", "voucher_submission").defer("voucher_submission__vouchers").order_by("-pk")
    return render(request, "teaching/events_rows.html" if partial else "teaching/task.html", {
        "task": task,
        "events": batch(records, request.GET.get("page", 1) if partial else 1, request=request, section="events"),
        "form": form,
        "teacher": teacher,
        "can_review": teacher and task.status == Task.Status.SUBMITTED,
        "structured": structured,
        "role_based": role_based,
        "can_edit_vouchers": structured and can_submit,
        "can_submit": can_submit and not (structured or role_based),
        "queue_ticket": queue_ticket,
    }, status=202 if queue_ticket else 200)
