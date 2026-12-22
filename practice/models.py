from django.conf import settings
from django.db import models
from django.db.models import Q


class PracticeAttempt(models.Model):
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="practice_attempts",
    )
    case = models.ForeignKey("teaching.Case", on_delete=models.PROTECT)
    opening_balances = models.JSONField()
    vouchers = models.JSONField(default=dict)
    revision = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    grading = models.JSONField(default=dict)

    class Meta:
        indexes = [
            models.Index(fields=["student", "-completed_at", "-id"], name="practice_history_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "case"], condition=Q(completed_at__isnull=True),
                name="one_open_practice_per_case",
            ),
            models.CheckConstraint(
                condition=(
                    Q(completed_at__isnull=True, score__isnull=True)
                    | Q(completed_at__isnull=False, score__isnull=False, score__lte=100)
                ),
                name="practice_score_matches_completion",
            ),
        ]
