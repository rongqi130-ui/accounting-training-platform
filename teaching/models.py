from django.conf import settings
from django.db import models
from django.db.models import Q


class Classroom(models.Model):
    name = models.CharField("班级名称", max_length=100)
    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="owned_classrooms"
    )

    def __str__(self):
        return self.name


class Team(models.Model):
    classroom = models.ForeignKey(Classroom, on_delete=models.PROTECT, related_name="teams")
    name = models.CharField("小组名称", max_length=100)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["classroom", "name"], name="unique_team_name")
        ]

    def __str__(self):
        return self.name


class Enrollment(models.Model):
    classroom = models.ForeignKey(Classroom, on_delete=models.PROTECT, related_name="enrollments")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    team = models.ForeignKey(Team, on_delete=models.PROTECT, null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["classroom", "student"], name="one_enrollment_per_class")
        ]


class Case(models.Model):
    class Mode(models.TextChoices):
        INDIVIDUAL = "individual", "个人提交"
        TEAM = "team", "小组提交"

    code = models.CharField(max_length=20)
    version = models.PositiveIntegerField(default=1)
    title = models.CharField(max_length=120)
    instructions = models.TextField()
    mode = models.CharField(max_length=12, choices=Mode)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["code", "version"], name="unique_case_version")
        ]

    def __str__(self):
        return f"{self.code} v{self.version} {self.title}（{self.get_mode_display()}）"


class Publication(models.Model):
    classroom = models.ForeignKey(Classroom, on_delete=models.PROTECT, related_name="publications")
    case = models.ForeignKey(Case, on_delete=models.PROTECT)
    request_key = models.UUIDField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)


class Task(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "未提交"
        SUBMITTED = "submitted", "已提交"
        RETURNED = "returned", "已退回"
        APPROVED = "approved", "已通过"

    publication = models.ForeignKey(Publication, on_delete=models.PROTECT, related_name="tasks")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True)
    team = models.ForeignKey(Team, on_delete=models.PROTECT, null=True)
    status = models.CharField(max_length=12, choices=Status, default=Status.PENDING)
    revision = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(Q(student__isnull=False, team__isnull=True)
                           | Q(student__isnull=True, team__isnull=False)),
                name="task_has_one_recipient",
            ),
            models.UniqueConstraint(fields=["publication", "student"], name="one_task_per_student"),
            models.UniqueConstraint(fields=["publication", "team"], name="one_task_per_team"),
        ]

    @property
    def recipient(self):
        return self.team or self.student


class TaskEvent(models.Model):
    task = models.ForeignKey(Task, on_delete=models.PROTECT, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    status = models.CharField(max_length=12, choices=Task.Status)
    body = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
