"""Independent B5 checks. Book fixtures in this module are synthetic."""

from collections import Counter
from dataclasses import replace
from datetime import date
from unittest.mock import patch
from uuid import uuid4

from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext

from .dynamic_ledgers import load_report_state
from .dynamic_vouchers import create_voucher
from .reports.closing import analyze_closing
from .reports.income_statement import calculate_income_statement
from .reports.period_rules import annual_column_flags
from .test_accounting_books import source_case, teacher
from .test_dynamic_vouchers import new_book, payload_for
from .test_report_closing import CHART, account, bill, state


EXPECTED_ITEMS = (
    "IS_OPERATING_REVENUE", "IS_OPERATING_COST", "IS_TAXES_AND_SURCHARGES",
    "IS_SELLING_EXPENSES", "IS_ADMIN_EXPENSES", "IS_FINANCE_EXPENSES",
    "IS_INTEREST_EXPENSE", "IS_ASSET_IMPAIRMENT_LOSS", "IS_OPERATING_PROFIT",
    "IS_NON_OPERATING_INCOME", "IS_NON_OPERATING_EXPENSE", "IS_PROFIT_BEFORE_TAX",
    "IS_INCOME_TAX_EXPENSE", "IS_NET_PROFIT",
)
NET = "IS_NET_PROFIT"
INTEREST = "IS_INTEREST_EXPENSE"
IMPAIRMENT = "IS_ASSET_IMPAIRMENT_LOSS"
FINANCE = "IS_FINANCE_EXPENSES"

SYNTHETIC_CHART = {
    **CHART,
    "6301": account("6301", "income", "credit"),
    "6403": account("6403", "expense", "debit"),
    "6603": account("6603", "expense", "debit"),
    "6701": account("6701", "expense", "debit"),
    "6711": account("6711", "expense", "debit"),
}


def book(*vouchers, chart=None, opening=None, complete_opening=True, cumulative=True,
         start="2026-01-01", end="2026-01-31"):
    chart = SYNTHETIC_CHART if chart is None else chart
    balances = {code: 0 for code in chart} if complete_opening else {}
    balances.update(opening or {})
    delta = Counter()
    for voucher in vouchers:
        for line in voucher["lines"]:
            delta[line["account_code"]] += line["debit_cents"] - line["credit_cents"]
    base = state(*vouchers, chart=chart, opening=balances)
    direct = {code: {**row, "closing_net": row["opening_net"] + delta[code]}
              for code, row in base.direct.items()}
    flags = annual_column_flags(date.fromisoformat(start), date.fromisoformat(end),
                                opening_complete=complete_opening, activity_complete=cumulative)
    return replace(base, period={"start": start, "end": end}, direct=direct, flags=flags)


def activity(number, code, cents):
    return bill(number, (code, cents), ("1002", -cents))


def p_values(report):
    return {item.id: item.period_cents for item in report.items}


def y_values(report):
    return {item.id: item.ytd_cents for item in report.items}


