"""Authorization shared by student-only dynamic accounting endpoints."""
from dataclasses import dataclass

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import F
from django.utils.timezone import now

from .models import AccountingBook, Task
from .services import is_teacher


def require_student(user):
    if not user.is_authenticated or not user.is_active or user.is_staff or is_teacher(user):
        raise PermissionDenied


@dataclass(frozen=True)
class StudentBookAccess:
    user: object

    @property
    def pk(self):
        return self.user.pk

    def books(self):
        require_student(self.user)
        return AccountingBook.objects.filter(
            created_by_id=self.pk, student_task__student_id=self.pk,
            student_task__publication__dynamic_assignment__isnull=False,
            source_version__teaching_release__isnull=False,
            source_version_id=F("student_task__publication__case_id"),
            resource_id=F("source_version__resource_id"),
            status=AccountingBook.Status.READY,
        )


def task_is_open(task):
    assignment = task.publication.dynamic_assignment
    return (task.status in (Task.Status.PENDING, Task.Status.RETURNED)
            and assignment.starts_at <= now() < assignment.ends_at)


def require_open(task):
    if not task_is_open(task):
        raise ValidationError({"status": ValidationError("任务已锁定或不在开放期间。", code="task_locked")})
