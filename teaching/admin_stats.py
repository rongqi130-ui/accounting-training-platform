from datetime import timedelta, timezone

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.db.models import Case, Count, F, OuterRef, Q, Subquery, When
from django.db.models.functions import TruncMonth, TruncYear
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from practice.models import PracticeAttempt

from .batches import batch
from .accounts import users
from .models import Classroom, DynamicAssignment, DynamicSubmission, Enrollment, Task, TaskEvent


BANDS = ("90 分及以上", "80 至不足 90 分", "70 至不足 80 分", "60 至不足 70 分", "不足 60 分")
TREND = ("时间", "提交次数", "提交任务数", "退回次数", "通过次数")
RULE = "完成率按已提交及已通过任务占比计算，小组任务按组计。成绩按任务取分，未评分不计入分布。"
NOTE = "趋势按操作时间统计，仅列有记录的时段。重复提交计多次，提交任务数在每个时段内去重。"


def distribution(rows, field):
    buckets = rows.exclude(**{field + "__isnull": True}).annotate(
        band=Case(*(When(**{field + "__gte": limit}, then=index)
                    for index, limit in enumerate((90, 80, 70, 60))), default=4)
    ).values("band").annotate(n=Count("pk")).order_by()
    counts = {row["band"]: row["n"] for row in buckets}
    return [counts.get(i, 0) for i in range(len(BANDS))]


TASK_BANDS_SQL = """
SELECT CASE WHEN eff IS NULL THEN NULL
            WHEN eff >= 90 THEN 0 WHEN eff >= 80 THEN 1
            WHEN eff >= 70 THEN 2 WHEN eff >= 60 THEN 3 ELSE 4 END AS band,
       COUNT(*) AS n
FROM (
    SELECT CASE WHEN a.mode = %s OR a.score_policy = %s THEN g.best ELSE s.score END AS eff
    FROM (SELECT task_id, MAX(score) AS best, MAX(attempt) AS last
          FROM {submission} GROUP BY task_id) g
    JOIN {task} t ON t.id = g.task_id
    JOIN {publication} p ON p.id = t.publication_id
    JOIN {assignment} a ON a.publication_id = p.id
    LEFT JOIN {submission} s ON s.task_id = g.task_id AND s.attempt = g.last
) scored
GROUP BY band
"""


def all_task_distribution():
    """Whole-school score bands in one pass.

    Grouping submissions per task before joining the policy tables avoids the
    per-task correlated subquery that made this page take seconds once the
    historical task table reached tens of thousands of rows.
    """
    sql = TASK_BANDS_SQL.format(
        submission=DynamicSubmission._meta.db_table,
        task=Task._meta.db_table,
        publication=Task._meta.get_field("publication").related_model._meta.db_table,
        assignment=DynamicAssignment._meta.db_table,
    )
    counts = [0] * len(BANDS)
    with connection.cursor() as cursor:
        cursor.execute(sql, [DynamicAssignment.Mode.PRACTICE,
                             DynamicAssignment.ScorePolicy.HIGHEST])
        for band, n in cursor.fetchall():
            if band is not None:
                counts[band] += n
    return counts


def task_scores(tasks):
    attempts = DynamicSubmission.objects.filter(task_id=OuterRef("pk"))
    highest = attempts.exclude(score=None).order_by("-score", "-attempt")
    latest = attempts.order_by("-attempt")
    # Match dynamic_training.submission_for_grade without loading submission snapshots.
    return tasks.filter(publication__dynamic_assignment__isnull=False).annotate(
        grade=Case(
            When(Q(publication__dynamic_assignment__mode=DynamicAssignment.Mode.PRACTICE)
                 | Q(publication__dynamic_assignment__score_policy=DynamicAssignment.ScorePolicy.HIGHEST),
                 then=Subquery(highest.values("score")[:1])),
            default=Subquery(latest.values("score")[:1]),
        )
    )


def task_distribution(tasks):
    """Score bands for an explicit task scope (ORM path, portable across backends)."""
    return distribution(task_scores(tasks), "grade")


