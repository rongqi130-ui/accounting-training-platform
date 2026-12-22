from uuid import uuid4

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower


class Classroom(models.Model):
    archive_requested_at = models.DateTimeField(null=True, editable=False)
    archived_at = models.DateTimeField(null=True, editable=False, db_index=True)
    archived_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True,
        related_name="archived_classrooms", editable=False,
    )
    name = models.CharField("班级名称", max_length=100)
    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="owned_classrooms"
    )

    class Meta:
        indexes = [
            models.Index(fields=["teacher", "archived_at", "name", "id"], name="room_teacher_list_idx"),
        ]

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


class CaseCategory(models.Model):
    name = models.CharField("分类名称", max_length=60)
    creator = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, editable=False,
    )
    system_key = models.CharField(max_length=20, null=True, unique=True, editable=False)
    archived = models.BooleanField(default=False, editable=False)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(creator__isnull=True, system_key__isnull=False, archived=False)
                | Q(creator__isnull=False, system_key__isnull=True),
                name="case_category_has_one_origin",
            ),
            models.UniqueConstraint(
                Lower("name"), "creator", condition=Q(creator__isnull=False), name="unique_teacher_case_category",
            ),
        ]

    def __str__(self):
        return self.name


class Case(models.Model):
    class Mode(models.TextChoices):
        INDIVIDUAL = "individual", "个人提交"
        TEAM = "team", "小组提交"

    code = models.CharField(max_length=20)
    version = models.PositiveIntegerField(default=1)
    title = models.CharField(max_length=120)
    instructions = models.TextField()
    mode = models.CharField(max_length=12, choices=Mode)
    resource = models.ForeignKey(
        "CaseResource", on_delete=models.PROTECT, related_name="versions", null=True, blank=True, editable=False,
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["code", "version"], name="unique_case_version")
        ]

    def __str__(self):
        return f"{self.code} v{self.version} {self.title}（{self.get_mode_display()}）"


class CaseResource(models.Model):
    class Status(models.TextChoices):
        BUILTIN = "builtin", "内置可用"
        DRAFT = "draft", "草稿"
        ARCHIVED = "archived", "已归档"

    class Difficulty(models.TextChoices):
        INTRODUCTORY = "intro", "入门"
        INTERMEDIATE = "intermediate", "中级"
        ADVANCED = "advanced", "进阶"

    creator = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, editable=False, related_name="case_resources",
    )
    category = models.ForeignKey(CaseCategory, on_delete=models.PROTECT, null=True, blank=True, verbose_name="案例分类")
    code = models.CharField("案例编号", max_length=20)
    title = models.CharField("案例名称", max_length=120)
    description = models.TextField("案例简介", max_length=4000, blank=True)
    objectives = models.TextField("实训目标", max_length=4000, blank=True)
    difficulty = models.CharField("难度", max_length=12, choices=Difficulty, blank=True)
    course = models.CharField("适用课程", max_length=120, blank=True)
    mode = models.CharField("实训类型", max_length=12, choices=Case.Mode)
    status = models.CharField(max_length=8, choices=Status, default=Status.DRAFT, editable=False)
    revision = models.PositiveIntegerField(default=0, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(creator__isnull=True, status="builtin")
                | Q(creator__isnull=False, status__in=["draft", "archived"]),
                name="case_resource_status_matches_owner",
            ),
            models.UniqueConstraint(fields=["creator", "code"], name="unique_teacher_case_resource_code"),
            models.UniqueConstraint(
                fields=["code"], condition=Q(creator__isnull=True), name="unique_builtin_case_resource_code",
            ),
        ]


class AccountingBook(models.Model):
    class Status(models.TextChoices):
        READY = "ready", "已初始化"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    resource = models.ForeignKey(CaseResource, on_delete=models.PROTECT, related_name="accounting_books")
    source_version = models.ForeignKey(Case, on_delete=models.PROTECT, null=True, blank=True)
    source_revision = models.PositiveIntegerField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="accounting_books")
    request_key = models.UUIDField(editable=False)
    student_task = models.OneToOneField(
        "Task", on_delete=models.PROTECT, null=True, blank=True, related_name="student_book", editable=False,
    )
    status = models.CharField(max_length=12, choices=Status, default=Status.READY)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(source_version__isnull=False, source_revision__isnull=True)
                | Q(source_version__isnull=True, source_revision__isnull=False),
                name="accounting_book_has_one_source",
            ),
            models.UniqueConstraint(fields=["created_by", "request_key"], name="unique_accounting_book_request"),
            models.CheckConstraint(
                condition=Q(student_task__isnull=True) | Q(source_version__isnull=False),
                name="student_book_requires_case_version",
            ),
        ]


