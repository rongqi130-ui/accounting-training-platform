import json
from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from .dynamic_grading import InvalidScoringInput, grade_content
from .models import Case, CaseAssessment, CaseContent, CaseResource
from .scoring_forms import MOCK_ANSWER_FIELDS, MOCK_FIELD_LIMIT
from .scoring_rules import default_rules
from .services import TEACHER_GROUP
from .test_dynamic_grading import ACCOUNTS, journal


class ScoringTestSubmissionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher = get_user_model().objects.create_user("r2-owner")
        cls.teacher.groups.add(Group.objects.create(name=TEACHER_GROUP))
        cls.resource = CaseResource.objects.create(
            creator=cls.teacher, code="R2-SCORE", title="专项评分", mode=Case.Mode.INDIVIDUAL,
        )
        cls.keys = [str(uuid4()), str(uuid4())]
        cls.content = CaseContent.objects.create(
            draft=cls.resource, accounts=ACCOUNTS[:2],
            transactions=[{"id": key, "number": f"YW-{i}"} for i, key in enumerate(cls.keys, 1)],
        )
        cls.assessment = CaseAssessment.objects.create(content=cls.content)
        cls.url = reverse("resources:scoring_test", args=[cls.resource.pk])

    def setUp(self):
        self.client.force_login(self.teacher)

    def answers(self, reference_count=300, submitted_count=286):
        pairs = reference_count // 4
        total = pairs * 2
        refs = {key: journal(*([[
            ("1001", "2.00", None), ("1002", None, "2.00"),
        ]] * pairs)) for key in self.keys}
        self.assessment.reference_answers = refs
        self.assessment.save(update_fields=["reference_answers"])
        debit_count = submitted_count // 2 - 1
        rows = []
        for key in self.keys:
            rows.extend([[key, "1001", "1.00", "", ""] for _ in range(debit_count - 1)])
            rows.extend([
                [key, "1001", f"{total - debit_count + 1}.00", "", ""],
                [key, "1002", "", f"{total}.00", ""],
            ])
        return rows

    def submit(self, rows, *, compact=True, **extra):
        data = {"revision": 0, "lines-TOTAL_FORMS": len(rows), "lines-INITIAL_FORMS": 2}
        if compact:
            data["lines-payload"] = json.dumps(rows)
        else:
            data.update({
                f"lines-{index}-{field}": value for index, row in enumerate(rows)
                for field, value in zip(MOCK_ANSWER_FIELDS, row, strict=True)
            })
        return self.client.post(self.url, {**data, **extra})

    def assert_capacity(self, response, count, limit):
        self.assertEqual(response.context["line_limit"], limit)
        lines = response.context["lines"]
        self.assertEqual(len(lines.forms), count)
        self.assertEqual(int(lines.management_form["MAX_NUM_FORMS"].value()), limit)
        self.assertContains(response, f'data-line-limit="{limit}"', status_code=response.status_code)
        self.assertContains(response, f"已添加 {count} / {limit} 行", status_code=response.status_code)

    def test_initial_and_compact_success_restore_server_capacity(self):
        rows = self.answers()
        self.assert_capacity(self.client.get(self.url), 2, 330)
        response = self.submit(rows, **{"lines-MAX_NUM_FORMS": 1})
        self.assertContains(response, "100.00 / 100.00")
        self.assert_capacity(response, 286, 330)

    def test_compact_field_error_preserves_all_rows_businesses_and_raw_amount(self):
        rows = self.answers()
        original_amount = rows[166][2]
        rows[166][2] = "1e2"
        response = self.submit(rows)
        self.assert_capacity(response, 286, 330)
        self.assertNotIn("result", response.context)
        fields = response.context["lines"].forms
        self.assertIn("debit", fields[166].errors)
        for index in (0, 166, 285):
            self.assertEqual([fields[index][name].value() or "" for name in MOCK_ANSWER_FIELDS[:4]], rows[index][:4])
        self.assertContains(response, 'id="id_lines-166-debit_error"')
        self.assertContains(response, '<span data-line-number>167</span>')
        rows[166][2] = original_amount
        self.assertContains(self.submit(rows), "100.00 / 100.00")

    def test_input_formats_and_amount_length_match_on_both_paths(self):
        rows = self.answers(128, 122)
        for amount in (" \t1.00\t ", " " * (MOCK_FIELD_LIMIT - 4) + "1.00", "1.001", "1_00", "\u00a01.00",
                       " " * 128 + "1.00"):
            rows[0][2] = amount
            with self.subTest(amount=repr(amount)):
                regular = self.submit(rows, compact=False)
                compact = self.submit(rows)
                self.assertEqual(regular.status_code, compact.status_code)
                self.assert_capacity(regular, 122, 158)
                self.assert_capacity(compact, 122, 158)
                self.assertEqual(regular.context.get("result"), compact.context.get("result"))
                if amount in (" \t1.00\t ", " " * (MOCK_FIELD_LIMIT - 4) + "1.00"):
                    self.assertEqual(regular.context["result"]["score"], Decimal("100.00"))
                else:
                    self.assertNotIn("result", regular.context)
                    self.assertEqual(regular.context["lines"].forms[0].errors, compact.context["lines"].forms[0].errors)
                    self.assertEqual(compact.context["lines"].forms[0]["debit"].value(), amount)
        self.assertContains(compact, "原始输入最多 128 个字符")

    def test_compact_128_leading_spaces_retains_long_form(self):
        rows = self.answers()
        rows[0][2] = " " * 128 + "1.00"
        response = self.submit(rows)
        self.assert_capacity(response, 286, 330)
        self.assertContains(response, "原始输入最多 128 个字符")
        self.assertEqual(response.context["lines"].forms[0]["debit"].value(), rows[0][2])
        self.assertEqual(response.context["lines"].forms[-1]["business"].value(), rows[-1][0])

    def test_full_capacity_one_removed_row_then_replacement(self):
        rows = self.answers()
        padding = [["", "", "", "", ""]] * 44
        full = rows + padding
        self.assert_capacity(self.submit(full), 330, 330)
        self.assertContains(self.submit(full + padding[:1]), "最多可提交 330 行", status_code=400)
        removed = self.submit(rows + padding[:-1])
        self.assert_capacity(removed, 329, 330)
        self.assertContains(self.submit(full), "100.00 / 100.00")

    def test_1500_rows_allowed_and_1501_rejected_by_http_and_engine(self):
        rows = self.answers(1500, 1500)
        response = self.submit(rows)
        self.assert_capacity(response, 1500, 1500)
        self.assertContains(response, "100.00 / 100.00")
        extra = [self.keys[0], "1001", "1.00", "", ""]
        self.assertContains(self.submit(rows + [extra]), "最多可提交 1500 行", status_code=400)
        refs = self.assessment.reference_answers
        submitted = {
            key: journal([(code, debit or None, credit or None) for business, code, debit, credit, _ in rows
                          if business == key]) for key in self.keys
        }
        rules = default_rules(self.content)
        self.assertEqual(grade_content(self.content, refs, submitted, rules)["score"], Decimal("100.00"))
        submitted[self.keys[0]]["entries"][0]["lines"].append({"account": "1001", "debit": "1.00"})
        with self.assertRaisesRegex(InvalidScoringInput, "最多可使用.*1500"):
            grade_content(self.content, refs, submitted, rules)

    def test_compact_request_envelope_remains_bounded(self):
        rows = self.answers()
        rows[0][2] = " " * 200000
        response = self.submit(rows)
        self.assertContains(response, "测试分录数据超出大小限制", status_code=400)
        self.assert_capacity(response, 2, 330)
