from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from basic_accounting.models import VoucherSubmission
from teaching.models import Case, Classroom, Enrollment, Task, Team
from teaching.services import publish_tasks

from .models import Exercise, Handoff, PaymentRequest, Posting


class B01FlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.teacher = users.create_user("finance-teacher")
        cls.other_teacher = users.create_user("other-finance-teacher")
        cls.classroom = Classroom.objects.create(name="分岗一班", teacher=cls.teacher)
        cls.team = Team.objects.create(classroom=cls.classroom, name="第一组")
        other_team = Team.objects.create(classroom=cls.classroom, name="第二组")
        cls.students = [users.create_user(f"finance-{index}") for index in range(6)]
        cls.maker, cls.reviewer, cls.cashier, cls.outsider = cls.students[:4]
        for index, student in enumerate(cls.students):
            Enrollment.objects.create(
                classroom=cls.classroom, student=student, team=cls.team if index < 3 else other_team
            )
        publish_tasks(cls.classroom, Case.objects.get(code="B01"), uuid4())
        cls.task = Task.objects.get(team=cls.team)
        cls.workbench = reverse("finance_roles:workbench", args=[cls.task.pk])
        cls.task_page = reverse("task", args=[cls.task.pk])
        cls.roles = {"maker": cls.maker.pk, "reviewer": cls.reviewer.pk, "cashier": cls.cashier.pk}

    def act(self, user, action, revision, **fields):
        self.client.force_login(user)
        return self.client.post(
            self.workbench, {"action": action, "revision": revision, **fields}, follow=True
        )

    def assign(self):
        response = self.act(self.teacher, "assign", 0, **self.roles)
        self.assertContains(response, "岗位已保存")
        return Exercise.objects.get(task=self.task)

    def apply(self, revision, supporting_note="已核对 B01-01 模拟应付明细"):
        return self.act(
            self.maker, "apply", revision, amount="1200.00", purpose="清偿已入账款项",
            supporting_note=supporting_note,
        )

    def finish_payment(self):
        self.assign()
        self.apply(1)
        self.act(self.reviewer, "authorize", 2, note="金额和附件已核对")
        return self.act(self.cashier, "pay", 3, receipt_reference="B01-02")

    def test_three_role_workflow_can_return_then_pay_only_once(self):
        self.assign()
        self.assertContains(self.apply(1, supporting_note=""), "付款申请已提交审核")
        failed = self.act(self.reviewer, "authorize", 2, note="")
        self.assertContains(failed, "模拟附件说明缺失")
        self.assertContains(self.act(self.reviewer, "return", 2, note=""), "请填写审核退回理由")
        self.assertContains(self.act(self.reviewer, "return", 2, note="补充附件说明"), "已退回制单岗")
        self.assertContains(self.apply(3), "付款申请已提交审核")
        self.assertContains(
            self.act(self.reviewer, "authorize", 3, note=""),
            "岗位或流程已更新",
        )
        self.assertContains(self.act(self.reviewer, "authorize", 4, note="通过"), "审核已通过")
        self.assertContains(
            self.act(self.cashier, "pay", 5, receipt_reference="B01-03"),
            "请输入本案例的模拟回执编号 B01-02",
        )
        self.assertFalse(Posting.objects.exists())
        self.assertEqual(Exercise.objects.get(task=self.task).stage, Exercise.Stage.PAYMENT)

        response = self.act(self.cashier, "pay", 5, receipt_reference="b01-02")
        self.assertContains(response, "账务结果已生成")
        self.assertContains(response, "3800.00")
        self.assertContains(response, "补充附件说明")
        self.assertContains(self.act(self.cashier, "pay", 5, receipt_reference="B01-02"), "已登记")
        posting = Posting.objects.get()
        self.assertEqual(posting.bank_balance, Decimal("3800.00"))
        self.assertEqual(posting.payable_balance, Decimal("0.00"))
        self.assertEqual(posting.application.amount, Decimal("1200.00"))
        self.assertEqual(PaymentRequest.objects.count(), 2)
        self.assertEqual(Handoff.objects.filter(action=Handoff.Action.PAID).count(), 1)
        self.assertEqual(self.task.events.count(), 1)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, Task.Status.SUBMITTED)

    def test_other_roles_and_other_teams_cannot_bypass_workflow(self):
        exercise = self.assign()
        self.assertContains(
            self.act(self.cashier, "pay", 1, receipt_reference="B01-02"), "当前岗位或流程状态不能"
        )
        self.apply(1)
        self.assertContains(self.act(self.maker, "authorize", 2, note=""), "当前岗位或流程状态不能")
        self.assertContains(self.act(self.teacher, "authorize", 2, note=""), "当前岗位或流程状态不能")
        self.assertContains(
            self.act(self.cashier, "pay", 2, receipt_reference="B01-02"), "当前岗位或流程状态不能"
        )
        for user in (self.outsider, self.other_teacher):
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.workbench).status_code, 404)
            self.assertEqual(self.client.post(self.workbench, {"action": "pay"}).status_code, 404)
        self.client.force_login(self.maker)
        self.assertRedirects(
            self.client.post(self.task_page, {"action": "submit", "revision": 0, "body": "绕过流程"}),
            self.workbench,
        )
        exercise.refresh_from_db()
        self.assertEqual(exercise.stage, Exercise.Stage.REVIEW)
        self.assertFalse(self.task.events.exists())
        self.assertFalse(Posting.objects.exists())

    def test_role_assignment_is_scoped_and_locks_after_first_request(self):
        invalid_roles = {**self.roles, "cashier": self.outsider.pk}
        self.assertContains(self.act(self.teacher, "assign", 0, **invalid_roles), "errorlist")
        duplicate_roles = {**self.roles, "reviewer": self.maker.pk}
        self.assertContains(self.act(self.teacher, "assign", 0, **duplicate_roles), "三位不同")
        self.assertFalse(Exercise.objects.exists())
        exercise = self.assign()
        self.apply(1)
        self.assertContains(
            self.act(self.teacher, "assign", 2, **self.roles), "当前岗位或流程状态不能"
        )
        exercise.refresh_from_db()
        self.assertEqual(exercise.reviewer_id, self.reviewer.pk)

    def test_teacher_return_uses_supplement_without_reopening_payment(self):
        self.finish_payment()
        self.client.force_login(self.teacher)
        response = self.client.post(self.task_page, {
            "action": "return", "revision": 1, "body": "补充说明付款依据。",
        }, follow=True)
        self.assertContains(response, "补充说明付款依据")
        self.assertContains(
            self.act(self.reviewer, "supplement", 4, note="尝试越权"), "当前岗位或流程状态不能"
        )
        self.assertContains(
            self.act(self.maker, "supplement", 4, note="依据已入账的应付明细。"), "补充说明已提交"
        )
        self.client.force_login(self.teacher)
        response = self.client.post(self.task_page, {
            "action": "approve", "revision": 3, "body": "同意通过",
        }, follow=True)
        self.assertContains(response, "同意通过")
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, Task.Status.APPROVED)
        self.assertEqual(Posting.objects.count(), 1)

    def test_a01_and_b01_can_complete_side_by_side_in_the_same_classroom(self):
        self.finish_payment()
        publish_tasks(self.classroom, Case.objects.get(code="A01"), uuid4())
        accounting = Task.objects.get(student=self.maker)
        edit_url = reverse("basic_accounting:edit", args=[accounting.pk])
        self.client.force_login(self.maker)
        data = {"action": "submit", "revision": 0, "draft_version": 0}
        fields = ("memo", "debit_account", "debit_amount", "credit_account", "credit_amount")
        for code, values in (
            ("A01-01", ("办公用品", "6602", "600", "1002", "600")),
            ("A01-02", ("收到服务款", "1002", "2000", "6001", "2000")),
            ("A01-03", ("提取备用金", "1001", "500", "1002", "500")),
        ):
            data.update({f"{code}-{field}": value for field, value in zip(fields, values)})
        self.assertEqual(self.client.post(edit_url, data).status_code, 302)
        event = VoucherSubmission.objects.get(event__task=accounting).event
        report = self.client.get(reverse("basic_accounting:submission", args=[accounting.pk, event.pk]))
        self.assertEqual(report.context["reports"]["totals"]["ending_debit"], Decimal("12000.00"))
        self.assertEqual(Posting.objects.get(exercise__task=self.task).bank_balance, Decimal("3800.00"))
        dashboard = self.client.get(reverse("dashboard"))
        self.assertContains(dashboard, "A01")
        self.assertContains(dashboard, "B01")
        self.client.force_login(self.teacher)
        for task in (accounting, self.task):
            self.client.post(reverse("task", args=[task.pk]), {
                "action": "approve", "revision": 1, "body": "课堂联调通过",
            })
            task.refresh_from_db()
            self.assertEqual(task.status, Task.Status.APPROVED)

    def test_hd_role_guidance_follows_handoffs(self):
        self.assign()
        self.client.force_login(self.maker)
        page = self.client.get(self.workbench)
        self.assertContains(page, 'class="training-banner"')
        self.assertContains(page, "当前身份　制单岗")
        self.assertNotContains(page, reverse("classroom", args=[self.classroom.pk]))
        self.assertContains(page, 'value="apply"')
        self.assertNotContains(page, 'value="authorize"')
        self.apply(1)
        self.act(self.reviewer, "return", 2, note="请核对付款依据")
        self.client.force_login(self.maker)
        self.assertContains(self.client.get(self.workbench), "请核对付款依据")
        self.apply(3)
        self.act(self.reviewer, "authorize", 4, note="同意")
        self.assertContains(self.client.get(self.workbench), "请出纳岗核对申请")
        self.act(self.cashier, "pay", 5, receipt_reference="B01-02")
        self.client.force_login(self.teacher)
        self.client.post(self.task_page, {"action":"return", "revision":1, "body":"请补充明细"})
        self.client.force_login(self.maker)
        page = self.client.get(self.workbench)
        self.assertContains(page, "请补充明细")
        self.assertContains(page, 'value="supplement"')
        self.assertNotContains(page, 'value="pay"')
        self.assertEqual(Posting.objects.count(), 1)

    def test_hd_history_loads_twenty_per_batch(self):
        self.assign()
        for i in range(10):
            self.apply(1 + i * 2)
            self.act(self.reviewer, "return", 2 + i * 2, note=f"请补充第{i+1}项")
        page = self.client.get(self.workbench)
        self.assertContains(page, "data-record=", count=20)
        self.assertContains(page, "21 条记录")
        other = self.client.get(self.workbench, {"page":2, "section":"rows"})
        guarded = self.client.get(self.workbench, {"page": 2, "section": "rows",
                                                    "after": page.context["history"].continuation})
        self.assertEqual(guarded.status_code, 200)
        self.assertEqual(list(guarded.context["history"]), list(other.context["history"]))
        self.assertContains(other, "data-record=", count=1)
        self.assertNotContains(other, "<header")
        self.assertFalse(set(page.context["history"]) & set(other.context["history"]))
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(self.workbench, {"page":2,"section":"rows"}).status_code, 404)
