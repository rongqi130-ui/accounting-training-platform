from copy import deepcopy
from decimal import Decimal

from django.test import SimpleTestCase

from .dynamic_grading import InvalidScoringInput, grade_content
from .models import CaseContent
from .scoring_rules import default_rules, scoring_issues


ACCOUNTS = [
    {"code": code, "name": name} for code, name in (
        ("1001", "库存现金"), ("1002", "银行存款"), ("1122", "应收账款"),
        ("2202", "应付账款"), ("6001", "主营业务收入"), ("6602", "管理费用"),
    )
]
EXPENSE = [("6602", "100.00", None), ("1002", None, "100.00")]
RECEIPT = [("1001", "50.00", None), ("6001", None, "50.00")]
EXTRA = [("1122", "1.00", None), ("2202", None, "1.00")]


def journal(*groups, explanation="管理费用增加并通过银行支付。"):
    return {
        "entries": [{"lines": [{"account": code, "debit": debit, "credit": credit}
                              for code, debit, credit in group]} for group in groups],
        "explanation": explanation,
    }


def content_with(*keys):
    return CaseContent(draft_id=7, accounts=ACCOUNTS, transactions=[
        {"id": key, "number": f"YW-{index:03d}"} for index, key in enumerate(keys, 1)
    ])


class DynamicGradingTests(SimpleTestCase):
    def setUp(self):
        self.content = content_with("one")
        self.rules = default_rules(self.content)
        self.reference = {"one": journal(EXPENSE)}

    def grade(self, answer, rules=None):
        return grade_content(self.content, self.reference, {"one": answer}, rules or self.rules)

    def assert_scores(self, result, total, *scores):
        self.assertEqual(result["score"], Decimal(total))
        if scores:
            self.assertEqual([item["score"] for item in result["details"]], list(map(Decimal, scores)))
        for item in result["details"]:
            self.assertLessEqual(Decimal("0.00"), item["score"])
            self.assertLessEqual(item["score"], item["maximum"])

    def test_default_configuration_decimal_allocation_and_scope(self):
        content = content_with("a", "b", "c")
        rules = default_rules(content)
        self.assertEqual(rules["scope"], {"draft": 7})
        self.assertEqual(rules["total"], "100.00")
        self.assertEqual(list(rules["weights"].values()), ["30.00", "30.00", "40.00"])
        self.assertEqual([row["maximum"] for row in rules["businesses"].values()], ["33.34", "33.33", "33.33"])
        self.assertEqual(scoring_issues(content, rules), [])

    def test_invalid_totals_weights_and_businesses_block_grading(self):
        rules = deepcopy(self.rules)
        rules["weights"]["amount"] = "35"
        rules["businesses"]["one"] = {
            "maximum": "90", "weights": {"account": "40", "direction": "40", "amount": "40"}, "partial": None,
        }
        messages = [text for _, text in scoring_issues(self.content, rules)]
        for fragment in ("全局评分权重", "独立权重", "业务满分合计"):
            self.assertTrue(any(fragment in text for text in messages))
        with self.assertRaises(InvalidScoringInput):
            self.grade(journal(EXPENSE), rules)
        del rules["businesses"]["one"]
        rules["businesses"]["foreign"] = {"maximum": "100.00"}
        self.assertTrue(any("缺少业务评分配置" in text for _, text in scoring_issues(self.content, rules)))

    def test_perfect_answer_has_legacy_detail_keys_and_teaching_explanation(self):
        result = self.grade(journal(EXPENSE))
        self.assert_scores(result, "100.00", "30.00", "30.00", "40.00")
        item = result["details"][0]
        self.assertEqual(item["business"], "YW-001")
        self.assertEqual(item["student"], item["reference"])
        self.assertFalse(item["reason"])
        self.assertIn("管理费用增加", item["explanation"])

    def test_valid_amount_error_keeps_account_and_direction_points(self):
        result = self.grade(journal([("6602", "80.00", None), ("1002", None, "80.00")]))
        self.assert_scores(result, "60.00", "30.00", "30.00", "0.00")
        self.assertIn("金额填写错误", result["details"][2]["reason"])
        self.assertIn("应为 100.00 元，填写 80.00 元", result["details"][2]["reason"])

    def test_reversed_sides_keep_only_account_credit(self):
        result = self.grade(journal([("6602", None, "100.00"), ("1002", "100.00", None)]))
        self.assert_scores(result, "30.00", "30.00", "0.00", "0.00")
        self.assertIn("借贷方向错误", result["details"][1]["reason"])
        self.assertIn("借贷方向错误的金额不计分", result["details"][2]["reason"])

    def test_one_wrong_but_valid_account_does_not_earn_direction_or_amount_credit(self):
        result = self.grade(journal([("6602", "100.00", None), ("2202", None, "100.00")]))
        self.assert_scores(result, "50.00", "15.00", "15.00", "20.00")
        self.assertIn("会计科目选择错误", result["details"][0]["reason"])
        self.assertIn("缺少必要会计分录", result["details"][0]["reason"])
        self.assertIn("存在多余会计分录", result["details"][0]["reason"])

    def test_reordering_and_memo_changes_do_not_change_the_result(self):
        self.reference = {"one": journal(EXPENSE, RECEIPT)}
        answer = journal(EXPENSE, RECEIPT)
        reversed_book = journal(RECEIPT[::-1], EXPENSE[::-1])
        reversed_book["entries"][0]["memo"] = "不同的摘要"
        self.assertEqual(self.grade(answer), self.grade(reversed_book))

    def test_split_and_merged_same_direction_are_exact_equivalents(self):
        split = journal(
            [("6602", "30.03", None), ("1002", None, "30.03")],
            [("1002", None, "69.97"), ("6602", "69.97", None)],
        )
        merged = journal(EXPENSE)
        self.assertEqual(self.grade(split), self.grade(merged))
        self.reference = {"one": split}
        self.assert_scores(self.grade(merged), "100.00")

    def test_missing_extra_and_blank_answers_are_explained(self):
        self.reference = {"one": journal(EXPENSE, RECEIPT)}
        missing = self.grade(journal(EXPENSE))
        self.assert_scores(missing, "50.00")
        self.assertIn("缺少必要会计分录", missing["details"][0]["reason"])
        extra = self.grade(journal(EXPENSE, RECEIPT, EXTRA))
        self.assert_scores(extra, "66.67", "20.00", "20.00", "26.67")
        self.assertIn("存在多余会计分录", extra["details"][0]["reason"])
        blank = self.grade(journal())
        self.assert_scores(blank, "0.00")
        self.assertEqual(blank["details"][0]["student"], "未作答")
        self.assertIn("缺少必要会计分录", blank["details"][0]["reason"])

    def test_duplicate_full_entry_is_aggregated_and_does_not_score_amount_twice(self):
        result = self.grade(journal(EXPENSE, EXPENSE))
        self.assert_scores(result, "60.00", "30.00", "30.00", "0.00")
        self.assertIn("填写 200.00 元", result["details"][2]["reason"])

    def test_one_student_account_bucket_cannot_match_both_reference_directions(self):
        entry = [("1001", "100.00", None), ("1002", None, "100.00")]
        other = [("6602", "50.00", None), ("1001", None, "50.00")]
        self.reference = {"one": journal(entry, other)}
        result = self.grade(journal(entry))
        self.assert_scores(result, "50.00", "15.00", "15.00", "20.00")
        self.assertIn("1001 库存现金（贷方）", result["details"][0]["reason"])
        self.assertNotIn("借贷方向错误", result["details"][1]["reason"])

    def test_opposite_sides_are_never_netted(self):
        self.reference = {"one": journal(EXPENSE)}
        reversed_cash = [("1002", "20.00", None), ("1001", None, "20.00")]
        cash_to_bank = [("1001", "20.00", None), ("1002", None, "20.00")]
        result = self.grade(journal(EXPENSE, reversed_cash, cash_to_bank))
        self.assertLess(result["score"], Decimal("60.00"))
        self.assertIn("存在多余会计分录", result["details"][0]["reason"])

    def test_illegal_rows_and_unbalanced_entries_receive_clear_validation_and_zero_score(self):
        for rows, message in (
            ([("6602", "100", None), ("1002", None, "90")], "借贷不平衡"),
            ([("6602", "-1", None), ("1002", None, "100")], "非法金额"),
            ([("6602", "1.001", None), ("1002", None, "100")], "非法金额"),
            ([("6602", 100.0, None), ("1002", None, "100")], "非法金额"),
            ([("6602", "100", "100"), ("1002", None, "100")], "须且仅须"),
            ([("UNKNOWN", "100", None), ("1002", None, "100")], "会计科目无效"),
        ):
            with self.subTest(rows=rows):
                result = self.grade(journal(rows))
                self.assert_scores(result, "0.00")
                self.assertIn(message, result["businesses"][0]["validation"][0])
                self.assertIn(message, result["details"][0]["reason"])

    def test_independent_weight_and_complete_only_mode(self):
        rules = deepcopy(self.rules)
        rules["businesses"]["one"]["weights"] = {"account": "20.00", "direction": "30.00", "amount": "50.00"}
        wrong = journal([("6602", "99.00", None), ("1002", None, "99.00")])
        self.assert_scores(self.grade(wrong, rules), "50.00", "20.00", "30.00", "0.00")
        rules["businesses"]["one"]["partial"] = "complete"
        result = self.grade(wrong, rules)
        self.assert_scores(result, "0.00")
        self.assertIn("整笔正确才给分", result["details"][0]["reason"])
        self.assert_scores(self.grade(journal(EXPENSE), rules), "100.00")

    def test_scores_are_stable_and_rounded_totals_equal_the_sum_of_all_details(self):
        content = content_with("a", "b", "c")
        refs = {key: journal(EXPENSE) for key in ("a", "b", "c")}
        submitted = {"a": journal(EXPENSE), "b": journal(RECEIPT)}
        rules = default_rules(content)
        result = grade_content(content, refs, submitted, rules)
        self.assertEqual(result, grade_content(content, refs, submitted, rules))
        self.assert_scores(result, "33.34")
        self.assertEqual(result["score"], sum(item["score"] for item in result["details"]))
        self.assertEqual(result["maximum"], sum(item["maximum"] for item in result["details"]))
        for row in result["businesses"]:
            self.assertEqual(row["score"], sum(item["score"] for item in row["details"]))
            self.assertEqual(row["maximum"], sum(item["maximum"] for item in row["details"]))
        self.assertEqual(result["details"][2]["maximum"], Decimal("13.34"))

    def test_invalid_reference_and_foreign_business_inputs_fail_closed(self):
        invalid = {"one": journal([("6602", "100.01", None), ("1002", None, "100.00")])}
        with self.assertRaisesRegex(InvalidScoringInput, "标准答案.*不平衡"):
            grade_content(self.content, invalid, {}, self.rules)
        with self.assertRaisesRegex(InvalidScoringInput, "不属于当前案例"):
            grade_content(self.content, self.reference, {"foreign": journal(EXPENSE)}, self.rules)
