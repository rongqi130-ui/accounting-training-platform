from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from teaching.services import TEACHER_GROUP


def can_practice(user):
    return (
        user.is_authenticated and user.is_active and not user.is_staff and not user.is_superuser
        and not user.groups.filter(name=TEACHER_GROUP).exists()
        and not user.owned_classrooms.exists()
    )


def student_required(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not can_practice(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapped


def navigation(request):
    return {"can_self_practice": can_practice(request.user)}
