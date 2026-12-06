from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from basic_accounting.case_a01 import OPENING, SOURCES
from teaching.models import Case

from .grading import grade_a01
from .models import PracticeAttempt


def available_cases():
    return Case.objects.filter(code="A01", version=1, mode=Case.Mode.INDIVIDUAL)


def owned_attempts(student):
    return PracticeAttempt.objects.filter(student=student).select_related("case")


def start_attempt(student, case):
    attempt, _ = PracticeAttempt.objects.get_or_create(
        student=student, case=case, completed_at__isnull=True,
        defaults={
            "opening_balances": {code: format(amount, ".2f") for code, amount in OPENING.items()},
            "vouchers": {source.code: {} for source in SOURCES},
        },
    )
    return attempt


@transaction.atomic
def save_attempt(attempt_id, student, vouchers, revision, *, submit):
    attempt = owned_attempts(student).select_for_update(of=("self",)).get(pk=attempt_id)
    if attempt.completed_at is not None or attempt.revision != revision:
        raise ValidationError("练习内容已更新，请刷新后再操作。")

    attempt.vouchers = vouchers
    attempt.revision += 1
    fields = ["vouchers", "revision", "updated_at"]
    if submit:
        attempt.grading = grade_a01(vouchers, attempt.opening_balances)
        attempt.score = attempt.grading["score"]
        attempt.completed_at = timezone.now()
        fields.extend(["grading", "score", "completed_at"])
    attempt.save(update_fields=fields)
