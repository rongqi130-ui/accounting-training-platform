from django.db import transaction
from django.db.models import F
from django.utils import timezone

from basic_accounting.case_a01 import OPENING, SOURCES

from .grading import grade_a01
from .models import PracticeAttempt


class DraftConflict(Exception):
    pass


class CompletedAttempt(DraftConflict):
    pass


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
def save_attempt(attempt_id, student, vouchers, revision, *, submit, replay=False):
    owned = PracticeAttempt.objects.filter(pk=attempt_id, student=student)
    now = timezone.now()
    # Claim the current revision with one write. This also serializes writers on SQLite.
    updated = owned.filter(completed_at__isnull=True, revision=revision).update(
        vouchers=vouchers, revision=F("revision") + 1, updated_at=now,
    )
    attempt = owned.get()
    if not updated:
        if attempt.completed_at is not None:
            if submit:
                return attempt
            raise CompletedAttempt
        if replay and attempt.revision == revision + 1 and attempt.vouchers == vouchers:
            return attempt  # The client can confirm a save whose response was lost.
        raise DraftConflict

    if submit:
        attempt.grading = grade_a01(vouchers, attempt.opening_balances)
        attempt.score = attempt.grading["score"]
        attempt.completed_at = now
        attempt.save(update_fields=["grading", "score", "completed_at"])
    return attempt
