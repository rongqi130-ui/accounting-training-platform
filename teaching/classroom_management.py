from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .batches import batch
from .models import Classroom, Task
from .services import is_teacher


def accessible(user):
    if user.is_superuser:
        return Classroom.objects.all()
    if not is_teacher(user):
        raise PermissionDenied
    return user.owned_classrooms.all()


@login_required
@require_GET
def index(request):
    return room_list(request)


@login_required
@require_GET
def admin_home(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    return room_list(request, overview=True)


@login_required
@require_http_methods(["GET", "POST"])
def admin_password(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    form = PasswordChangeForm(request.user, request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        update_session_auth_hash(request, form.save())
        messages.success(request, "密码已修改。")
        return redirect("admin_home")
    return render(request, "teaching/admin_password.html", {"form": form, "admin_desk": True})


def populate_counts(page):
    # Count related records only for the visible batch.
    ids = [room.pk for room in page]
    if not ids:
        return
    for relation, field in (("enrollments", "students"), ("teams", "groups_count"), ("publications", "published")):
        counts = dict(Classroom.objects.filter(pk__in=ids).values("pk").annotate(n=Count(relation)).values_list("pk", "n"))
        for room in page:
            setattr(room, field, counts[room.pk])


def room_list(request, *, overview=False):
    rooms = accessible(request.user)
    admin_desk = request.user.is_superuser and (
        overview or not is_teacher(request.user) or request.session.get("platform_role") != "teacher"
    )
    partial = request.GET.get("section") == "rooms"
    totals = {}
    if overview:
        if not partial:
            totals = rooms.aggregate(
                current=Count("pk", filter=Q(archived_at__isnull=True)),
                archived=Count("pk", filter=Q(archived_at__isnull=False)),
            )
        rooms = rooms.filter(archive_requested_at__isnull=False)
    history = not overview and request.GET.get("tab") == "history"
    query = request.GET.get("q", "").strip()[:100]
    if query:
        rooms = rooms.filter(Q(name__icontains=query) | Q(teacher__username__icontains=query))
    rooms = rooms.filter(archived_at__isnull=not history).select_related("teacher", "archived_by")
    ordering = ("-archived_at", "-pk") if history else ("-archive_requested_at", "name", "pk")
    page = batch(rooms.order_by(*ordering), request.GET.get("page", 1), request=request, section="rooms")
    populate_counts(page)
    return render(request, "teaching/class_rows.html" if partial else "teaching/dashboard.html", {
        "managing": True, "can_create": not admin_desk and is_teacher(request.user),
        "admin_desk": admin_desk, "overview": overview, "totals": totals,
        "rooms": page, "history": history, "query": query,
    })


@login_required
@require_POST
@transaction.atomic
def transition(request, pk):
    room = get_object_or_404(accessible(request.user).select_for_update(), pk=pk)
    action = request.POST.get("action")
    admin = request.user.is_superuser
    if action in ("archive", "restore") and not admin:
        raise PermissionDenied
    if action == "request" and admin:
        raise PermissionDenied
    if action == "restore" and room.archived_at:
        room.archived_by = room.archived_at = None
        result = "已恢复至当前教学班"
    elif action == "cancel" and room.archive_requested_at:
        room.archive_requested_at = None
        result = "已撤销归档申请"
    elif action in ("request", "archive") and not room.archived_at:
        pending = Task.objects.filter(publication__classroom=room).exclude(status=Task.Status.APPROVED)
        if pending.exists():
            messages.error(request, f"{room.name} 仍有未完成或待批阅任务，暂不能归档。")
            return redirect("manage_classes")
        if action == "request" and not room.archive_requested_at:
            room.archive_requested_at = timezone.now()
            result = "已提交归档申请"
        elif action == "archive" and room.archive_requested_at:
            room.archived_at = timezone.now()
            room.archived_by = request.user
            room.archive_requested_at = None
            result = "已归档"
        else:
            raise Http404
    else:
        raise Http404
    room.save(update_fields=["archived_at", "archived_by", "archive_requested_at"])
    messages.success(request, f"{room.name} {result}。")
    if admin and request.POST.get("origin") == "overview":
        return redirect(reverse("admin_home") + "?" + urlencode({"q": request.POST.get("q", "")[:100]}))
    return redirect(reverse("manage_classes") + "?" + urlencode({
        "tab": "history" if room.archived_at else "current", "q": request.POST.get("q", "")[:100],
    }))
