from datetime import datetime, timezone as utc
from decimal import Decimal
from uuid import uuid4

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .admin_stats import distribution, summary, task_distribution, task_scores, trends
from .dynamic_training import submission_for_grade
from .grade_queries import effective_value, selected_submissions
from .models import Case, Classroom, DynamicAssignment, DynamicSubmission, Publication, Task, TaskEvent
from .test_dynamic_training import fixture
from .test_teaching_publish import settings


class StatisticsQueryTests(TestCase):
    def setUp(self):
        self.teacher, _, self.student, _, self.room = fixture()
        self.case = Case.objects.get(code="A01")

    def task(self, scores, mode="assessment", policy="latest", dynamic=True):
        pub = Publication.objects.create(case=self.case, classroom=self.room, request_key=uuid4())
        if dynamic:
            DynamicAssignment.objects.create(publication=pub, **{
                **settings(), "mode": mode, "score_policy": policy,
            })
        task = Task.objects.create(publication=pub, student=self.student)
        for index, score in enumerate(scores, 1):
            event = TaskEvent.objects.create(task=task, actor=self.student, status=Task.Status.SUBMITTED)
            DynamicSubmission.objects.create(task=task, event=event, case_version=self.case,
                                             request_key=uuid4(), attempt=index, snapshot={}, score=score)
        return task

    def test_policies_bands_and_tie_break(self):
        tasks = [self.task([93, None]), self.task([0, 0]), self.task([90, 90, None], "practice"),
                 self.task([89.99, 80], policy="highest"), self.task([79.99]),
                 self.task([60]), self.task([59.99]), self.task([]),
                 self.task([100], dynamic=False)]
        expected = {}
        for task in tasks:
            assignment = getattr(task.publication, "dynamic_assignment", None)
            chosen = submission_for_grade(list(task.dynamic_submissions.all()), assignment) if assignment else None
            expected[task.pk] = (chosen.pk, chosen.score) if chosen else (None, None)
        actual = {
            task.pk: (task.chosen, task.grade)
            for task in Task.objects.annotate(chosen=effective_value("pk"), grade=effective_value("score"))
        }
        self.assertEqual(actual, expected)
        records = Task.objects.all()
        self.assertEqual(task_distribution(records), [1, 1, 1, 1, 2])
        self.assertEqual(task_distribution(records), distribution(task_scores(records), "grade"))
        self.assertEqual(summary(None, False), summary(Classroom.objects.all(), False))

    def test_visible_grade_rows_are_bounded(self):
        first = self.task([Decimal("80.00")] * 40, "practice")
        for _ in range(20):
            self.task([None])
        self.client.force_login(self.teacher)
        url = reverse("classroom", args=[self.room.pk])
        with CaptureQueriesContext(connection) as captured:
            response = self.client.get(url, {"tab": "grades"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["rows"]), 20)
        self.assertContains(response, "data-record=", count=20)
        selects = [q["sql"] for q in captured.captured_queries
                   if "teaching_dynamicsubmission" in q["sql"].lower()]
        self.assertTrue(selects)
        self.assertTrue(all("snapshot" not in sql.lower() and "grading" not in sql.lower() for sql in selects))
        page = list(Task.objects.order_by("pk").annotate(selected_submission_id=effective_value("pk"))[:20])
        self.assertEqual(len(selected_submissions(page)), 20)
        self.assertEqual(selected_submissions(page)[page[0].selected_submission_id].attempt, 40)
        self.assertEqual(page[0].pk, first.pk)
        second = self.client.get(url, {"tab": "grades", "section": "detail", "page": 2})
        self.assertContains(second, "data-record=", count=1)
        self.assertNotContains(response, f'data-record="{second.context["rows"][0].pk}"')

    def test_admin_zero_score_and_missing_score(self):
        self.task([0])
        self.task([None])
        self.client.force_login(User.objects.create_superuser("stats_admin"))
        url = reverse("admin_class", args=[self.room.pk])
        with CaptureQueriesContext(connection) as captured:
            response = self.client.get(url, {"tab": "grades"})
        self.assertContains(response, ">0.00<")
        self.assertEqual({row.grade for row in response.context["page"]}, {Decimal("0"), None})
        selects = [q["sql"] for q in captured.captured_queries
                   if "teaching_dynamicsubmission" in q["sql"].lower()]
        self.assertEqual(len(selects), 1)
        self.assertNotIn("snapshot", selects[0].lower())

    def test_trend_scope_and_campus_calendar_boundary(self):
        task = self.task([90, 90])
        ids = list(task.events.values_list("pk", flat=True))
        TaskEvent.objects.filter(pk=ids[0]).update(created_at=datetime(2025, 12, 31, 15, 59, tzinfo=utc.utc))
        TaskEvent.objects.filter(pk=ids[1]).update(created_at=datetime(2025, 12, 31, 16, 0, tzinfo=utc.utc))
        for yearly in (False, True):
            unscoped = list(trends(None, yearly))
            self.assertEqual(unscoped, list(trends(Classroom.objects.all(), yearly)))
            self.assertEqual([row["period"].year for row in unscoped], [2026, 2025])
            self.assertEqual([row["submissions"] for row in unscoped], [1, 1])
            self.assertEqual(list(trends(Classroom.objects.none(), yearly)), [])
