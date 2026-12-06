from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import Client, TestCase
from django.urls import reverse

from basic_accounting.models import VoucherDraft, VoucherSubmission
from teaching.models import Case, Classroom, Enrollment, Publication, Task, TaskEvent
from teaching.services import TEACHER_GROUP

from .models import PracticeAttempt


class SelfPracticeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.student = users.create_user("self-study-student")
        cls.other_student = users.create_user("another-student")
        cls.teacher = users.create_user("class-teacher")
        cls.teacher.groups.add(Group.objects.create(name=TEACHER_GROUP))
        cls.a01 = Case.objects.get(code="A01", version=1)
        cls.b01 = Case.objects.get(code="B01", version=1)

    def setUp(self):
        self.client.force_login(self.student)

    def start(self, case=None):
        return self.client.post(reverse("practice:start", args=[(case or self.a01).pk]))

    def route(self, name, attempt):
        return reverse(f"practice:{name}", args=[attempt.pk])

    def complete_payload(self, revision=0, first_amount="600.00"):
        data = {"action": "submit", "revision": revision}
        values = [
            ("A01-01", "购办公用品", "6602", "1002", first_amount),
            ("A01-02", "收到服务款", "1002", "6001", "2000.00"),
            ("A01-03", "提取备用金", "1001", "1002", "500.00"),
        ]
        for code, memo, debit, credit, amount in values:
            for field, value in (
                ("memo", memo), ("debit_account", debit), ("credit_account", credit),
                ("debit_amount", amount), ("credit_amount", amount),
            ):
                data[f"{code}-{field}"] = value
        return data

    def test_student_without_a_class_can_start_a_single_open_personal_book(self):
        self.assertFalse(Enrollment.objects.exists())
        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, reverse("practice:home"))
        self.assertContains(self.client.get(reverse("practice:home")), "暂无进行中的练习")
        self.assertContains(self.client.get(reverse("practice:catalog")), "B01 财务分岗需要")
        response = self.start()
        attempt = PracticeAttempt.objects.get()
        self.assertRedirects(response, self.route("edit", attempt))
        self.assertRedirects(self.start(), self.route("edit", attempt))
        self.assertEqual(attempt.opening_balances, {"1002": "10000.00", "4001": "-10000.00"})
        self.assertEqual(attempt.vouchers, {"A01-01": {}, "A01-02": {}, "A01-03": {}})
        self.assertEqual(PracticeAttempt.objects.count(), 1)
        self.assertFalse(Task.objects.exists())
        self.assertContains(self.client.get(self.route("edit", attempt)), "10000.00")
        self.assertContains(self.client.get(reverse("practice:home")), "继续练习")

    def test_saving_partial_progress_survives_logout_and_rejects_stale_drafts(self):
        self.start()
        attempt = PracticeAttempt.objects.get()
        edit = self.route("edit", attempt)
        response = self.client.post(edit, {
            "action": "save", "revision": 0, "A01-01-memo": "保存的凭证摘要", "A01-01-debit_amount": "600",
        })
        self.assertRedirects(response, reverse("practice:home"))
        self.client.post(reverse("logout"))
        self.client.force_login(self.student)
        response = self.client.get(edit)
        self.assertContains(response, "保存的凭证摘要")
        self.assertEqual(response.context["rows"][0][1].initial["debit_amount"], "600.00")
        self.assertEqual(response.context["revision"].initial["revision"], 1)
        response = self.client.post(edit, {"action": "save", "revision": 0, "A01-01-memo": "旧版"})
        self.assertContains(response, "练习内容已更新")
        attempt.refresh_from_db()
        self.assertEqual(attempt.vouchers["A01-01"]["memo"], "保存的凭证摘要")
        self.assertEqual(self.client.get(self.route("result", attempt)).status_code, 404)

    def test_submission_grades_results_and_allows_a_fresh_attempt(self):
        self.start()
        attempt = PracticeAttempt.objects.get()
        edit, result = self.route("edit", attempt), self.route("result", attempt)
        response = self.client.post(edit, self.complete_payload(), follow=True)
        self.assertContains(response, "100 / 100 分")
        self.assertContains(response, "参考分录与得分")
        self.assertContains(response, "12000.00")
        self.assertContains(response, "1400.00")
        attempt.refresh_from_db()
        self.assertIsNotNone(attempt.completed_at)
        self.assertEqual(attempt.score, 100)
        self.assertEqual([item["score"] for item in attempt.grading["items"]], [15, 45, 30, 10])
        self.assertRedirects(self.client.post(edit, self.complete_payload(first_amount="100")), result)
        self.assertContains(self.client.get(reverse("practice:history")), result)
        self.start()
        retry = PracticeAttempt.objects.get(completed_at__isnull=True)
        self.assertNotEqual(retry.pk, attempt.pk)
        self.assertFalse(retry.vouchers["A01-01"])
        self.assertEqual(retry.opening_balances, attempt.opening_balances)
        attempt.refresh_from_db()
        self.assertEqual(attempt.score, 100)

    def test_unbalanced_post_keeps_attempt_open_and_wrong_balanced_entry_is_graded(self):
        self.start()
        attempt = PracticeAttempt.objects.get()
        edit = self.route("edit", attempt)
        payload = self.complete_payload(first_amount="590")
        invalid = {**payload, "A01-01-credit_amount": "600"}
        self.assertContains(self.client.post(edit, invalid), "借贷金额不平")
        attempt.refresh_from_db()
        self.assertIsNone(attempt.completed_at)
        self.assertRedirects(self.client.post(edit, payload), self.route("result", attempt))
        attempt.refresh_from_db()
        self.assertEqual(attempt.score, 83)
        self.assertEqual(attempt.grading["entries"][0]["points"], 10)

    def test_cross_student_reads_posts_and_history_are_scoped(self):
        self.start()
        attempt = PracticeAttempt.objects.get()
        self.client.post(self.route("edit", attempt), self.complete_payload())
        another = Client()
        another.force_login(self.other_student)
        for name in ("edit", "result"):
            self.assertEqual(another.get(self.route(name, attempt)).status_code, 404)
        self.assertEqual(another.post(self.route("edit", attempt), self.complete_payload()).status_code, 404)
        self.assertNotContains(another.get(reverse("practice:history")), self.route("result", attempt))
        response = another.post(reverse("practice:start", args=[self.a01.pk]))
        other = PracticeAttempt.objects.get(student=self.other_student)
        self.assertRedirects(response, self.route("edit", other))

    def test_teacher_and_team_cases_are_restricted_and_post_needs_csrf(self):
        self.assertEqual(self.start(self.b01).status_code, 404)
        teacher_client = Client()
        teacher_client.force_login(self.teacher)
        self.assertEqual(teacher_client.get(reverse("practice:home")).status_code, 403)
        self.assertEqual(teacher_client.post(reverse("practice:start", args=[self.a01.pk])).status_code, 403)
        self.assertNotContains(teacher_client.get(reverse("dashboard")), reverse("practice:home"))
        checked_client = Client(enforce_csrf_checks=True)
        checked_client.force_login(self.student)
        self.assertEqual(checked_client.post(reverse("practice:start", args=[self.a01.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("practice:start", args=[self.a01.pk])).status_code, 405)
        self.assertFalse(PracticeAttempt.objects.exists())

    def test_practice_does_not_change_published_task_or_its_grading_records(self):
        classroom = Classroom.objects.create(name="会计实训一班", teacher=self.teacher)
        Enrollment.objects.create(classroom=classroom, student=self.student)
        publication = Publication.objects.create(classroom=classroom, case=self.a01, request_key=uuid4())
        formal = Task.objects.create(publication=publication, student=self.student)
        self.start()
        attempt = PracticeAttempt.objects.get()
        self.assertRedirects(
            self.client.post(self.route("edit", attempt), self.complete_payload()),
            self.route("result", attempt),
        )
        formal.refresh_from_db()
        self.assertEqual(formal.status, Task.Status.PENDING)
        self.assertEqual(formal.revision, 0)
        for model in (TaskEvent, VoucherSubmission, VoucherDraft):
            self.assertFalse(model.objects.exists())
