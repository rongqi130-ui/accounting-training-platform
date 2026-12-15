"""seed_teaching_demo 专项测试：初始化、幂等、业务检查、两种报表模式与权限隔离。"""
from io import StringIO

from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse

from finance_roles.models import Exercise, Posting
from practice.models import PracticeAttempt

from .demo.cases import DEMO_CASES
from .demo.golden import compare_release, load_golden
from .models import Case, CaseResource, Classroom, DynamicSubmission, Enrollment, Task, Team
from .reports.report_service import BALANCE, calculate_reports
from .reports.state import read_report_state
from .reports.trace import trace_payload
from .services import TEACHER_GROUP
from .student_access import StudentBookAccess

PASSWORD = "DemoTeach2026!"


def dynamic_task(username, title):
    return Task.objects.get(student__username=username, publication__dynamic_assignment__title__contains=title)


def seed(password=PASSWORD):
    call_command("seed_teaching_demo", password=password, confirm_isolated_demo=True, stdout=StringIO())


class SeedTeachingDemoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        # 预置已有用户与班级，验证初始化不影响已有数据。
        cls.existing = get_user_model().objects.create_user(username="existing_user", password="ExistingPass123")
        owner = get_user_model().objects.create_user(username="existing_teacher", password="ExistingPass123")
        owner.groups.add(Group.objects.get_or_create(name=TEACHER_GROUP)[0])
        cls.existing_classroom = Classroom.objects.create(name="已有班级", teacher=owner)
        seed()
        cls.students = {name: get_user_model().objects.get(username=name)
                        for name in [f"demo_student{number:02}" for number in range(1, 13)]}

    def test_accounts_classrooms_and_login(self):
        users = get_user_model().objects
        self.assertEqual(users.filter(username__in=["demo_teacher", "demo_other_teacher"]).count(), 2)
        self.assertEqual(users.filter(username__startswith="demo_student").count(), 12)
        self.assertEqual(Classroom.objects.filter(name__startswith="会计实训").count(), 2)
        self.assertEqual(Team.objects.count(), 4)
        for team in Team.objects.all():
            self.assertEqual(Enrollment.objects.filter(team=team).count(), 3)
        self.assertTrue(users.get(username="demo_teacher").groups.filter(name=TEACHER_GROUP).exists())
        self.assertFalse(users.get(username="demo_student01").groups.filter(name=TEACHER_GROUP).exists())
        for username in ("demo_teacher", "demo_other_teacher", "demo_student01", "demo_student12"):
            self.assertIsNotNone(authenticate(username=username, password=PASSWORD))

    def test_converted_cases_pass_checks_and_match_golden(self):
        self.assertTrue(Case.objects.filter(code="A01", version=1).exists())
        self.assertTrue(Case.objects.filter(code="B01", version=1).exists())
        for meta in DEMO_CASES:
            resource = CaseResource.objects.get(code=meta["code"])
            self.assertEqual(resource.difficulty, meta["difficulty"])
            self.assertTrue(resource.objectives)
            self.assertIn("预计实训时长", resource.description)
            release = resource.teaching_releases.get()
            self.assertEqual(compare_release(release, load_golden(meta["golden"])), [])
            content = release.version.content_snapshot
            self.assertTrue(content.transactions)
            self.assertTrue(content.source_documents)
            self.assertTrue(content.assessment.reference_answers)
            for document in content.source_documents:
                self.assertTrue(document["fields"]["number"].startswith("DEMO-"))
        # 未转换账例不产生演示资源。
        self.assertFalse(CaseResource.objects.filter(code__in=["K0-G01", "K0-G07"]).exists())

    def test_dynamic_task_status_matrix(self):
        first = dynamic_task("demo_student01", "制造企业")
        self.assertEqual(first.status, Task.Status.SUBMITTED)
        self.assertEqual(str(first.dynamic_submissions.get().score), "100.00")
        resubmitted = dynamic_task("demo_student02", "制造企业")
        self.assertEqual(resubmitted.status, Task.Status.SUBMITTED)
        attempts = list(resubmitted.dynamic_submissions.order_by("attempt"))
        self.assertEqual([row.attempt for row in attempts], [1, 2])
        self.assertLess(attempts[0].score, attempts[1].score)
        self.assertEqual(str(attempts[1].score), "100.00")
        self.assertTrue(resubmitted.events.filter(status=Task.Status.RETURNED).exists())
        self.assertTrue(attempts[0].snapshot["vouchers"])
        for username, title in (("demo_student03", "制造企业"), ("demo_student09", "企业亏损")):
            returned = dynamic_task(username, title)
            self.assertEqual(returned.status, Task.Status.RETURNED)
            submission = returned.dynamic_submissions.get()
            self.assertLess(submission.score, 100)
            self.assertTrue(returned.events.filter(status=Task.Status.RETURNED).exists())
        started = dynamic_task("demo_student04", "制造企业")
        self.assertFalse(started.dynamic_submissions.exists())
        self.assertGreater(started.student_book.vouchers.count(), 0)
        draft = dynamic_task("demo_student05", "制造企业")
        self.assertEqual(draft.student_book.vouchers.get().status, "draft")
        self.assertTrue(draft.report_draft.amounts)
        untouched = dynamic_task("demo_student06", "制造企业")
        self.assertFalse(hasattr(untouched, "student_book"))
        self.assertEqual(untouched.status, Task.Status.PENDING)

    def test_two_report_modes_and_scores(self):
        independent = dynamic_task("demo_student01", "制造企业").dynamic_submissions.get()
        self.assertIsNotNone(independent.report_score)
        self.assertEqual(independent.snapshot["config"]["report_mode"], "independent")
        self.assertEqual(independent.snapshot["config"]["voucher_weight"], 60)
        automatic = dynamic_task("demo_student05", "商贸企业").dynamic_submissions.get()
        self.assertIsNone(automatic.report_score)
        self.assertEqual(automatic.snapshot["config"]["voucher_weight"], 100)
        self.assertEqual(automatic.snapshot["config"]["report_weight"], 0)
        # 系统生成报表任务的学生账套报表由真实凭证计算。
        derived = automatic.snapshot["derived_reports"]["balance_sheet"]["items"]
        self.assertTrue(any(row["amounts"].get("closing") for row in derived))
        loss = dynamic_task("demo_student07", "企业亏损").dynamic_submissions.get()
        self.assertEqual(loss.snapshot["amounts"]["IS_NET_PROFIT.period"], "-80000.00")
        self.assertEqual(str(loss.score), "100.00")

    def test_builtin_a01_states(self):
        states = {task.student.username: task for task in Task.objects.filter(
            publication__case__code="A01", publication__classroom__name="会计实训一班")}
        self.assertEqual(states["demo_student01"].status, Task.Status.SUBMITTED)
        self.assertEqual(states["demo_student02"].status, Task.Status.SUBMITTED)
        self.assertEqual(states["demo_student02"].events.count(), 3)
        self.assertEqual(states["demo_student03"].status, Task.Status.RETURNED)
        self.assertEqual(states["demo_student04"].status, Task.Status.APPROVED)
        self.assertEqual(states["demo_student04"].events.filter(status=Task.Status.APPROVED).count(), 1)
        self.assertEqual(states["demo_student05"].voucherdraft.version, 1)
        self.assertEqual(states["demo_student06"].status, Task.Status.PENDING)
        self.assertFalse(states["demo_student06"].events.exists())
        self.assertTrue(states["demo_student01"].events.get().voucher_submission.vouchers)

    def test_b01_roles_handoffs_and_review(self):
        first = Exercise.objects.get(task__team__name="第 1 组", task__publication__classroom__name="会计实训一班")
        self.assertEqual((first.stage, first.task.status), ("paid", Task.Status.APPROVED))
        self.assertTrue(Posting.objects.filter(exercise=first).exists())
        self.assertNotEqual(first.maker, first.reviewer)
        second = Exercise.objects.get(task__team__name="第 2 组")
        self.assertEqual((second.stage, second.task.status), ("paid", Task.Status.SUBMITTED))
        self.assertTrue(second.handoffs.filter(action="returned").exists())
        third = Exercise.objects.get(task__team__name="第 3 组")
        self.assertEqual((third.stage, third.task.status), ("ready", Task.Status.PENDING))
        other = Exercise.objects.get(task__publication__classroom__name="会计实训二班")
        self.assertEqual(other.stage, "review")

    def test_practice_history_scores_and_error_details(self):
        attempts = PracticeAttempt.objects.filter(student__username="demo_student01", completed_at__isnull=False)
        self.assertEqual(attempts.count(), 2)
        scores = sorted(attempt.score for attempt in attempts)
        self.assertEqual(scores, [83, 100])
        failed = attempts.get(score=83)
        reasons = [row for row in failed.grading["details"] if row["reason"]]
        self.assertTrue(reasons)
        self.assertTrue(all(row["explanation"] for row in reasons))
        open_attempt = PracticeAttempt.objects.get(student__username="demo_student03", completed_at__isnull=True)
        self.assertTrue(open_attempt.vouchers)
        self.assertEqual(PracticeAttempt.objects.filter(student__username="demo_student10").count(), 1)

    def test_reports_and_amount_trace_come_from_real_vouchers(self):
        task = dynamic_task("demo_student01", "制造企业")
        student = self.students["demo_student01"]
        book = task.student_book
        state = read_report_state(StudentBookAccess(student), book.pk)
        calculation = calculate_reports(state)
        payload = trace_payload(calculation, BALANCE, "BS_CASH", "closing", state.state_digest)
        self.assertTrue(payload["rules"])
        voucher_rules = [rule for rule in payload["rules"] if rule.get("vouchers")]
        self.assertTrue(voucher_rules)
        numbers = {voucher["number"] for rule in voucher_rules for voucher in rule["vouchers"]}
        self.assertTrue(numbers <= set(book.vouchers.values_list("number", flat=True)))
        standard = task.publication.case.teaching_release.standard_reports[BALANCE]
        expected = next(row["amounts"]["closing"] for row in standard["items"] if row["id"] == "BS_CASH")
        self.assertEqual(payload["amount"], expected)

    def test_student_answers_not_exposed_and_class_isolation(self):
        task = dynamic_task("demo_student06", "制造企业")
        self.client.force_login(self.students["demo_student06"])
        response = self.client.get(reverse("student_case", args=[task.pk]))
        self.assertEqual(response.status_code, 200)
        for secret in ("reference_answers", "standard_reports", "scoring_rules", "知识点", "explanation"):
            self.assertNotContains(response, secret)
        self.client.force_login(self.students["demo_student10"])
        self.assertEqual(self.client.get(reverse("student_case", args=[task.pk])).status_code, 404)

    def test_students_see_scores_immediately_in_practice_mode(self):
        task = dynamic_task("demo_student01", "制造企业")
        self.client.force_login(self.students["demo_student01"])
        page = self.client.get(reverse("student_dynamic_submission", args=[task.pk, 1]))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "考核结束后显示成绩")
        self.assertContains(page, "100.00")
        self.client.force_login(self.students["demo_student02"])
        self.assertEqual(self.client.get(reverse("student_dynamic_submission", args=[task.pk, 1])).status_code, 404)

    def test_rerun_is_idempotent_and_preserves_passwords(self):
        def snapshot():
            drafts = {}
            for task in Task.objects.all():
                draft = getattr(task, "voucherdraft", None)
                drafts[task.pk] = draft.version if draft else None
            return {
                "tasks": sorted(Task.objects.values_list("pk", "status")),
                "events": sorted((task.pk, task.events.count()) for task in Task.objects.all()),
                "drafts": sorted(drafts.items()),
                "submissions": sorted(DynamicSubmission.objects.values_list("task_id", "attempt", "score")),
                "exercises": sorted((exercise.task_id, exercise.stage, exercise.revision) for exercise in Exercise.objects.all()),
                "practice": sorted(PracticeAttempt.objects.values_list("pk", "score", "completed_at")),
            }

        counts = (Task.objects.count(), CaseResource.objects.count(), Team.objects.count(),
                  DynamicSubmission.objects.count(), PracticeAttempt.objects.count(),
                  get_user_model().objects.count())
        before = snapshot()
        seed(password="AnotherPass999")
        self.assertEqual(counts, (Task.objects.count(), CaseResource.objects.count(), Team.objects.count(),
                                  DynamicSubmission.objects.count(), PracticeAttempt.objects.count(),
                                  get_user_model().objects.count()))
        self.assertEqual(before, snapshot())
        # 重复初始化不得改动已退回状态或覆盖已保存草稿版本。
        self.assertEqual(Task.objects.get(student__username="demo_student03", publication__case__code="A01").status,
                         Task.Status.RETURNED)
        self.assertEqual(Task.objects.get(student__username="demo_student03", publication__case__code="A01").events.count(), 2)
        self.assertEqual(Task.objects.get(student__username="demo_student05", publication__case__code="A01").voucherdraft.version, 1)
        self.assertEqual(Task.objects.get(student__username="demo_student11", publication__case__code="A01").voucherdraft.version, 1)
        self.assertIsNotNone(authenticate(username="demo_student01", password=PASSWORD))
        self.assertIsNone(authenticate(username="demo_student01", password="AnotherPass999"))
        attempts = list(dynamic_task("demo_student02", "制造企业").dynamic_submissions.order_by("attempt"))
        self.assertEqual([row.attempt for row in attempts], [1, 2])

    def test_existing_data_is_untouched(self):
        self.assertTrue(get_user_model().objects.filter(username="existing_user").exists())
        self.assertIsNotNone(authenticate(username="existing_user", password="ExistingPass123"))
        self.assertTrue(Classroom.objects.filter(name="已有班级").exists())

    def test_requires_isolated_confirmation(self):
        with self.assertRaises(CommandError):
            call_command("seed_teaching_demo", password=PASSWORD, stdout=StringIO())
        with override_settings(SETTINGS_MODULE="platform_config.settings_production"):
            with self.assertRaises(CommandError):
                call_command("seed_teaching_demo", password=PASSWORD, confirm_isolated_demo=True, stdout=StringIO())
        with self.assertRaises(CommandError):
            call_command("seed_teaching_demo", password="short", confirm_isolated_demo=True, stdout=StringIO())
