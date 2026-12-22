from io import BytesIO
from uuid import uuid4

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from practice.models import PracticeAttempt

from .models import Case, Classroom, DynamicAssignment, DynamicSubmission, Publication, Task, TaskEvent
from .test_dynamic_training import fixture
from .test_teaching_publish import settings


class StatsTests(TestCase):
    def setUp(self):
        self.owner, self.other, self.student, second, self.room = fixture()
        self.client.force_login(User.objects.create_superuser("admin"))
        self.url = reverse("admin_stats")
        self.case = Case.objects.get(code="A01")
        pub = Publication.objects.create(case=self.case, classroom=self.room, request_key=uuid4())
        self.assignment = DynamicAssignment.objects.create(publication=pub, **settings())
        self.task = Task.objects.create(publication=pub, student=self.student, status="submitted")
        Task.objects.create(publication=pub, student=second, status="returned")
        for attempt, score in enumerate([93, 0], 1):
            event = self.task.events.create(actor=self.student, status="submitted")
            DynamicSubmission.objects.create(task=self.task, event=event, case_version=self.case,
                request_key=uuid4(), attempt=attempt, snapshot={}, score=score)

    def test_policies(self):
        for score in (60, 70, 80, 90, 100, 0):
            PracticeAttempt.objects.create(student=self.student, case=self.case, opening_balances={},
                                           completed_at=timezone.now(), score=score)
        page = self.client.get(self.url)
        self.assertContains(page, "50.0%")
        self.assertEqual([x[1] for x in page.context["bands"]], [0, 0, 0, 0, 1])
        self.assertEqual([x[2] for x in page.context["bands"]], [2, 1, 1, 1, 1])
        self.assignment.mode = "practice"
        self.assignment.save()
        self.assertEqual(self.client.get(self.url).context["bands"][0][1], 1)

    def test_scope_and_excel(self):
        Classroom.objects.create(teacher=self.other, name="其他班", archived_at=timezone.now())
        self.assertEqual(dict(self.client.get(self.url).context["metrics"])["历史教学班"], 1)
        query = {"teacher": self.owner.username, "room": self.room.name, "period": "year"}
        page = self.client.get(self.url, query)
        self.assertContains(page, "export=xlsx")
        metrics = dict(page.context["metrics"])
        self.assertEqual(metrics["历史教学班"], 0)
        self.assertEqual(metrics["学生账号"], 2)
        self.assertIsNone(page.context["bands"][0][2])
        book = load_workbook(BytesIO(self.client.get(self.url, dict(query, export="xlsx")).content))
        self.assertEqual(book["教学概览"]["B8"].value, metrics["完成率"])
        self.assertEqual(book["成绩分布"]["B6"].value, 1)
        self.assertEqual(list(book["年度趋势"].values)[1][1:], (2, 1, 0, 0))
        self.assertContains(self.client.get(self.url, {"teacher": "missing"}), "暂无教学班")

    def test_paging(self):
        for i in range(21):
            event = self.task.events.create(actor=self.owner, status="returned")
            TaskEvent.objects.filter(pk=event.pk).update(created_at=timezone.now().replace(
                year=2019+i//12, month=1+i%12, day=10))
        first = self.client.get(self.url)
        self.assertContains(first, "data-record=", count=20)
        second = self.client.get(self.url, {"section": "trend", "page": 2})
        guarded = self.client.get(self.url, {"section": "trend", "page": 2,
                                             "after": first.context["page"].continuation})
        self.assertEqual(guarded.status_code, 200)
        self.assertEqual(list(guarded.context["page"]), list(second.context["page"]))
        self.assertContains(second, "2019年01月")
        self.assertNotContains(second, "<html")
        book = load_workbook(BytesIO(self.client.get(self.url, {"export": "xlsx"}).content))
        self.assertEqual(book["月度趋势"].max_row, first.context["page"].paginator.count + 1)

    def test_access(self):
        for actor in (self.owner, self.student):
            self.client.force_login(actor)
            for args in ({}, {"export": "xlsx"}, {"section": "trend"}):
                self.assertEqual(self.client.get(self.url, args).status_code, 403)