class CaseContent(models.Model):
    """Structured content for one draft, version, or initialized accounting book."""

    draft = models.OneToOneField(
        CaseResource, on_delete=models.PROTECT, null=True, blank=True, related_name="draft_content",
    )
    version = models.OneToOneField(
        Case, on_delete=models.PROTECT, null=True, blank=True, related_name="content_snapshot",
    )
    book = models.OneToOneField(
        AccountingBook, on_delete=models.PROTECT, null=True, blank=True, related_name="content_snapshot", editable=False,
    )
    company = models.JSONField(default=dict, blank=True)
    accounts = models.JSONField(default=list, blank=True)
    opening_balances = models.JSONField(default=list, blank=True)
    transactions = models.JSONField(default=list, blank=True)
    source_documents = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(draft__isnull=False, version__isnull=True, book__isnull=True)
                | Q(draft__isnull=True, version__isnull=False, book__isnull=True)
                | Q(draft__isnull=True, version__isnull=True, book__isnull=False),
                name="case_content_has_one_parent",
            ),
        ]


class CaseAssessment(models.Model):
    content = models.OneToOneField(CaseContent, on_delete=models.PROTECT, related_name="assessment")
    reference_answers = models.JSONField(default=dict, blank=True)
    scoring_rules = models.JSONField(default=dict, blank=True)


class CaseDocumentAttachment(models.Model):
    content = models.ForeignKey(CaseContent, on_delete=models.PROTECT, related_name="document_attachments")
    document_id = models.UUIDField()
    name = models.CharField(max_length=180)
    content_type = models.CharField(max_length=24)
    data = models.BinaryField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["content", "document_id"], name="one_attachment_per_case_document"),
        ]


class DynamicVoucher(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "未完成"
        READY = "ready", "校验通过"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    book = models.ForeignKey(AccountingBook, on_delete=models.PROTECT, related_name="vouchers")
    number = models.CharField(max_length=30, blank=True, default="")
    date = models.DateField(null=True, blank=True)
    business_id = models.UUIDField(null=True, blank=True)
    memo = models.CharField(max_length=120, blank=True, default="")
    document_ids = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=5, choices=Status, default=Status.DRAFT)
    revision = models.PositiveIntegerField(default=0)
    # 最近一次写入该凭证的编辑会话。只用于冲突归因与草稿归属，不参与授权判断。
    session_id = models.UUIDField(null=True, blank=True, editable=False)
    request_key = models.UUIDField(editable=False)
    creation_fingerprint = models.CharField(max_length=64, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["book", "request_key"], name="unique_dynamic_voucher_request"),
            models.UniqueConstraint(fields=["book", "number"], condition=~Q(number=""),
                                    name="unique_numbered_dynamic_voucher"),
            models.CheckConstraint(
                condition=Q(status="draft") | (Q(status="ready", date__isnull=False, business_id__isnull=False)
                                                & ~Q(number="") & ~Q(memo="")),
                name="dynamic_voucher_status_matches_header",
            ),
        ]


class DiscardedVoucherRequest(models.Model):
    """已成功放弃的创建请求标识。

    放弃草稿会删除凭证行，请求键随之消失；携带同一请求键的旧创建请求再次到达时
    会重建一份等价草稿。这张表只保留请求键、内容指纹与放弃时间，用于拒绝复活并
    区分「同键同内容」与「同键不同内容」，不保存被放弃草稿的任何会计数据。
    作用域与 `unique_dynamic_voucher_request` 一致，按账套隔离。
    """

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    book = models.ForeignKey(AccountingBook, on_delete=models.CASCADE,
                             related_name="discarded_voucher_requests")
    request_key = models.UUIDField(editable=False)
    creation_fingerprint = models.CharField(max_length=64, editable=False)
    discarded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["book", "request_key"],
                                    name="unique_discarded_voucher_request"),
        ]


class DynamicVoucherLine(models.Model):
    voucher = models.ForeignKey(DynamicVoucher, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    account_code = models.CharField(max_length=20, blank=True, default="")
    debit = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    credit = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["voucher", "position"], name="unique_dynamic_voucher_line_position"),
            models.CheckConstraint(
                condition=(Q(debit__isnull=True) | Q(credit__isnull=True))
                & (Q(debit__isnull=True) | Q(debit__gt=0)) & (Q(credit__isnull=True) | Q(credit__gt=0)),
                name="dynamic_voucher_line_has_at_most_one_positive_side",
            ),
        ]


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
        indexes = [models.Index(fields=["publication", "status"], name="task_pub_status_idx")]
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
        indexes = [
            models.Index(fields=["task", "status", "-id"], name="task_status_event_idx"),
            models.Index(fields=["task", "created_at", "status"], name="task_event_trend_idx"),
        ]


