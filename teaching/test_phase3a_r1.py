import json
from copy import deepcopy
from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .case_design import MAX_CASE_ENTRY_ROWS, MAX_ENTRY_ROWS, completeness_issues, entry_row_count
from .case_editor_forms import BusinessForm, EntryLineForm
from .dynamic_grading import InvalidScoringInput, allocate_scores, grade_content
from .models import Case, CaseAssessment, CaseContent, CaseResource
from .scoring_forms import GlobalScoringForm
from .scoring_rules import CRITERIA, criterion_maxima, default_rules, scoring_issues
from .services import TEACHER_GROUP
from .test_dynamic_grading import ACCOUNTS, EXPENSE, EXTRA, content_with, journal


class RoundingTests(SimpleTestCase):
    wrong_account = journal([("6602", "100.00", None), ("2202", None, "100.00")])
    wrong_amount = journal([("6602", "99.99", None), ("1002", None, "99.99")])

    def test_audit_wrong_account_no_longer_scores_three_cents(self):
        content = content_with("a", "b", "c")
        rules = default_rules(content)
        rules["total"] = "0.03"
        for row in rules["businesses"].values():
            row["maximum"] = "0.01"
        refs = dict.fromkeys(("a", "b", "c"), journal(EXPENSE))
        result = grade_content(content, refs, {**refs, "a": self.wrong_account}, rules)
        self.assertEqual(result["score"], Decimal("0.02"))
        self.assertFalse(result["correct"])
        self.assertIn("会计科目选择错误", result["details"][0]["reason"])
        self.assertEqual(result["details"][0]["maximum"], Decimal("0.00"))
        self.assertFalse(result["details"][0]["correct"])
        self.assertTrue(result["businesses"][0]["precision_notes"])
        self.assertEqual(grade_content(content, refs, refs, rules)["score"], Decimal("0.03"))

    def test_small_maxima_and_independent_weight_boundaries(self):
        content = content_with("a")
        for maximum in ("0.01", "0.02", "0.03", "0.05"):
            for weights in (("33.34","33.33","33.33"), ("50","49.99","0.01"), ("0.01","0","99.99")):
                with self.subTest(maximum=maximum, weights=weights):
                    rules = default_rules(content)
                    rules["total"] = maximum
                    rules["businesses"]["a"].update(maximum=maximum, weights=dict(zip(CRITERIA, weights)))
                    refs = {"a": journal(EXPENSE, EXTRA)}
                    wrong = {"a": journal([("6602", "99.99", None), ("1002", None, "99.99")], EXTRA)}
                    result = grade_content(content, refs, wrong, rules)
                    self.assertLess(result["score"], Decimal(maximum))
                    self.assertIn("金额填写错误", result["details"][2]["reason"])
                    self.assertEqual(sum(item["score"] for item in result["details"]), result["score"])
                    self.assertEqual(sum(item["maximum"] for item in result["details"]), Decimal(maximum))
                    self.assertEqual(grade_content(content, refs, refs, rules)["score"], Decimal(maximum))
                    self.assertEqual(grade_content(content, refs, wrong, rules), result)

    def test_only_zero_weight_error_can_keep_full_score_with_visible_reason(self):
        content = content_with("a")
        rules = default_rules(content)
        rules["weights"] = {"account":"50", "direction":"50", "amount":"0"}
        result = grade_content(content, {"a":journal(EXPENSE)}, {"a":self.wrong_amount}, rules)
        self.assertEqual(result["score"], Decimal("100.00"))
        self.assertFalse(result["correct"])
        self.assertFalse(result["details"][2]["correct"])
        self.assertIn("金额填写错误", result["details"][2]["reason"])

    def test_exact_awards_are_bounded_by_each_displayed_maximum(self):
        for cents in range(1, 51):
            maximum = Decimal(cents).scaleb(-2)
            for raw_weights in ((30,30,40), (34,33,33), (67,17,16), (0,1,99)):
                weights = dict(zip(CRITERIA, map(Decimal, raw_weights)))
                maxima = criterion_maxima(maximum, weights)
                for counts in ((5,5,5), (5,5,4), (5,4,0), (3,2,1), (0,0,0)):
                    matches = dict(zip(CRITERIA, counts))
                    earned, _ = allocate_scores(maximum, weights, maxima, matches, 5)
                    self.assertTrue(all(0 <= earned[key] <= maxima[key] for key in CRITERIA))
                    if any(weights[key] and matches[key] != 5 for key in CRITERIA):
                        self.assertLess(sum(earned.values()), maximum)
                    else:
                        self.assertEqual(earned, maxima)