class IncomeStatementTests(SimpleTestCase):
    def test_canonical_items_formulas_and_signs(self):
        vouchers = [activity(str(i), code, amount) for i, (code, amount) in enumerate((
            ("6001", -10000), ("6401", 2300), ("6403", 150), ("6601", 700), ("6602", 560),
            ("6603", 190), ("6301", -900), ("6711", 420), ("6801", 510),
        ))]
        result = calculate_income_statement(book(*vouchers))
        self.assertEqual(tuple(item.id for item in result.items), EXPECTED_ITEMS)
        expected = (10000, 2300, 150, 700, 560, 190, None, 0, 6100, 900, 420, 6580, 510, 6070)
        self.assertEqual(tuple(p_values(result).values()), expected)
        self.assertEqual(tuple(y_values(result).values()), expected)
        self.assertFalse(result.blocked)
        self.assertEqual(result.state_digest, "fixture-state")
        self.assertEqual(result.v12.status, "passed")

    def test_formulas_are_taken_from_the_template(self):
        snapshot = book(activity("sale", "6001", -100), activity("tax", "6801", 20))
        calculations = list(snapshot.template.calculations)
        altered = calculations[-1]
        calculations[-1] = {
            **altered, "terms": ({**altered["terms"][0]}, {**altered["terms"][1], "sign": 1}),
        }
        test_template = replace(snapshot.template, calculations=tuple(calculations))
        # Remove the synthetic opening evidence to isolate formula dispatch from V12.
        fixture = replace(snapshot, template=test_template, opening={})
        self.assertEqual(p_values(calculate_income_statement(fixture))[NET], 120)

    def test_closing_partial_batches_and_full_reversal_redo_preserve_all_statement_amounts(self):
        revenue = activity("sale", "6001", -10000)
        cost = activity("cost", "6401", 3000)
        part = bill("part", ("6001", 2000), ("4103", -2000))
        part_two = bill("part2", ("6001", 3000), ("4103", -3000))
        part_three = bill("part3", ("6001", 5000), ("4103", -5000))
        full_cost = bill("cost-close", ("4103", 3000), ("6401", -3000))
        reversal = bill("reverse", ("4103", 10000), ("6001", -10000))
        redraw = bill("redo", ("6001", 10000), ("4103", -10000))
        before = calculate_income_statement(book(revenue, cost))
        for additions in ((part,), (part, part_two, part_three, full_cost),
                          (part, part_two, part_three, full_cost, reversal, redraw)):
            with self.subTest(batch=len(additions)):
                after = calculate_income_statement(book(revenue, cost, *additions))
                self.assertEqual(p_values(before), p_values(after))
                self.assertEqual(y_values(before), y_values(after))
                self.assertEqual(after.v12.status, "passed")

    def test_returns_expense_reversals_and_pure_income_expense_adjustments(self):
        snapshot = book(activity("sale", "6001", -30000), activity("return", "6001", 2000),
                        activity("expense", "6602", 5000), activity("expense-reversal", "6602", -500),
                        bill("expense-adjustment", ("6601", 900), ("6602", -900)))
        amounts = p_values(calculate_income_statement(snapshot))
        self.assertEqual([amounts[k] for k in ("IS_OPERATING_REVENUE", "IS_ADMIN_EXPENSES",
                                               "IS_SELLING_EXPENSES", NET)], [28000, 3600, 900, 23500])

    def test_all_zero_and_real_zero_are_not_unavailable(self):
        result = calculate_income_statement(book(cumulative=False))
        self.assertFalse(result.blocked)
        self.assertEqual(result.v12.status, "passed")
        self.assertIsNone(p_values(result)[INTEREST])
        self.assertTrue(all(value == 0 for key, value in p_values(result).items() if key != INTEREST))
        self.assertTrue(all(value is None for value in y_values(result).values()))

    def test_interest_available_may_exceed_finance_expense_and_does_not_join_formula(self):
        chart = {**SYNTHETIC_CHART,
                 "6603.1": {**account("6603.1", "expense", "debit", "6603"), "name": "利息费用"},
                 "6603.2": {**account("6603.2", "expense", "debit", "6603"), "name": "利息收入"}}
        result = calculate_income_statement(book(activity("interest", "6603.1", 200),
                                                 activity("refund", "6603.2", -140), chart=chart))
        self.assertEqual(p_values(result)[INTEREST], 200)
        self.assertEqual(p_values(result)[FINANCE], 60)
        self.assertEqual(p_values(result)[NET], -60)
        self.assertEqual(result.v12.status, "passed")

    def test_interest_missing_no_activity_net_zero_negative_and_ambiguous(self):
        main = {**SYNTHETIC_CHART,
                "6603.1": {**account("6603.1", "expense", "debit", "6603"), "name": "利息费用"}}
        ambiguous = {**main,
                     "6603.2": {**account("6603.2", "expense", "debit", "6603"), "name": "利息费用"}}
        scenarios = [
            (book(), None, "interest_detail_missing"),
            (book(chart=main), None, "interest_no_business_activity"),
            (book(activity("negative", "6603.1", -20), chart=main), None, "interest_negative"),
            (book(activity("interest", "6603.1", 10), chart=ambiguous), None, "ambiguous_subset"),
            (book(activity("interest", "6603.1", 10), activity("undo", "6603.1", -10), chart=main), 0, None),
        ]
        for snapshot, expected, reason in scenarios:
            with self.subTest(reason=reason):
                result = calculate_income_statement(snapshot)
                self.assertFalse(result.blocked)
                self.assertEqual(p_values(result)[INTEREST], expected)
                self.assertIsNotNone(p_values(result)[NET])
                issues = [entry for entry in result.diagnostics if entry.code == "C17"]
                if reason:
                    self.assertIn(reason, {entry.reason for entry in issues})
                    self.assertTrue(all(entry.owner in {"teacher", "system"} for entry in issues))
                else:
                    self.assertEqual(issues, [])

    def test_impairment_sign_with_synthetic_enabled_template_and_default_disabled_behavior(self):
        default = calculate_income_statement(book())
        self.assertEqual(p_values(default)[IMPAIRMENT], 0)
        for amount in (140, -140):
            with self.subTest(amount=amount):
                snapshot = book(activity("impair", "6701", amount))
                disabled = calculate_income_statement(snapshot)
                self.assertTrue(disabled.blocked)
                self.assertIn("impairment_disabled_with_net_activity", {d.reason for d in disabled.diagnostics})
                # K0@1.2.0 production parsing freezes both switches off. This
                # in-memory fixture tests the signed rule without changing K0.
                options = {**snapshot.template.options,
                           "switches": {"bad_debt_allowance": True, "inventory_write_down": False}}
                fixture = replace(snapshot, template=replace(snapshot.template, options=options))
                enabled = calculate_income_statement(fixture)
                self.assertEqual(p_values(enabled)[IMPAIRMENT], -amount)
                self.assertEqual(p_values(enabled)[NET], -amount)
                self.assertEqual(enabled.v12.status, "passed")

    def test_v12_includes_positive_and_reverse_t_from_b3(self):
        ordinary = activity("sale", "6001", -1000)
        close = bill("close", ("6001", 1000), ("4103", -1000))
        transfer = bill("transfer", ("4103", 500), ("4104", -500))
        reverse = bill("reverse", ("4104", 120), ("4103", -120))
        for t2, expected_t in (((transfer,), 500), ((transfer, reverse), 380), ((reverse,), -120)):
            with self.subTest(expected_t=expected_t):
                snapshot = book(ordinary, close, *t2)
                result = calculate_income_statement(snapshot)
                self.assertEqual(p_values(result)[NET], 1000)
                self.assertEqual(result.v12.status, "passed")
                self.assertEqual(result.v12.transfer_net_cents, expected_t)
                self.assertEqual(result.v12.difference_cents, 0)

    def test_v12_not_applicable_when_opening_is_sparse_or_carry_in_origin_unverified(self):
        sale = activity("sale", "6001", -100)
        for snapshot, reason in (
            (book(sale, complete_opening=False), "opening_incomplete"),
            (book(sale, opening={"4103": -50, "1002": 50}), "current_profit_opening_origin_unverified"),
        ):
            with self.subTest(reason=reason):
                result = calculate_income_statement(snapshot)
                self.assertEqual(result.v12.status, "not_applicable")
                self.assertIn(reason, result.v12.reasons)
                self.assertEqual(p_values(result)[NET], 100)
                self.assertFalse(result.blocked)

    def test_v12_does_not_substitute_zero_for_unavailable_t(self):
        snapshot = book(activity("sale", "6001", -100))
        incomplete = replace(analyze_closing(snapshot), transfer_net_cents=None)
        with patch("teaching.reports.income_statement.analyze_closing", return_value=incomplete) as analysis:
            result = calculate_income_statement(snapshot)
        analysis.assert_called_once_with(snapshot)
        self.assertFalse(result.blocked)
        self.assertEqual(result.v12.status, "not_applicable")
        self.assertIn("closing_transfer_unavailable", result.v12.reasons)
        self.assertIsNone(result.v12.transfer_net_cents)
        self.assertIsNone(result.v12.difference_cents)

    def test_unexplained_v12_difference_blocks_all_report_amounts(self):
        snapshot = book(activity("sale", "6001", -100))
        # Inject a one-cent reconciliation fault while keeping all period
        # business movements and overall closing debit/credit balance intact.
        wrong_direct = {**snapshot.direct, "6001": {**snapshot.direct["6001"], "closing_net": -99},
                        "1002": {**snapshot.direct["1002"], "closing_net": 99}}
        result = calculate_income_statement(replace(snapshot, direct=wrong_direct))
        self.assertEqual(result.v12.status, "failed")
        self.assertEqual(result.v12.difference_cents, 1)
        self.assertTrue(result.blocked)
        self.assertTrue(all(item.period_cents is None and item.ytd_cents is None for item in result.items))
        self.assertIn(("C12", "system"), {(entry.code, entry.owner) for entry in result.diagnostics})

    def test_unmapped_profit_loss_is_detected_even_if_later_closed_or_gross_nets_to_zero(self):
        chart = {**SYNTHETIC_CHART, "6999": account("6999", "income", "credit")}
        sale = activity("other", "6999", -100)
        close = bill("close", ("6999", 100), ("4103", -100))
        undo = activity("undo", "6999", 100)
        for extra in (close, undo):
            with self.subTest(extra=extra["number"]):
                result = calculate_income_statement(book(sale, extra, chart=chart))
                self.assertTrue(result.blocked)
                self.assertTrue(all(value is None for value in p_values(result).values()))
                self.assertIn(("C03", "teacher", "6999"),
                              {(entry.code, entry.owner, entry.account_code) for entry in result.diagnostics})

    def test_other_income_cannot_enter_non_operating_income_via_hierarchy(self):
        chart = {**SYNTHETIC_CHART, "6117": account("6117", "income", "credit", "6301")}
        result = calculate_income_statement(book(activity("subsidy", "6117", -1000), chart=chart))
        self.assertTrue(result.blocked)
        self.assertIsNone(p_values(result)["IS_NON_OPERATING_INCOME"])
        self.assertIn("other_income_unsupported", {entry.reason for entry in result.diagnostics})

    def test_unsupported_cost_account_entering_an_income_scope_blocks_only_with_activity(self):
        chart = {**SYNTHETIC_CHART, "5301": account("5301", "expense", "debit", "6602")}
        self.assertFalse(calculate_income_statement(book(chart=chart)).blocked)
        result = calculate_income_statement(book(activity("capitalized-rd", "5301", 100), chart=chart))
        self.assertTrue(result.blocked)
        self.assertIn("unsupported_profit_loss_account", {entry.reason for entry in result.diagnostics})

    def test_public_mapping_cross_project_overlap_blocks_without_counting_twice(self):
        chart = {**SYNTHETIC_CHART, "6301": account("6301", "income", "credit", "6001")}
        result = calculate_income_statement(book(activity("overlap", "6301", -100), chart=chart))
        self.assertTrue(result.blocked)
        self.assertIn(("C04", "overlapping_scopes", "teacher"),
                      {(entry.code, entry.reason, entry.owner) for entry in result.diagnostics})

    def test_t3_and_t1_amount_errors_keep_all_statement_values_unavailable(self):
        entries = (
            bill("mixed", ("4103", 100), ("6001", 100), ("2221", -200)),
            bill("overshoot", ("6001", 110), ("4103", -110)),
        )
        for closing_entry in entries:
            with self.subTest(closing_entry=closing_entry["number"]):
                result = calculate_income_statement(book(activity("sale", "6001", -100), closing_entry))
                self.assertTrue(result.blocked)
                self.assertTrue(all(item.period_cents is None and item.ytd_cents is None for item in result.items))
                self.assertEqual(result.v12.reasons, ("closing_blocked",))
                self.assertIn(closing_entry["id"], {item.voucher_id for item in result.diagnostics})

    def test_annual_rules_degrade_only_ytd_including_cross_year(self):
        for start, end, activity_complete, reason in (
            ("2026-01-01", "2026-01-31", False, "annual_activity_incomplete"),
            ("2026-07-01", "2026-07-31", True, "period_not_start_from_january"),
            ("2026-01-01", "2027-01-31", True, "cross_year_period_unsupported"),
        ):
            with self.subTest(reason=reason):
                sale = bill("sale", ("1002", 200), ("6001", -200), day=start)
                result = calculate_income_statement(book(sale, start=start, end=end, cumulative=activity_complete))
                self.assertEqual(p_values(result)[NET], 200)
                self.assertTrue(all(value is None for value in y_values(result).values()))
                self.assertEqual(result.ytd_reason, reason)
                self.assertFalse(result.blocked)

    def test_opening_unclosed_profit_may_be_closed_but_is_not_current_income(self):
        snapshot = book(bill("close", ("6001", 60), ("4103", -60)),
                        opening={"6001": -60, "1002": 60})
        result = calculate_income_statement(snapshot)
        self.assertEqual(p_values(result)[NET], 0)
        self.assertEqual(result.v12.status, "passed")

    def test_synthetic_amounts_reach_the_specified_golden_case_checkpoints(self):
        # These are independent, abbreviated postings, not TRAE's fixtures.
        for case, revenue, expenses, expected, start, end, ytd in (
            (1, 300000, (150000, 20000, 40000, 22500), 67500, "2026-01-01", "2026-01-31", True),
            (3, 160000, (40000, 5000, 9000, 2500), 103500, "2026-12-01", "2026-12-31", False),
            (5, 80000, (130000, 10000, 20000, 0), -80000, "2026-02-01", "2026-02-28", False),
            (6, 280000, (160000, 5000, 45000, 3000), 67000, "2026-03-01", "2026-03-31", False),
            (8, 75000, (45000, 2000, 5000, 3000), 20000, "2026-07-01", "2026-07-31", False),
        ):
            with self.subTest(synthetic_checkpoint=case):
                vouchers = [bill("sale", ("1002", revenue * 100), ("6001", -revenue * 100), day=start)]
                for code, amount in zip(("6401", "6601", "6602", "6801"), expenses):
                    if amount:
                        vouchers.append(bill(code, (code, amount * 100), ("1002", -amount * 100), day=start))
                result = calculate_income_statement(book(*vouchers, start=start, end=end))
                self.assertFalse(result.blocked)
                self.assertEqual(p_values(result)[NET], expected * 100)
                self.assertEqual(y_values(result)[NET], expected * 100 if ytd else None)
        other_income = calculate_income_statement(book(activity("synthetic-case-7", "6117", -1000000)))
        self.assertTrue(other_income.blocked)
        self.assertIsNone(p_values(other_income)[NET])


