"""Database selection of the same effective submission used by scoring."""
from django.db.models import Case, OuterRef, Q, Subquery, When

from .models import DynamicAssignment, DynamicSubmission


def effective_value(field):
    attempts = DynamicSubmission.objects.filter(task_id=OuterRef("pk"))
    highest = attempts.exclude(score=None).order_by("-score", "-attempt")
    latest = attempts.order_by("-attempt")
    return Case(
        When(
            Q(publication__dynamic_assignment__mode=DynamicAssignment.Mode.PRACTICE)
            | Q(publication__dynamic_assignment__score_policy=DynamicAssignment.ScorePolicy.HIGHEST),
            then=Subquery(highest.values(field)[:1]),
        ),
        When(publication__dynamic_assignment__isnull=False,
             then=Subquery(latest.values(field)[:1])),
        default=None,
    )


def selected_submissions(page):
    """Fetch at most one lightweight submission per visible task."""
    ids = {task.selected_submission_id for task in page if task.selected_submission_id is not None}
    if not ids:
        return {}
    return DynamicSubmission.objects.only("id", "task_id", "attempt", "score").in_bulk(ids)
