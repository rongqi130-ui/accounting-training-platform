from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import Client, TestCase
from django.urls import reverse

from practice.grading import grade_a01
from practice.models import PracticeAttempt

from .dynamic_grading import InvalidScoringInput, grade_case
from .models import Case, CaseAssessment, CaseContent, CaseResource, Publication, TaskEvent
from .scoring_rules import default_rules
from .services import TEACHER_GROUP
from .test_dynamic_grading import ACCOUNTS, EXPENSE, RECEIPT, journal


class TeacherScoringTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.teacher = users.create_user("score-teacher")
        cls.other = users.create_user("score-other")
        cls.student = users.create_user("score-student")
        group = Group.objects.create(name=TEACHER_GROUP)
        cls.teacher.groups.add(group)
        cls.other.groups.add(group)
        cls.resource = CaseResource.objects.create(
            creator=cls.teacher, code="SCORING", title="评分规则验收案例", mode=Case.Mode.INDIVIDUAL,
        )
        cls.first, cls.second = str(uuid4()), str(uuid4())
        cls.content = CaseContent.objects.create(draft=cls.resource, accounts=ACCOUNTS, transactions=[
            {"id": cls.first, "number": "YW-001", "description": "办公室费用"},
            {"id": cls.second, "number": "YW-002", "description": "收到服务款"},
        ])
        cls.answers = {cls.first: journal(EXPENSE), cls.second: journal(RECEIPT, explanation="通过收现确认收入。")}
        cls.assessment = CaseAssessment.objects.create(content=cls.content, reference_answers=cls.answers)

    def setUp(self):
        self.client.force_login(self.teacher)

    def route(self, name="scoring", resource=None):
        return reverse("resources:" + name, args=[(resource or self.resource).pk])

    def payload(self, **extras):
        self.resource.refresh_from_db()
        return {
            "revision": self.resource.revision, "action": "save", "total": "100",
            "account": "30", "direction": "30", "amount": "40", "partial": "proportional",
            "row0-maximum": "50", "row1-maximum": "50", **extras,
        }

    def mock(self, revision=0):
        return {
            "revision": revision, "lines-TOTAL_FORMS": 2, "lines-INITIAL_FORMS": 2,
            "lines-0-business": self.first, "lines-0-account": "6602", "lines-0-debit": "100.00",
            "lines-1-business": self.first, "lines-1-account": "1002", "lines-1-credit": "100.00",
        }

    def test_default_template_and_teacher_navigation_render_without_writing(self):
        response = self.client.get(self.route())
        self.assertContains(response, "评分配置")
        self.assertContains(response, "YW-001")
        self.assertContains(response, "YW-002")
        self.assertEqual(response.context["global_form"]["total"].value(), "100.00")
        self.assertEqual([row["form"]["maximum"].value() for row in response.context["rows"]], ["50.00", "50.00"])
        self.assertContains(self.client.get(reverse("resources:detail", args=[self.resource.pk])), self.route())
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.scoring_rules, {})

    def test_independent_settings_are_saved_reopened_and_keep_reference_answers(self):
        data = self.payload(**{
            "row0-maximum": "40", "row1-maximum": "60", "row0-override": "on",
            "row0-account": "25", "row0-direction": "25", "row0-amount": "50", "row0-partial": "complete",
        })
        self.assertRedirects(self.client.post(self.route(), data), self.route())
        get = self.client.get(self.route())
        self.assertEqual(get.context["rows"][0]["form"]["maximum"].value(), "40.00")
        self.assertEqual(get.context["rows"][0]["form"]["amount"].value(), "50.00")
        self.assertEqual(get.context["rows"][0]["form"]["partial"].value(), "complete")
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.scoring_rules["scope"], {"draft": self.resource.pk})
        self.assertIsNone(self.assessment.scoring_rules["businesses"][self.second]["weights"])
        self.assertEqual(self.assessment.reference_answers, self.answers)

    def test_invalid_and_incomplete_draft_saves_but_test_is_blocked_until_reset(self):
        url = self.route()
        self.assertRedirects(self.client.post(url, self.payload(amount="39", **{"row1-maximum": ""})), url)
        response = self.client.get(url)
        self.assertContains(response, "全局评分权重")
        self.assertContains(response, "YW-002 的业务满分")
        self.assertContains(response, "业务满分合计")
        test_url = self.route("scoring_test")
        self.assertContains(self.client.post(test_url, self.mock(1)), "全局评分权重", status_code=400)
        self.assertRedirects(self.client.post(url, self.payload(action="reset")), url)
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.scoring_rules, default_rules(self.content))
        self.assertContains(self.client.post(test_url, self.mock(2)), "50.00 / 100.00 分")

    def test_teacher_test_only_returns_scoring_result_without_persisting_attempt_or_rules(self):
        response = self.client.post(self.route("scoring_test"), self.mock())
        self.assertContains(response, "50.00 / 100.00 分")
        self.assertContains(response, "知识点解析")
        self.assertContains(response, "缺少必要会计分录")
        self.assertIn("管理费用增加", response.context["result"]["businesses"][0]["explanation"])
        self.assertFalse(PracticeAttempt.objects.exists())
        self.assertFalse(Publication.objects.exists())
        self.assertFalse(TaskEvent.objects.exists())
        self.resource.refresh_from_db()
        self.assessment.refresh_from_db()
        self.assertEqual(self.resource.revision, 0)
        self.assertEqual(self.assessment.scoring_rules, {})

    def test_overlapping_and_stale_teachers_forms_cannot_overwrite_or_preview(self):
        stale = self.payload()
        self.assertRedirects(self.client.post(self.route(), self.payload(**{
            "row0-maximum": "20", "row1-maximum": "80",
        })), self.route())
        self.assertContains(self.client.post(self.route(), stale), "草稿已更新或归档", status_code=409)
        self.assertContains(self.client.post(self.route("scoring_test"), self.mock()),
                            "草稿已经更新", status_code=409)
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.scoring_rules["businesses"][self.first]["maximum"], "20.00")

    def test_cross_teacher_students_csrf_and_used_resource_are_rejected(self):
        for user, status_code in ((self.other, 404), (self.student, 403)):
            self.client.force_login(user)
            for route in (self.route(), self.route("scoring_test")):
                self.assertEqual(self.client.get(route).status_code, status_code)
                self.assertEqual(self.client.post(route, self.payload()).status_code, status_code)
        checked = Client(enforce_csrf_checks=True)
        checked.force_login(self.teacher)
        self.assertEqual(checked.post(self.route(), self.payload()).status_code, 403)
        self.client.force_login(self.teacher)
        Case.objects.create(code="LOCKED", title="已冻结", instructions="", mode=Case.Mode.INDIVIDUAL,
                            resource=self.resource)
        self.assertEqual(self.client.get(self.route()).status_code, 404)
        self.assertEqual(self.client.post(self.route("scoring_test"), self.mock()).status_code, 404)

    def test_copy_rebinds_scoring_to_new_draft_and_keeps_source_unchanged(self):
        self.assertRedirects(self.client.post(self.route(), self.payload()), self.route())
        self.client.post(reverse("resources:copy", args=[self.resource.pk]))
        source = CaseAssessment.objects.get(pk=self.assessment.pk)
        duplicate = CaseResource.objects.filter(creator=self.teacher).exclude(pk=self.resource.pk).get()
        self.assertEqual(source.scoring_rules["scope"], {"draft": self.resource.pk})
        self.assertEqual(duplicate.draft_content.assessment.scoring_rules["scope"], {"draft": duplicate.pk})
        self.assertEqual(duplicate.draft_content.assessment.scoring_rules["businesses"], source.scoring_rules["businesses"])
        self.assertContains(self.client.get(self.route(resource=duplicate)), "配置通过校验")

    def test_version_contract_rejects_same_business_ids_with_wrong_snapshot_inputs(self):
        def version(version_number, answers):
            case = Case.objects.create(code="VERSION", version=version_number, title="版本区分", instructions="",
                                       mode=Case.Mode.INDIVIDUAL)
            content = CaseContent.objects.create(version=case, accounts=ACCOUNTS, transactions=self.content.transactions)
            rules = default_rules(content)
            CaseAssessment.objects.create(content=content, reference_answers=answers, scoring_rules=rules)
            return case, rules

        case_one, rules_one = version(1, self.answers)
        different_answers = {**self.answers, self.first: journal([("6602", "80.00", None), ("1002", None, "80.00")])}
        case_two, rules_two = version(2, different_answers)
        self.assertNotEqual(rules_one["scope"], rules_two["scope"])
        self.assertEqual(grade_case(case_one, self.answers, self.answers, rules_one)["score"], Decimal("100.00"))
        self.assertEqual(grade_case(case_two, different_answers, self.answers, rules_two)["score"], Decimal("80.00"))
        with self.assertRaisesRegex(InvalidScoringInput, "快照不一致"):
            grade_case(case_two, self.answers, self.answers, rules_two)
        with self.assertRaisesRegex(InvalidScoringInput, "快照不一致"):
            grade_case(case_two, different_answers, self.answers, rules_one)

    def test_existing_fixed_cases_and_a01_scoring_keep_original_results(self):
        a01 = Case.objects.get(code="A01", version=1)
        b01 = Case.objects.get(code="B01", version=1)
        self.assertIsNone(CaseContent.objects.filter(version=a01).first())
        self.assertIsNone(CaseContent.objects.filter(version=b01).first())
        payload = {
            code: {"debit_account": debit, "credit_account": credit, "debit_amount": amount, "memo": code}
            for code, debit, credit, amount in (
                ("A01-01", "6602", "1002", "600.00"),
                ("A01-02", "1002", "6001", "2000.00"),
                ("A01-03", "1001", "1002", "500.00"),
            )
        }
        opening = {"1002": "10000.00", "4001": "-10000.00"}
        self.assertEqual(grade_a01(payload, opening)["score"], 100)
        payload["A01-01"]["debit_amount"] = "500.00"
        self.assertEqual(grade_a01(payload, opening)["score"], 83)
        with self.assertRaisesRegex(InvalidScoringInput, "没有可评分的内容和答案快照"):
            grade_case(b01, {}, {}, {})
