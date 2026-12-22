from time import sleep

from django.core.exceptions import ValidationError
from django.db import OperationalError, connection, transaction
from django.db.models import Q

from platform_config.db_errors import is_mysql_deadlock

from .models import Case, CaseResource, Classroom, Enrollment, Publication, Task, TaskEvent

TEACHER_GROUP = "teachers"


def is_teacher(user):
    return user.is_authenticated and user.is_active and user.groups.filter(name=TEACHER_GROUP).exists()


def retry_sqlite_write(operation, *, busy):
    """Retry an entire failed transaction on SQLite contention or a MySQL deadlock.

    A MySQL deadlock (1213) aborts the whole transaction, so retrying is safe
    only for complete, idempotent transactions (request keys, revisions and
    conditional updates). Lock-wait timeouts (1205) are deliberately not
    retried here so the caller can return a clear busy response immediately.
    """
    for delay in (0.025, 0.05, 0.1, 0.2, None):
        try:
            return operation()
        except OperationalError as error:
            if connection.vendor == "sqlite":
                retryable = (
                    "database is locked" in str(error)
                    or "database table is locked" in str(error)
                )
            else:
                retryable = is_mysql_deadlock(error)
            if not retryable:
                raise
            if delay is None or connection.in_atomic_block:
                raise busy from error
            sleep(delay)


def classroom_cases():
    return Case.objects.filter(Q(resource__isnull=True) | Q(resource__status=CaseResource.Status.BUILTIN))


def visible_tasks(user):
    # Resolve the small student/team task-id sets through indexed lookups, then
    # combine with the teacher scope.  The former per-row EXISTS predicates made
    # MySQL scan every historical task for each student dashboard request.
    enrollments = Enrollment.objects.filter(student=user)
    classrooms = enrollments.values("classroom_id")
    teams = enrollments.exclude(team__isnull=True).values("team_id")
    ids = list(Task.objects.filter(student=user).filter(
        Q(publication__classroom_id__in=classrooms)
        | Q(publication__dynamic_assignment__isnull=False)
    ).values_list("id", flat=True))
    ids += list(Task.objects.filter(
        team_id__in=teams, publication__classroom_id__in=classrooms,
    ).values_list("id", flat=True))
    scope = Q(id__in=ids)
    if user.owned_classrooms.exists():
        scope |= Q(publication__classroom__teacher=user)
    return Task.objects.filter(scope).select_related(
        "publication__classroom", "publication__case", "student", "team")


@transaction.atomic
def save_enrollment(classroom, student, team):
    classroom = Classroom.objects.select_for_update().get(pk=classroom.pk)
    if classroom.archived_at:
        raise ValidationError("历史教学班只读。")
    enrollment, created = classroom.enrollments.get_or_create(
        student=student, defaults={"team": team}
    )
    if not created and enrollment.team_id == (team.pk if team else None):
        return
    if (not created or team) and classroom.publications.filter(
            case__mode=Case.Mode.TEAM, dynamic_assignment__isnull=True).exists():
        raise ValidationError("已发布小组任务，本班学生的分组已锁定。")
    if created:
        return
    enrollment.team = team
    enrollment.save(update_fields=["team"])


@transaction.atomic
def publish_tasks(classroom, case, request_key):
    classroom = Classroom.objects.select_for_update().get(pk=classroom.pk)
    if classroom.archived_at:
        raise ValidationError("历史教学班只读。")
    if not classroom_cases().filter(pk=case.pk).exists():
        raise ValidationError("该案例尚未开放用于班级实训。")
    publication, created = Publication.objects.get_or_create(
        request_key=request_key, defaults={"classroom": classroom, "case": case}
    )
    if not created:
        if publication.classroom_id != classroom.pk or publication.case_id != case.pk:
            raise ValidationError("发布表单已失效，请刷新页面后重试。")
        return
    create_classroom_tasks(publication)


def create_classroom_tasks(publication, *, individual=False):
    classroom, case = publication.classroom, publication.case
    enrollments = list(classroom.enrollments.values_list("student_id", "team_id"))
    if not enrollments:
        raise ValidationError("请先添加学生。")
    if not individual and case.mode == Case.Mode.TEAM:
        team_sizes = dict.fromkeys(classroom.teams.values_list("id", flat=True), 0)
        for _, team_id in enrollments:
            if team_id not in team_sizes:
                raise ValidationError("请先为每位学生分配本班小组。")
            team_sizes[team_id] += 1
        if any(size != 3 for size in team_sizes.values()):
            raise ValidationError("分岗案例要求每个小组恰好有三名学生。")
        recipients = [{"team_id": team_id} for team_id in team_sizes]
    else:
        recipients = [{"student_id": student_id} for student_id, _ in enrollments]

    Task.objects.bulk_create(Task(publication=publication, **recipient) for recipient in recipients)


@transaction.atomic
def record_task_action(task_id, actor, action, body, revision):
    task = visible_tasks(actor).select_for_update(of=("self",)).get(
        pk=task_id, publication__dynamic_assignment__isnull=True,
    )
    next_status = validate_task_action(task, actor, action, body, revision)
    Task.objects.filter(pk=task.pk).update(status=next_status, revision=revision + 1)
    return TaskEvent.objects.create(task=task, actor=actor, status=next_status, body=body)


def validate_task_action(task, actor, action, body, revision):
    teacher = task.publication.classroom.teacher_id == actor.pk
    status = Task.Status
    if revision != task.revision:
        raise ValidationError("任务已更新，请查看最新记录后重新操作。")
    if not teacher and action == "submit" and task.status in (status.PENDING, status.RETURNED):
        if not body:
            raise ValidationError("请填写实训作答。")
        next_status = status.SUBMITTED
    elif teacher and task.status == status.SUBMITTED and action in ("return", "approve"):
        if action == "return" and not body:
            raise ValidationError("退回任务时须填写理由。")
        next_status = status.RETURNED if action == "return" else status.APPROVED
    else:
        raise ValidationError("当前角色或任务状态不支持这项操作。")

    return next_status
