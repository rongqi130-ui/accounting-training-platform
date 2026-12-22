from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from teaching.models import Case, Classroom, Enrollment, Task
from teaching.services import publish_tasks

from .models import VoucherDraft, VoucherSubmission


class A01FlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.teacher = users.create_user("teacher-a01")
        cls.other_teacher = users.create_user("other-teacher-a01")
        cls.student = users.create_user("student-a01")
        cls.peer = users.create_user("peer-a01")
        cls.classroom = Classroom.objects.create(name="实训一班", teacher=cls.teacher)
        for student in (cls.student, cls.peer):
            Enrollment.objects.create(classroom=cls.classroom, student=student)
        publish_tasks(cls.classroom, Case.objects.get(code="A01", version=1), uuid4())
        cls.task = Task.objects.get(student=cls.student)
        cls.task_url = reverse("task", args=[cls.task.pk])
        cls.edit_url = reverse("basic_accounting:edit", args=[cls.task.pk])

    def payload(self, action="submit", revision=0, draft_version=0, first_credit="600.00"):
        data = {"action": action, "revision": revision, "draft_version": draft_version}
        fields = ("memo", "debit_account", "debit_amount", "credit_account", "credit_amount")
        for code, values in (
            ("A01-01", ("购买办公用品", "6602", "600.00", "1002", first_credit)),
            ("A01-02", ("收到服务款", "1002", "2000.00", "6001", "2000.00")),
            ("A01-03", ("提取备用现金", "1001", "500.00", "1002", "500.00")),
        ):
            data.update({f"{code}-{field}": value for field, value in zip(fields, values)})
        return data

    def report_url(self, event_id):
        return reverse("basic_accounting:submission", args=[self.task.pk, event_id])

    def test_queue_competing_saves_and_replay(self):
        from unittest.mock import Mock, patch
        from django.core import signing
        from practice.draft_queue import encode
        from teaching.task_queue import apply_task, outcome, SALT

        self.client.force_login(self.student)
        with self.settings(DRAFT_KAFKA_ENABLED=True), patch("practice.draft_queue.publish") as send:
            responses = [self.client.post(self.edit_url, self.payload("save", first_credit=value))
                         for value in ("600.00", "590.00")]
        self.assertEqual([r.status_code for r in responses], [202, 202])
        tickets = [signing.loads(r.context["queue_ticket"], salt=SALT) for r in responses]
        self.assertEqual(outcome(self.task, tickets[0]), "queued")
        message = Mock()
        message.key.return_value = str(self.task.pk).encode()
        message.value.return_value = encode(send.call_args_list[0].args[0])
        self.assertTrue(apply_task(message))
        self.assertFalse(apply_task(message))
        message.value.return_value = encode(send.call_args_list[1].args[0])
        self.assertFalse(apply_task(message))
        self.assertEqual([outcome(self.task, t) for t in tickets], ["saved", "conflict"])
        self.assertEqual(VoucherDraft.objects.get(task=self.task).version, 1)

    def test_unbalanced_voucher_can_be_saved_but_cannot_post(self):
        self.client.force_login(self.student)
        self.assertRedirects(
            self.client.post(self.edit_url, self.payload("save", first_credit="590.00")),
            self.edit_url,
        )
        draft = VoucherDraft.objects.get(task=self.task)
        self.assertEqual(draft.vouchers["A01-01"]["credit_amount"], "590.00")
        response = self.client.post(self.edit_url, self.payload(draft_version=1, first_credit="590.00"))
        self.assertContains(response, "借贷金额不平")
        self.assertContains(self.client.get(self.edit_url), "590.00")
        self.assertFalse(VoucherSubmission.objects.exists())
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, Task.Status.PENDING)

    def test_invalid_amounts_accounts_and_blank_source_are_rejected(self):
        self.client.force_login(self.student)
        data = self.payload()
        data["A01-01-debit_amount"] = "600.009"
        data["A01-02-credit_account"] = "1002"
        data["A01-03-memo"] = ""
        response = self.client.post(self.edit_url, data)
        errors = [form.errors for _, form in response.context["rows"]]
        self.assertIn("debit_amount", errors[0])
        self.assertIn("credit_account", errors[1])
        self.assertIn("memo", errors[2])
        self.assertFalse(VoucherSubmission.objects.exists())

    def test_submitted_vouchers_produce_ledger_and_two_reconciled_statements(self):
        self.client.force_login(self.student)
        self.assertRedirects(self.client.post(self.edit_url, self.payload()), self.task_url)
        submission = VoucherSubmission.objects.get(event__task=self.task)
        self.client.force_login(self.teacher)
        response = self.client.get(self.report_url(submission.event_id))
        for label in ("总账", "科目试算平衡表", "简式利润表", "简式资产负债表"):
            self.assertContains(response, label)
        report = response.context["reports"]
        self.assertEqual(report["totals"], {
            "opening_debit": Decimal("10000.00"), "opening_credit": Decimal("10000.00"),
            "debit": Decimal("3100.00"), "credit": Decimal("3100.00"),
            "ending_debit": Decimal("12000.00"), "ending_credit": Decimal("12000.00"),
        })
        self.assertEqual(dict(report["income"])["本期净利润"], Decimal("1400.00"))
        self.assertEqual(dict(report["assets"])["资产合计"], Decimal("11400.00"))
        self.assertEqual(dict(report["equity"])["负债和所有者权益合计"], Decimal("11400.00"))
        bank = next(account for account in report["accounts"] if account["code"] == "1002")
        self.assertEqual([row["balance"] for row in bank["entries"]],
                         [Decimal("9400.00"), Decimal("11400.00"), Decimal("10900.00")])
        for actor in (self.peer, self.other_teacher):
            self.client.force_login(actor)
            self.assertEqual(self.client.get(self.report_url(submission.event_id)).status_code, 404)
            self.assertEqual(self.client.post(self.edit_url, self.payload()).status_code, 404)

    def test_return_restores_previous_inputs_and_resubmit_preserves_both_snapshots(self):
        self.client.force_login(self.student)
        self.client.post(self.edit_url, self.payload())
        first = VoucherSubmission.objects.get(event__task=self.task)
        self.client.force_login(self.teacher)
        self.client.post(self.task_url, {"action": "return", "body": "补充凭证摘要", "revision": 1})
        self.client.force_login(self.student)
        self.assertContains(self.client.get(self.edit_url), "购买办公用品")
        revised = self.payload(revision=2)
        revised["A01-01-memo"] = "行政部门购买办公用品"
        self.client.post(self.edit_url, revised)
        self.client.post(self.edit_url, revised)
        entries = VoucherSubmission.objects.filter(event__task=self.task).order_by("event_id")
        self.assertEqual(entries.count(), 2)
        self.assertEqual(entries.first().pk, first.pk)
        self.assertEqual(entries.first().vouchers["A01-01"]["memo"], "购买办公用品")
        self.assertEqual(entries.last().vouchers["A01-01"]["memo"], "行政部门购买办公用品")
        report = self.client.get(self.report_url(entries.last().event_id)).context["reports"]
        self.assertEqual(report["totals"]["debit"], Decimal("3100.00"))
        self.client.force_login(self.teacher)
        self.client.post(self.task_url, {"action": "approve", "revision": 3, "body": "已通过"})
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, Task.Status.APPROVED)

    def test_a01_cannot_submit_text_through_old_route_or_overwrite_newer_draft(self):
        self.client.force_login(self.student)
        self.assertRedirects(
            self.client.post(self.task_url, {"action": "submit", "revision": 0, "body": "旧表单"}),
            self.edit_url,
        )
        self.client.post(self.edit_url, self.payload("save", first_credit="590.00"))
        response = self.client.post(self.edit_url, self.payload("save"))
        self.assertContains(response, "任务或草稿已更新")
        self.assertEqual(VoucherDraft.objects.get(task=self.task).vouchers["A01-01"]["credit_amount"], "590.00")
        self.assertFalse(self.task.events.exists())