def summary(rooms, scoped):
    all_rooms = rooms is None
    if all_rooms:
        rooms = Classroom.objects.all()
    teachers = users("teacher")
    students = users("student")
    if scoped:
        teachers = teachers.filter(pk__in=rooms.values("teacher_id"))
        students = students.filter(pk__in=Enrollment.objects.filter(classroom__in=rooms).values("student_id"))
    counts = rooms.aggregate(current=Count("pk", filter=Q(archived_at=None)),
                             history=Count("pk", filter=Q(archived_at__isnull=False)))
    tasks = Task.objects.all() if all_rooms else Task.objects.filter(publication__classroom__in=rooms)
    states = dict(tasks.values_list("status").annotate(n=Count("pk")).order_by())
    total = sum(states.values())
    done = states.get(Task.Status.SUBMITTED, 0) + states.get(Task.Status.APPROVED, 0)
    metrics = [("教师账号", teachers.count()), ("学生账号", students.count()),
               ("当前教学班", counts["current"]), ("历史教学班", counts["history"]),
               ("任务总数", total), ("已完成", done),
               ("完成率", f"{done / total:.1%}" if total else "—")]
    scores = all_task_distribution() if all_rooms else task_distribution(tasks)
    practice = [None] * len(BANDS)
    if not scoped:
        practice = distribution(PracticeAttempt.objects.filter(completed_at__isnull=False), "score")
    return metrics, list(zip(BANDS, scores, practice))


def trends(rooms, yearly):
    period = TruncYear if yearly else TruncMonth
    submitted = Q(status=Task.Status.SUBMITTED)
    # Windows MySQL installations often have no named time-zone tables.
    # Group UTC timestamps by campus calendar boundaries without CONVERT_TZ.
    bucket = period("created_at")
    if connection.vendor == "mysql":
        bucket = period(F("created_at") + timedelta(hours=8), tzinfo=timezone.utc)
    events = TaskEvent.objects.all() if rooms is None else TaskEvent.objects.filter(task__publication__classroom__in=rooms)
    return events.annotate(
        period=bucket
    ).values("period").annotate(
        submissions=Count("pk", filter=submitted),
        tasks=Count("task_id", distinct=True, filter=submitted),
        returned=Count("pk", filter=Q(status=Task.Status.RETURNED)),
        approved=Count("pk", filter=Q(status=Task.Status.APPROVED)),
    ).order_by("-period")


def excel(data, events):
    book = Workbook()
    book.remove(book.active)

    def sheet(title, headers, rows):
        ws = book.create_sheet(title)
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="22679E")
            ws.column_dimensions[get_column_letter(cell.column)].width = 22
        ws.freeze_panes = "A2"
        for row in rows:
            ws.append(row)
        return ws

    info = sheet("教学概览", ("指标", "数值"), data["metrics"])
    for key, value in (("教师账号筛选", data["teacher"]), ("教学班名称筛选", data["room"]),
                       ("任务口径", RULE), ("趋势口径", NOTE), ("自主实训", data["practice_note"])):
        info.append([key, value or "全部"])
        info.cell(info.max_row, 2).data_type = "s"
    info.column_dimensions["B"].width = 105
    sheet("成绩分布", ("分数段", "教学任务", "自主实训"), data["bands"])
    sheet("年度趋势" if data["yearly"] else "月度趋势", TREND, (
        [row["period"].strftime("%Y" if data["yearly"] else "%Y-%m"),
         row["submissions"], row["tasks"], row["returned"], row["approved"]]
        for row in events.iterator()
    ))
    response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = 'attachment; filename="teaching-statistics.xlsx"'
    book.save(response)
    return response


@login_required
@require_GET
def index(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    teacher = request.GET.get("teacher", "").strip()[:150]
    room = request.GET.get("room", "").strip()[:100]
    yearly = request.GET.get("period") == "year"
    rooms = Classroom.objects.all()
    if teacher:
        rooms = rooms.filter(teacher__username=teacher)
    if room:
        rooms = rooms.filter(name__icontains=room)
    scoped = bool(teacher or room)
    scope = rooms if scoped else None
    events = trends(scope, yearly)
    if request.GET.get("section") == "trend" and not request.GET.get("export"):
        return trend_page(request, events, {"yearly": yearly}, partial=True)
    metrics, bands = summary(scope, scoped)
    data = dict(admin_desk=True, teacher=teacher, room=room, yearly=yearly, scoped=scoped,
                metrics=metrics, bands=bands, rule=RULE, note=NOTE, headers=TREND,
                practice_note="自主实训无班级归属，仅在全校视图展示。" if scoped else "自主实训按已完成的练习次数统计。",
                peak=max(1, *(max(a, b or 0) for _, a, b in bands)))
    if request.GET.get("export") == "xlsx":
        return excel(data, events)
    return trend_page(request, events, data)


def trend_page(request, events, data, partial=False):
    data["page"] = batch(events, request.GET.get("page", 1), request=request, section="trend")
    return render(request, "teaching/stat_rows.html" if partial else "teaching/admin_stats.html", data)