class DecimalInputTests(SimpleTestCase):
    def make_form(self, value):
        return GlobalScoringForm({"total": value, "account": "30", "direction": "30", "amount": "40"})

    def test_scoring_editor_and_amount_fields_share_text_grammar(self):
        for text, expected in (("100", Decimal("100")), ("100.00", Decimal("100.00")),
                               (" 100.00 \t", Decimal("100.00")), ("", None), (" \t ", None),
                               (".01", Decimal("0.01")), ("999999999999.99", Decimal("999999999999.99"))):
            with self.subTest(text=text):
                form = self.make_form(text)
                self.assertTrue(form.is_valid(), form.errors)
                self.assertEqual(form.cleaned_data["total"], expected)
                line = EntryLineForm({"debit":text}, accounts=ACCOUNTS)
                self.assertTrue(line.is_valid(), line.errors)
                self.assertEqual(line.cleaned_data["debit"], expected)
                if expected:
                    business = BusinessForm({"number":"TEST", "amount":text})
                    self.assertTrue(business.is_valid(), business.errors)
                    self.assertEqual(business.cleaned_data["amount"], expected)
        for text in ("1e2", "-1", "+1", "100.001", "NaN", "Infinity", "1_000", "1,000", "1000000000000", "1."):
            with self.subTest(text=text):
                for form, field in ((self.make_form(text), "total"),
                                    (EntryLineForm({"debit":text}, accounts=ACCOUNTS), "debit")):
                    self.assertFalse(form.is_valid())
                    self.assertIn(field, form.errors)
        self.assertFalse(GlobalScoringForm({"account":"100.01"}).is_valid())


