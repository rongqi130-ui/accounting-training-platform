import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from .batches import batch
from .accounts import users
from .grade_queries import effective_value
from .models import Classroom, Enrollment, Task


@transaction.atomic
def update(pk, data):
    room = get_object_or_404(Classroom.objects.select_for_update(), pk=pk)
    if room.archived_at:
        raise PermissionDenied
    if data.get("action") == "teacher":
        if str(room.teacher_id) != data.get("previous"):
            raise ValidationError("任课教师已变更，请刷新后核对。")
        teacher = users("teacher").filter(is_active=True, username=data.get("teacher", "").strip()).first()
        if not teacher:
            raise ValidationError("请填写已启用的教师账号。")
        room.teacher = teacher
        room.save(update_fields=["teacher"])
        return f"任课教师已设为 {teacher.username}。"
    if data.get("action") != "enroll":
        raise Http404
    names = list(dict.fromkeys(re.findall(r"[^\s,，;；]+", data.get("students", ""))))
    if not 1 <= len(names) <= 200:
        raise ValidationError("请填写 1 至 200 个学生账号。")
    students = users("student").filter(is_active=True, username__in=names).in_bulk(field_name="username")
    missing = [name for name in names if name not in students]
    if missing:
        raise ValidationError("整批未添加。请核对以下账号及启用状态：" + "、".join(missing))
    existing = set(room.enrollments.filter(student__username__in=names).values_list("student_id", flat=True))
    additions = [Enrollment(classroom=room, student=student) for student in students.values()
                 if student.pk not in existing]
    Enrollment.objects.bulk_create(additions)
    return f"已添加 {len(additions)} 人，跳过本班已有学生 {len(existing)} 人。"


@login_required
@require_http_methods(["GET", "POST"])
def detail(request, pk):
    if not request.user.is_superuser:
        raise PermissionDenied
    if request.method == "POST":
        try:
            result = update(pk, request.POST)
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
        else:
            messages.success(request, result)
            return redirect("admin_class", pk=pk)
    room = get_object_or_404(Classroom.objects.select_related("teacher", "archived_by"), pk=pk)
    grades = request.GET.get("tab") == "grades"
    q = request.GET.get("q", "").strip()[:150]
    if grades:
        rows = Task.objects.filter(publication__classroom=room).select_related(
            "publication__case", "publication__dynamic_assignment", "student", "team",
        ).annotate(grade=effective_value("score")).order_by("-publication_id", "pk")
    else:
        rows = room.enrollments.select_related("student", "team").order_by("student__username", "pk")
    if q:
        match = (Q(student__username__icontains=q) | Q(student__first_name__icontains=q)
                 | Q(student__last_name__icontains=q) | Q(team__name__icontains=q))
        if grades:
            members = room.enrollments.filter(
                Q(student__username__icontains=q) | Q(student__first_name__icontains=q)
                | Q(student__last_name__icontains=q)
            ).exclude(team=None)
            match |= (Q(publication__case__title__icontains=q) | Q(publication__case__code__icontains=q)
                      | Q(publication__dynamic_assignment__title__icontains=q)
                      | Q(team_id__in=members.values("team_id")))
        rows = rows.filter(match)
    page = batch(rows, request.GET.get("page", 1), request=request, section="records")
    partial = request.method == "GET" and request.GET.get("section") == "records"
    return render(request, "teaching/admin_class_rows.html" if partial else "teaching/admin_class.html", {
        "admin_desk": True, "room": room, "grades": grades, "page": page, "q": q,
    })
