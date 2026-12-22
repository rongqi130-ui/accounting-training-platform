from uuid import uuid4

from django.test import TestCase
from django.urls import reverse

from .teaching_publish import assign_case, initialize_student_book, publish_case
from .test_accounting_books import source_case
from .test_dynamic_training import fixture
from .test_teaching_publish import settings


class TrainingWorkspaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        owner, _, cls.student, cls.other, room = fixture()
        cls.owner = owner
        draft, _ = source_case(owner)
        case = publish_case(owner, draft.pk, draft.revision)
        options = dict(settings(), report_mode="automatic", voucher_weight=100, report_weight=0)
        assignment = assign_case(owner, room, case, uuid4(), **options)
        cls.task = assignment.publication.tasks.get(student=cls.student)
        cls.book, _ = initialize_student_book(cls.student, cls.task.pk)

    def test_teacher_forms_share_workspace(self):
        self.client.force_login(self.owner)
        for name, anchor in (("create_classroom", "classroom-form"), ("assign_dynamic", "assign-form")):
            with self.subTest(page=name):
                page = self.client.get(reverse(name))
                self.assertContains(page, 'class="training-banner"', count=1)
                self.assertContains(page, f'id="{anchor}"', count=1)
                self.assertContains(page, 'aria-controls="training-menu"', count=1)

    def test_workspace_pages(self):
        self.client.force_login(self.student)
        for name in ("overview", "voucher-list", "voucher-new", "account-ledger",
                     "general-ledger", "trial-balance", "report-balance-sheet", "report-income-statement"):
            with self.subTest(page=name):
                page = self.client.get(reverse("student_ui:" + name, args=[self.book.pk]))
                self.assertContains(page, 'class="training-banner"', count=1)
                self.assertContains(page, reverse("task", args=[self.task.pk]))
                self.assertNotContains(page, 'href="' + reverse("resources:index"))
                if name == "voucher-new":
                    for control in ("au-source-panel", "au-balance", "au-save", "au-submit-ready"):
                        self.assertContains(page, f'id="{control}"')

    def test_other_student_does_not_get_the_book(self):
        self.client.force_login(self.other)
        response = self.client.get(reverse("student_ui:voucher-new", args=[self.book.pk]))
        self.assertIn(response.status_code, (403, 404))

    def test_submission_batches_keep_full_grading_and_visibility(self):
        assignment = self.task.publication.dynamic_assignment
        assignment.attempt_limit = 21
        assignment.score_policy = "highest"
        assignment.save()
        url = reverse("task", args=[self.task.pk])
        for number in range(1, 22):
            event = self.task.events.create(actor=self.student, status="submitted")
            self.task.dynamic_submissions.create(
                event=event, case_version=self.task.publication.case, request_key=uuid4(),
                attempt=number, score=98 if number == 1 else 60, snapshot={},
            )
            self.task.events.create(actor=self.owner, status="returned", body=f"feedback-{number:02}")
        self.client.force_login(self.owner)
        first = self.client.get(url)
        self.assertEqual(len(first.context["submissions"]), 20)
        self.assertEqual(first.context["effective"].attempt, 1)
        self.assertNotContains(first, "feedback-01")
        for section in ("submissions", "return_events"):
            second = self.client.get(url, {"section": section, "page": 2})
            self.assertContains(second, "data-record=", count=1)
            self.assertNotContains(second, "<html")
        self.assertContains(second, "feedback-01")
        self.client.force_login(self.student)
        self.assertFalse(self.client.get(url).context["can_submit"])
        query = {"section": "submissions", "page": 2}
        self.assertNotContains(self.client.get(url, query), "98.00")
        self.client.force_login(self.other)
        self.assertIn(self.client.get(url, query).status_code, (403, 404))

    def test_task_history_batches(self):
        from .models import Case, Publication, Task

        pub = Publication.objects.create(case=Case.objects.get(code="A01"),
                                         classroom=self.task.publication.classroom, request_key=uuid4())
        task = Task.objects.create(publication=pub, student=self.student)
        for i in range(21):
            task.events.create(actor=self.owner, status="returned", body=f"note-{i:02}")
        self.client.force_login(self.student)
        url = reverse("task", args=[task.pk])
        first = self.client.get(url)
        self.assertContains(first, "data-record=", count=20)
        self.assertNotContains(first, "note-00")
        second = self.client.get(url, {"section": "events", "page": 2})
        self.assertContains(second, "note-00")
        self.assertContains(second, "data-record=", count=1)
        self.assertEqual(self.client.get(url, {"section": "events", "page": 3}).status_code, 404)