class PhaseR1ViewsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher = get_user_model().objects.create_user("phase-r1-owner")
        cls.teacher.groups.add(Group.objects.create(name=TEACHER_GROUP))
        cls.resource = CaseResource.objects.create(
            creator=cls.teacher, code="PHASE-R1", title="R1 验收", mode=Case.Mode.INDIVIDUAL,
        )
        cls.first, cls.second = str(uuid4()), str(uuid4())
        cls.content = CaseContent.objects.create(
            draft=cls.resource, accounts=ACCOUNTS,
            transactions=[{"id": cls.first, "number": "YW-001"}, {"id": cls.second, "number": "YW-002"}],
        )
        cls.assessment = CaseAssessment.objects.create(
            content=cls.content, reference_answers={cls.first: journal(EXPENSE), cls.second: journal(EXTRA)},
        )

    def setUp(self):
        self.client.force_login(self.teacher)

    def route(self, name, *args):
        return reverse("resources:" + name, args=[self.resource.pk, *args])

    def revision(self):
        self.resource.refresh_from_db()
        return self.resource.revision

    def business(self, action, key=None, **fields):
        route = self.route("editor_business", "businesses", key) if key else self.route("editor", "businesses")
        return self.client.post(route, {"revision":self.revision(), "action":action, **fields}, follow=True)

    def configuration(self, **values):
        return {
            "revision": self.revision(), "action": "save", "total":"100", "account":"30", "direction":"30",
            "amount":"40", "partial":"proportional", "row0-maximum":"40", "row1-maximum":"60",
            "row0-override":"on", "row0-account":"10", "row0-direction":"20", "row0-amount":"70",
            "row0-partial":"complete", **values,
        }

    def test_business_creates_and_copies_pending_rows_and_deletes_by_identifier(self):
        self.client.post(self.route("scoring"), self.configuration())
        self.assessment.refresh_from_db()
        original = deepcopy(self.assessment.scoring_rules)
        stale = self.configuration()
        self.assertContains(self.business("copy", self.first), "业务评分配置需要核对")
        self.content.refresh_from_db()
        self.assessment.refresh_from_db()
        copied = self.content.transactions[1]["id"]
        self.assertNotEqual(copied, self.first)
        self.assertEqual(self.assessment.scoring_rules["businesses"][copied],
                         {**original["businesses"][self.first], "maximum": None})
        self.assertIn(copied, self.assessment.reference_answers)
        self.assertEqual(self.client.post(self.route("scoring"), stale).status_code, 409)
        self.assertContains(self.business("save", number="NEW"), "业务评分配置需要核对")
        self.content.refresh_from_db()
        added = self.content.transactions[-1]["id"]
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.scoring_rules["businesses"][added],
                         {"maximum":None, "weights":None, "partial":None})
        self.assertContains(self.business("delete", copied), "业务评分配置需要核对")
        self.assertContains(self.business("delete", self.second), "业务评分配置需要核对")
        self.business("up", added)
        self.business("save", self.first, number="RENAMED")
        self.content.refresh_from_db()
        self.assessment.refresh_from_db()
        rules = self.assessment.scoring_rules
        self.assertEqual(list(rules["businesses"]), [added, self.first])
        self.assertEqual(rules["businesses"][self.first], original["businesses"][self.first])
        self.assertEqual(rules["total"], "100.00")
        self.assertNotIn(copied, self.assessment.reference_answers)
        self.assertNotIn(self.second, self.assessment.reference_answers)
        self.assertTrue(any("合计为 40.00" in message for _, message in scoring_issues(self.content, rules)))

    def test_unused_default_template_tracks_new_businesses_without_saving_configuration(self):
        self.assertContains(self.business("save", number="NEW"), "业务评分配置需要核对")
        self.content.refresh_from_db()
        response = self.client.get(self.route("scoring"))
        self.assertEqual([row["form"]["maximum"].value() for row in response.context["rows"]],
                         ["33.34","33.33","33.33"])
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.scoring_rules, {})

    def long_answer(self):
        codes = [str(3000 + i) for i in range(60)]
        self.content.accounts = [
            {**account, "kind":"asset", "normal_side":"debit"}
            for account in [*ACCOUNTS, *({"code":code, "name":code} for code in codes)]
        ]
        self.content.company = {
            "name":"验收企业", "industry":"教学", "scope":"会计", "background":"实训",
            "period_start":"2026-12-01", "period_end":"2026-12-31",
        }
        for row in self.content.transactions:
            row.update(date="2026-12-06", kind="payment", description="一笔复合业务", amount="60.00")
        self.content.source_documents = [{
            "id":str(uuid4()), "business_id":key, "kind":"bank",
            "fields":{"date":"2026-12-06", "number":"BANK-1", "payer":"甲", "payee":"乙", "purpose":"教学", "amount":"60.00"},
        } for key in (self.first, self.second)]
        self.content.save(update_fields=["accounts", "company", "transactions", "source_documents"])
        groups = [[*((code, "1.00", None) for code in codes[i:i+15]), ("1002", None, "15.00")]
                  for i in range(0, len(codes), 15)]
        answer = journal(*groups)
        for entry in answer["entries"]:
            entry.update(id=str(uuid4()), memo="复合分录")
        self.assessment.reference_answers = {key: deepcopy(answer) for key in (self.first, self.second)}
        self.assessment.save(update_fields=["reference_answers"])
        return [[business, code, "1.00", "", ""] for business in (self.first,self.second)
                for code in codes] + [[business, "1002", "", "60.00", ""] for business in (self.first,self.second)]

    def response_for_rows(self, rows, *, compact=True):
        data = {"revision":self.revision(), "lines-TOTAL_FORMS":len(rows), "lines-INITIAL_FORMS":2}
        if compact:
            data["lines-payload"] = json.dumps(rows)
        else:
            for i, row in enumerate(rows):
                for field, value in zip(("business","account","debit","credit","DELETE"), row):
                    data[f"lines-{i}-{field}"] = value
        return self.client.post(self.route("scoring_test"), data)

    def test_122_lines_work_and_capacity_boundary_rejects_overflow(self):
        rows = self.long_answer()
        self.assertEqual(len(rows), 122)
        self.assertEqual(entry_row_count(self.assessment.reference_answers), 128)
        self.assertEqual(completeness_issues(self.content, self.assessment.reference_answers), [])
        response = self.response_for_rows(rows, compact=False)
        self.assertContains(response, "100.00 / 100.00")
        self.assertEqual(response.context["line_limit"], 158)
        padding = [["", "", "", "", ""]] * 36
        self.assertContains(self.response_for_rows(rows + padding), "100.00 / 100.00")
        self.assertContains(self.response_for_rows(rows + padding + padding[:1]), "最多可提交 158 行", status_code=400)

    def test_compact_form_bypasses_field_count_only_and_runs_regular_validation(self):
        rows = self.long_answer()
        extra = [["", "", "", "", ""]] * 160
        for key in (self.first, self.second):
            answer = self.assessment.reference_answers[key]
            answer["entries"] += journal(*([EXPENSE] * 40))["entries"]
        self.assessment.save(update_fields=["reference_answers"])
        for key in (self.first, self.second):
            rows += [[key, "6602", "4000", "", ""], [key, "1002", "", "4000", ""]]
        response = self.response_for_rows(rows + extra)
        self.assertEqual(response.context["result"]["score"], Decimal("100.00"))
        rows[0][2] = "1e2"
        bad = self.response_for_rows(rows + extra)
        self.assertContains(bad, "请输入非负十进制数字")
        self.assertNotContains(bad, "测试结果")

    def test_compact_payload_rejects_mismatched_counts_and_invalid_structure(self):
        for payload in ("not json", "[]", "[1, 2]"):
            with self.subTest(payload=payload):
                response = self.client.post(self.route("scoring_test"), {
                    "revision":self.revision(), "lines-TOTAL_FORMS":2, "lines-INITIAL_FORMS":2,
                    "lines-payload":payload,
                })
                self.assertEqual(response.status_code, 400)
                self.assertEqual(len(response.context["lines"].forms), 2)

    def test_case_ceiling_is_enforced_by_completeness_and_engine(self):
        rules = default_rules(self.content)
        at_limit = {
            self.first: journal(*([EXPENSE] * (MAX_CASE_ENTRY_ROWS // 2 - 1))),
            self.second: journal(EXTRA),
        }
        self.assertEqual(entry_row_count(at_limit), MAX_CASE_ENTRY_ROWS)
        self.assertEqual(grade_content(self.content, at_limit, at_limit, rules)["score"], Decimal("100.00"))
        oversized = {self.first: journal(*([EXPENSE] * (MAX_CASE_ENTRY_ROWS // 2 + 1)))}
        self.assertTrue(any("最多可使用" in issue[-1] for issue in completeness_issues(self.content, {
            self.first: {"entries": [{**entry, "id": str(i)} for i, entry in enumerate(oversized[self.first]["entries"])]}
        })))
        with self.assertRaisesRegex(InvalidScoringInput, "最多可使用"):
            grade_content(self.content, self.assessment.reference_answers, oversized, rules)
        with self.assertRaisesRegex(InvalidScoringInput, "最多可使用"):
            grade_content(self.content, oversized, {}, rules)
        too_long_entry = {**self.assessment.reference_answers,
                          self.first: journal(EXPENSE * (MAX_ENTRY_ROWS // 2 + 1))}
        with self.assertRaisesRegex(InvalidScoringInput, "每笔标准分录"):
            grade_content(self.content, too_long_entry, {}, rules)

    def test_invalid_decimal_post_does_not_save_and_spaced_value_is_normalized(self):
        bad = self.client.post(self.route("scoring"), self.configuration(total="1e2"))
        self.assertContains(bad, "请输入非负十进制数字")
        self.assertEqual(self.revision(), 0)
        self.assertEqual(self.client.post(self.route("scoring"), self.configuration(total=" 100.00 \t")).status_code, 302)
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.scoring_rules["total"], "100.00")
