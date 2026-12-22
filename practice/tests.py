from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import Client, TestCase
from django.urls import reverse

from basic_accounting.models import VoucherDraft, VoucherSubmission
from teaching.models import Case, Classroom, Enrollment, Publication, Task, TaskEvent
from teaching.services import TEACHER_GROUP

from .models import PracticeAttempt
from .services import save_attempt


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

    def test_autosave_restores_partial_draft_and_server_revision(self):
        self.start()
        attempt = PracticeAttempt.objects.get()
        edit = self.route("edit", attempt)
        checked = Client(enforce_csrf_checks=True)
        checked.force_login(self.student)
        checked.get(edit)
        token = checked.cookies["csrftoken"].value
        response = checked.post(self.route("autosave", attempt), {
            "revision": 0, "A01-01-memo": "草稿摘要", "A01-01-debit_amount": "12.5",
        }, HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.json(), {"status": "saved", "revision": 1})
        checked.logout()
        checked.force_login(self.student)
        response = checked.get(edit)
        self.assertContains(response, "草稿摘要")
        voucher = response.context["rows"][0][1].initial
        self.assertIsNone(voucher["credit_amount"])
        self.assertEqual(voucher["debit_amount"], "12.50")
        self.assertEqual(response.context["revision"].initial["revision"], 1)

    def test_autosave_rejects_invalid_fields_without_mutating_draft(self):
        self.start()
        attempt = PracticeAttempt.objects.get()
        response = self.client.post(self.route("autosave", attempt), {
            "revision": 0, "A01-01-debit_amount": "12..",
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["status"], "invalid")
        attempt.refresh_from_db()
        self.assertEqual(attempt.revision, 0)
        self.assertEqual(attempt.vouchers["A01-01"], {})

    def test_autosave_requires_owner_student_role_csrf_and_post(self):
        self.start()
        attempt = PracticeAttempt.objects.get()
        url = self.route("autosave", attempt)
        self.assertEqual(self.client.get(url).status_code, 405)
        another = Client()
        self.assertRedirects(another.post(url, {"revision": 0}), f'{reverse("login")}?next={url}')
        another.force_login(self.other_student)
        self.assertEqual(another.post(url, {"revision": 0}).status_code, 404)
        another.force_login(self.teacher)
        self.assertEqual(another.post(url, {"revision": 0}).status_code, 403)
        checked = Client(enforce_csrf_checks=True)
        checked.force_login(self.student)
        self.assertEqual(checked.post(url, {"revision": 0}).status_code, 403)
        attempt.refresh_from_db()
        self.assertEqual(attempt.revision, 0)

    def test_stale_autosave_and_retry_cannot_overwrite_newer_contents(self):
        self.start()
        attempt = PracticeAttempt.objects.get()
        url = self.route("autosave", attempt)
        original = {"revision": 0, "A01-01-memo": "原草稿"}
        self.assertEqual(self.client.post(url, original).json()["revision"], 1)
        replay = {**original, "replay": "1"}
        self.assertEqual(self.client.post(url, replay).json(), {"status": "saved", "revision": 1})
        self.assertEqual(self.client.post(url, original).status_code, 409)
        newer = {"revision": 1, "A01-01-memo": "新草稿"}
        self.assertEqual(self.client.post(url, newer).json()["revision"], 2)
        response = self.client.post(url, replay)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["status"], "conflict")
        attempt.refresh_from_db()
        self.assertEqual(attempt.revision, 2)
        self.assertEqual(attempt.vouchers["A01-01"]["memo"], "新草稿")

    def test_repeat_submission_and_late_autosave_preserve_formal_result(self):
        self.start()
        attempt = PracticeAttempt.objects.get()
        edit = self.route("edit", attempt)
        result = self.route("result", attempt)
        self.assertRedirects(self.client.post(edit, self.complete_payload()), result)
        attempt.refresh_from_db()
        # Exercise the write path reached if the second caller read an open attempt.
        same = save_attempt(attempt.pk, self.student, {}, 0, submit=True)
        self.assertEqual(same.grading, attempt.grading)
        self.assertRedirects(self.client.post(edit, {"action": "submit"}), result)
        response = self.client.post(self.route("autosave", attempt), {
            "revision": attempt.revision, "A01-01-memo": "迟到的草稿",
        })
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["status"], "completed")
        self.assertEqual(PracticeAttempt.objects.values(
            "revision", "vouchers", "score", "grading", "completed_at",
        ).get(), {
            "revision": attempt.revision, "vouchers": attempt.vouchers, "score": 100,
            "grading": attempt.grading, "completed_at": attempt.completed_at,
        })

    def test_mistake_details_match_original_scoring_and_ledger(self):
        self.start()
        attempt = PracticeAttempt.objects.get()
        self.client.post(self.route("edit", attempt), self.complete_payload(first_amount="590"))
        attempt.refresh_from_db()
        self.assertEqual(attempt.score, 83)
        details = attempt.grading["details"]
        self.assertEqual(sum(item["maximum"] for item in details), 100)
        self.assertEqual(sum(item["score"] for item in details), attempt.score)
        response = self.client.get(self.route("mistake_detail", attempt))
        deductions = response.context["details"]
        self.assertEqual(len(deductions), 3)
        first = deductions[0]
        self.assertIn("A01-01", first["business"])
        self.assertEqual(first["label"], "借贷金额")
        self.assertEqual(first["student"], "590.00 元")
        self.assertEqual(first["reference"], "600.00 元")
        self.assertEqual((first["score"], first["maximum"]), (0, 5))
        self.assertIn("原始单据", first["reason"])
        self.assertIn("管理费用", first["explanation"])
        self.assertContains(response, "借方发生额 590.00 元")
        self.assertContains(self.client.get(reverse("practice:mistakes")), "3 项扣分")

    def test_mistakes_are_private_and_in_progress_attempt_has_no_answers(self):
        self.start()
        attempt = PracticeAttempt.objects.get()
        detail = self.route("mistake_detail", attempt)
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertNotContains(self.client.get(self.route("edit", attempt)), "参考答案")
        self.client.post(self.route("edit", attempt), self.complete_payload(first_amount="590"))
        another = Client()
        self.assertEqual(another.get(detail).status_code, 302)
        another.force_login(self.other_student)
        self.assertEqual(another.get(detail).status_code, 404)
        self.assertNotContains(another.get(reverse("practice:mistakes")), detail)
        another.force_login(self.teacher)
        self.assertEqual(another.get(detail).status_code, 403)

    def test_legacy_grading_is_displayed_without_rewriting_history(self):
        self.start()
        attempt = PracticeAttempt.objects.get()
        self.client.post(self.route("edit", attempt), self.complete_payload(first_amount="590"))
        attempt.refresh_from_db()
        old_grading = {key: value for key, value in attempt.grading.items() if key != "details"}
        PracticeAttempt.objects.filter(pk=attempt.pk).update(grading=old_grading)
        self.assertContains(self.client.get(self.route("result", attempt)), "83 / 100 分")
        self.assertContains(self.client.get(self.route("mistake_detail", attempt)), "590.00 元")
        attempt.refresh_from_db()
        self.assertEqual(attempt.grading, old_grading)

    def test_catalog_search_categories_and_unavailable_cases(self):
        catalog = reverse("practice:catalog")
        start = reverse("practice:start", args=[self.a01.pk])
        response = self.client.get(catalog, {"category": "basic", "q": " a01 "})
        self.assertContains(response, start)
        for label in ("基础会计综合实训", "原始凭证实训", "记账凭证实训", "账簿及报表实训", "分岗专项实训"):
            self.assertContains(response, label)
        self.assertContains(self.client.get(catalog, {"q": self.a01.title}), start)
        for filters in ({"category": "voucher"}, {"q": "不存在"}, {"q": "B01"}, {"category": "unknown"}):
            response = self.client.get(catalog, filters)
            self.assertContains(response, "暂无开放案例")
            self.assertNotContains(response, start)
        self.assertEqual(self.start(self.b01).status_code, 404)

    def test_result_offers_retry_until_an_open_book_exists(self):
        self.start()
        attempt = PracticeAttempt.objects.get()
        self.client.post(self.route("edit", attempt), self.complete_payload())
        result = self.route("result", attempt)
        self.assertContains(self.client.get(result), "再练一次")
        retry = self.start().url
        response = self.client.get(result)
        self.assertContains(response, retry)
        self.assertContains(response, "继续实训")
        self.assertNotContains(response, "再练一次")
        self.assertEqual(self.start().url, retry)
        self.assertEqual(PracticeAttempt.objects.count(), 2)
        attempt.refresh_from_db()
        self.assertEqual(attempt.score, 100)

    def test_hd_practice_paging_keeps_each_students_scores_and_mistakes_separate(self):
        for i in range(22):
            response = self.start()
            self.client.post(response.url, self.complete_payload(first_amount="590.00"))
        for name in ("history", "mistakes"):
            url = reverse("practice:" + name)
            first = self.client.get(url)
            self.assertContains(first, 'class="training-banner"')
            self.assertContains(first, "data-attempt=", count=20)
            self.assertContains(first, 'href="?page=2"')
            rest = self.client.get(url, {"page": 2, "section": "rows"})
            self.assertContains(rest, "data-attempt=", count=2)
            self.assertNotContains(rest, "<header")
            self.assertNotContains(rest, "data-more")
            self.assertFalse(set(first.context["page"]) & set(rest.context["page"]))
            if name == "mistakes":
                self.assertContains(rest, "3 项扣分", count=2)
            other = Client()
            other.force_login(self.other_student)
            self.assertNotContains(other.get(url, {"section": "rows"}), "data-attempt=")