class IncomeStatementRealStateTests(TestCase):
    def test_real_vouchers_and_report_state_with_zero_queries_inside_b5(self):
        owner = teacher("income_b5_owner")
        resource, source = source_case(owner, "INCOME-B5")
        source.company.update(period_start="2026-01-01", period_end="2026-01-31")
        source.transactions[0]["date"] = "2026-01-05"
        source.source_documents[0]["fields"]["date"] = "2026-01-05"
        source.accounts += [
            {"code": "6001", "name": "主营业务收入", "kind": "income", "normal_side": "credit"},
            {"code": "4103", "name": "本年利润", "kind": "equity", "normal_side": "credit"},
        ]
        source.opening_balances += [{"account": code, "debit": "0.00"} for code in ("6001", "4103")]
        source.save(update_fields=["company", "transactions", "source_documents", "accounts", "opening_balances"])
        ledger_book = new_book(owner, resource)
        for number, lines in (
            ("Z-SALE", [{"account": "1002", "debit": "100.00"},
                        {"account": "6001", "credit": "100.00"}]),
            ("A-CLOSE", [{"account": "6001", "debit": "100.00"},
                         {"account": "4103", "credit": "100.00"}]),
        ):
            create_voucher(owner, ledger_book.pk, uuid4(),
                           payload_for(source, number=number, date="2026-01-10", lines=lines), ready=True)
        snapshot = load_report_state(owner, ledger_book.pk)
        with CaptureQueriesContext(connection) as captured:
            result = calculate_income_statement(snapshot)
        self.assertEqual(len(captured), 0)
        self.assertEqual(result.state_digest, snapshot.state_digest)
        self.assertEqual(result.v12.status, "passed")
        self.assertEqual(p_values(result)[NET], 10000)
        self.assertEqual(y_values(result)[NET], 10000)