class PublishedCase(models.Model):
    version = models.OneToOneField(Case, on_delete=models.PROTECT, related_name="teaching_release")
    resource = models.ForeignKey(CaseResource, on_delete=models.PROTECT, related_name="teaching_releases")
    draft_revision = models.PositiveIntegerField()
    metadata = models.JSONField()
    standard_reports = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["resource", "draft_revision"], name="one_release_per_draft_revision"),
        ]


def report_scoring_weights():
    return {"structure": 15, "accuracy": 45, "reconciliation": 20, "sign": 10, "netting": 10}


class DynamicAssignment(models.Model):
    class Mode(models.TextChoices):
        PRACTICE = "practice", "练习"
        ASSESSMENT = "assessment", "考核"

    class ReportMode(models.TextChoices):
        AUTOMATIC = "automatic", "系统生成报表，仅凭证计分"
        INDEPENDENT = "independent", "学生独立编表"

    class ScoringScheme(models.TextChoices):
        CASE = "case", "所选案例版本的评分方案"

    class ScorePolicy(models.TextChoices):
        LATEST = "latest", "最后一次提交"
        HIGHEST = "highest", "最高有效成绩"

    publication = models.OneToOneField(Publication, on_delete=models.PROTECT, related_name="dynamic_assignment")
    title = models.CharField(max_length=120)
    instructions = models.TextField(max_length=4000, blank=True)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    mode = models.CharField(max_length=12, choices=Mode)
    report_mode = models.CharField(max_length=12, choices=ReportMode)
    scoring_scheme = models.CharField(max_length=12, choices=ScoringScheme)
    voucher_weight = models.PositiveSmallIntegerField()
    report_weight = models.PositiveSmallIntegerField()
    attempt_limit = models.PositiveSmallIntegerField(default=1)
    score_policy = models.CharField(max_length=7, choices=ScorePolicy, default=ScorePolicy.LATEST)
    report_scoring = models.JSONField(default=report_scoring_weights, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(ends_at__gt=models.F("starts_at")), name="dynamic_assignment_period"),
            models.CheckConstraint(
                condition=Q(report_mode="automatic", voucher_weight=100, report_weight=0)
                | Q(report_mode="independent", voucher_weight__gt=0, report_weight__gt=0,
                    voucher_weight=100 - models.F("report_weight")),
                name="dynamic_assignment_weights",
            ),
        ]


class DynamicReportDraft(models.Model):
    task = models.OneToOneField(Task, on_delete=models.PROTECT, related_name="report_draft")
    amounts = models.JSONField(default=dict)


class DynamicSubmission(models.Model):
    task = models.ForeignKey(Task, on_delete=models.PROTECT, related_name="dynamic_submissions")
    event = models.OneToOneField(TaskEvent, on_delete=models.PROTECT, related_name="dynamic_submission")
    case_version = models.ForeignKey(Case, on_delete=models.PROTECT)
    request_key = models.UUIDField()
    attempt = models.PositiveIntegerField()
    snapshot = models.JSONField()
    grading = models.JSONField(default=dict)
    voucher_score = models.DecimalField(max_digits=5, decimal_places=2, null=True)
    report_score = models.DecimalField(max_digits=5, decimal_places=2, null=True)
    score = models.DecimalField(max_digits=5, decimal_places=2, null=True)

    class Meta:
        ordering = ["-attempt"]
        indexes = [
            models.Index(fields=["task", "-score", "-attempt"], name="sub_task_score_idx"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["task", "request_key"], name="one_dynamic_submission_per_request"),
            models.UniqueConstraint(fields=["task", "attempt"], name="unique_dynamic_submission_attempt"),
        ]


class CommandReceipt(models.Model):
    command_id = models.UUIDField(primary_key=True)
    actor_id = models.PositiveBigIntegerField()
    payload_fingerprint = models.CharField(max_length=64, blank=True, default="")
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


class RejectedMessage(models.Model):
    source = models.CharField(max_length=320, unique=True)
    message_key = models.BinaryField(null=True)
    payload = models.BinaryField(null=True)
    reason = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)
