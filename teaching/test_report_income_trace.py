"""Income-statement provenance tests using synthetic states and real voucher writes."""

from dataclasses import replace
from unittest.mock import patch
from uuid import uuid4

from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext

from .dynamic_ledgers import load_report_state
from .dynamic_vouchers import create_voucher
from .reports.income_statement import calculate_income_statement
from .reports.income_trace import IncomeTraceError, serialize_income_trace, trace_income_statement
from .test_accounting_books import source_case, teacher
from .test_dynamic_vouchers import new_book, payload_for
from .test_report_closing import account, bill
from .test_report_is import SYNTHETIC_CHART, book, p_values

REVENUE = "IS_OPERATING_REVENUE"
COST = "IS_OPERATING_COST"
ADMIN = "IS_ADMIN_EXPENSES"
OPERATING = "IS_OPERATING_PROFIT"
BEFORE_TAX = "IS_PROFIT_BEFORE_TAX"
NET = "IS_NET_PROFIT"
INTEREST = "IS_INTEREST_EXPENSE"


def trace(statement, item, column="period"):
    return trace_income_statement(statement, item, column, state_digest=statement.state_digest)


class IncomeTraceTests(SimpleTestCase):
    def setUp(self):
        self.snapshot = book(
            bill("记-101", ("1002", 1120), ("2221", -120), ("6001", -1000)),
            bill("记-102", ("6001", 80), ("1002", -80)),
            bill("记-103", ("6401", 300), ("1405", -300)),
            bill("记-104", ("6602", 90), ("1002", -90)),
            bill("记-105", ("1002", 20), ("6602", -20)),
            bill("记-106", ("6001", 920), ("4103", -920)),
            bill("记-107", ("4103", 370), ("6401", -300), ("6602", -70)),
        )
        self.statement = calculate_income_statement(self.snapshot)

    def assert_rejected(self, item, column, digest, code, statement=None):
        with self.assertRaises(IncomeTraceError) as caught:
            trace_income_statement(statement or self.statement, item, column, state_digest=digest)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(vars(caught.exception), {"code": code})

    def test_business_income_cost_and_admin_contributions_match_statement_cents(self):
        for item, account_code, sign, gross, numbers, positions, signed in (
            (REVENUE, "6001", -1, (80, 1000), ("记-101", "记-102"), [3, 1], [1000, -80]),
            (COST, "6401", 1, (300, 0), ("记-103",), [1], [300]),
            (ADMIN, "6602", 1, (90, 20), ("记-104", "记-105"), [1, 2], [90, -20]),
        ):
            with self.subTest(item=item):
                result = trace(self.statement, item)
                scope, = result.scopes
                row, = scope.accounts
                self.assertEqual((scope.root, scope.mode, scope.sign, scope.basis),
                                 (account_code, "direct", sign, "period_net"))
                self.assertEqual((row.code, row.debit_cents, row.credit_cents),
                                 (account_code, *gross))
                self.assertEqual(row.amount_cents, p_values(self.statement)[item])
                self.assertEqual(tuple(voucher.number for voucher in result.vouchers), numbers)
                self.assertEqual(tuple(voucher.date for voucher in result.vouchers), ("2026-01-31",) * len(numbers))
                lines = [line for voucher in result.vouchers for line in voucher.lines]
                self.assertEqual([line.position for line in lines], positions)
                self.assertEqual([line.amount_cents for line in lines], signed)
                self.assertEqual(sum(signed), result.amount_cents)
                self.assertEqual(result.total_vouchers, len(numbers))
                self.assertFalse(result.truncated)

    def test_closing_reversal_and_redo_never_enter_trace(self):
        business = bill("sale", ("1002", 100), ("6001", -100))
        forward = bill("close", ("6001", 100), ("4103", -100))
        reverse = bill("reverse", ("4103", 100), ("6001", -100))
        redo = bill("redo", ("6001", 100), ("4103", -100))
        before = trace(calculate_income_statement(book(business)), REVENUE)
        after = trace(calculate_income_statement(book(business, forward, reverse, redo)), REVENUE)
        self.assertEqual(after.amount_cents, before.amount_cents)
        self.assertEqual(after.scopes, before.scopes)
        self.assertEqual(after.vouchers, before.vouchers)
        self.assertEqual([voucher.number for voucher in after.vouchers], ["sale"])

    def test_aggregated_scope_has_one_voucher_with_distinct_child_line_positions(self):
        chart = {**SYNTHETIC_CHART,
                 "6001": {**SYNTHETIC_CHART["6001"], "postable": False},
                 "6001.a": account("6001.a", "income", "credit", "6001"),
                 "6001.b": account("6001.b", "income", "credit", "6001")}
        voucher = bill("sale", ("1002", 101), ("6001.b", -90), ("6001.a", -11))
        result = trace(calculate_income_statement(book(voucher, chart=chart)), REVENUE)
        scope, = result.scopes
        self.assertEqual((scope.mode, scope.root), ("aggregate", "6001"))
        self.assertEqual([(row.code, row.amount_cents) for row in scope.accounts],
                         [("6001", 0), ("6001.a", 11), ("6001.b", 90)])
        voucher_ref, = result.vouchers
        self.assertEqual(result.total_vouchers, 1)
        self.assertEqual([(line.position, line.account_code, line.amount_cents) for line in voucher_ref.lines],
                         [(2, "6001.b", 90), (3, "6001.a", 11)])

    def test_operating_and_net_profit_use_immediate_formula_references_only(self):
        for item, rule in ((OPERATING, "F-IS-01"), (BEFORE_TAX, "F-IS-02"), (NET, "F-IS-03")):
            with self.subTest(item=item):
                result = trace(self.statement, item)
                self.assertEqual(result.formula.rule_id, rule)
                self.assertEqual(result.scopes, ())
                self.assertEqual(result.vouchers, ())
                self.assertEqual(result.total_vouchers, 0)
                terms = result.formula.terms
                self.assertEqual(len({term.item_id for term in terms}), len(terms))
                self.assertNotIn(INTEREST, {term.item_id for term in terms})
                self.assertEqual(sum(term.amount_cents for term in terms), result.amount_cents)
                for term in terms:
                    self.assertEqual(term.sign * trace(self.statement, term.item_id).amount_cents,
                                     term.amount_cents)
        operating = trace(self.statement, OPERATING)
        self.assertIn((ADMIN, -1, -70),
                      {(term.item_id, term.sign, term.amount_cents) for term in operating.formula.terms})
        self.assertEqual([term.item_id for term in trace(self.statement, NET).formula.terms],
                         [BEFORE_TAX, "IS_INCOME_TAX_EXPENSE"])

    def test_ytd_and_period_are_distinct_selections_of_the_same_authorized_source(self):
        period = trace(self.statement, REVENUE)
        ytd = trace(self.statement, REVENUE, "ytd")
        self.assertEqual((period.column, ytd.column), ("period", "ytd"))
        self.assertEqual((ytd.source_column, ytd.period_start, ytd.period_end), ("period", "2026-01-01", "2026-01-31"))
        self.assertEqual(ytd, replace(period, column="ytd"))
        self.assertEqual(ytd.book_id, self.snapshot.book_id)
        self.assertEqual(ytd.template_digest, self.snapshot.template.digest)

    def test_unavailable_ytd_and_interest_reject_with_no_amount(self):
        incomplete = calculate_income_statement(book(*self.snapshot.vouchers, cumulative=False))
        self.assertEqual(trace(incomplete, REVENUE).amount_cents, 920)
        self.assert_rejected(REVENUE, "ytd", incomplete.state_digest, "report_column_unavailable", incomplete)
        for column in ("period", "ytd"):
            self.assert_rejected(INTEREST, column, self.statement.state_digest, "report_column_unavailable")

    def test_real_zero_with_activity_can_be_traced_and_empty_zero_is_distinct(self):
        chart = {**SYNTHETIC_CHART,
                 "6603.a": {**account("6603.a", "expense", "debit", "6603"), "name": "利息费用"}}
        snapshot = book(bill("charge", ("6603.a", 42), ("1002", -42)),
                        bill("undo", ("1002", 42), ("6603.a", -42)), chart=chart)
        statement = calculate_income_statement(snapshot)
        interest = trace(statement, INTEREST)
        totals = trace(statement, NET)
        self.assertEqual((interest.amount_cents, interest.total_vouchers), (0, 2))
        self.assertEqual(totals.vouchers, ())
        empty = trace(statement, ADMIN)
        self.assertEqual((empty.amount_cents, empty.vouchers), (0, ()))

    def test_blocked_income_statement_retains_no_contribution_evidence(self):
        mixed = bill("mixed", ("4103", 100), ("6001", 40), ("2221", -140))
        unknown = bill("other", ("1002", 100), ("6117", -100))
        stale = replace(self.snapshot, direct={
            **self.snapshot.direct,
            "6001": {**self.snapshot.direct["6001"], "closing_net": 1},
            "1002": {**self.snapshot.direct["1002"],
                     "closing_net": self.snapshot.direct["1002"]["closing_net"] - 1},
        })
        for snapshot in (book(mixed), book(unknown), stale):
            with self.subTest(snapshot=snapshot.vouchers[0]["number"]):
                blocked = calculate_income_statement(snapshot)
                self.assertTrue(blocked.blocked)
                self.assertIsNone(blocked.contributions)
                for item, column in ((REVENUE, "period"), (NET, "ytd")):
                    self.assert_rejected(item, column, blocked.state_digest, "report_column_unavailable", blocked)

    def test_version_and_input_guards_do_not_leak_amounts(self):
        self.assert_rejected(REVENUE, "period", "", "invalid_parameters")
        self.assert_rejected(REVENUE, "closing", self.statement.state_digest, "invalid_parameters")
        self.assert_rejected("bad-item", "period", self.statement.state_digest, "invalid_parameters")
        self.assert_rejected(REVENUE, "period", "stale", "report_state_changed")
        mixed = replace(self.statement, contributions=replace(self.statement.contributions, state_digest="other"))
        self.assert_rejected(REVENUE, "period", mixed.state_digest, "report_internal_inconsistency", mixed)

    def test_inconsistent_gross_source_and_duplicate_lines_fail_closed(self):
        evidence = self.statement.contributions
        missing_source = replace(self.statement, contributions=replace(evidence, source_lines={}))
        self.assert_rejected(REVENUE, "period", missing_source.state_digest,
                             "report_internal_inconsistency", missing_source)
        sources = evidence.source_lines["6001"]
        duplicate_source = {**evidence.source_lines,
                            "6001": (sources[0], replace(sources[1], voucher_id=sources[0].voucher_id,
                                                        position=sources[0].position))}
        duplicate = replace(self.statement, contributions=replace(evidence, source_lines=duplicate_source))
        self.assert_rejected(REVENUE, "period", duplicate.state_digest, "report_internal_inconsistency", duplicate)

    def test_voucher_reference_limit_retains_full_amount_and_full_unique_count(self):
        vouchers = [bill(f"sale-{i:03}", ("1002", 3), ("6001", -1), ("6001", -2))
                    for i in range(201)]
        result = trace(calculate_income_statement(book(*vouchers)), REVENUE)
        self.assertEqual((result.total_vouchers, result.truncated, len(result.vouchers)), (201, True, 200))
        self.assertEqual(result.amount_cents, 603)
        self.assertTrue(all(len(row.lines) == 2 for row in result.vouchers))
        self.assertEqual((result.vouchers[0].number, result.vouchers[-1].number), ("sale-000", "sale-199"))

    def test_serializes_signed_amounts_with_existing_two_decimal_formatter(self):
        result = serialize_income_trace(trace(self.statement, REVENUE))
        self.assertEqual(result["amount"], "9.20")
        self.assertEqual(result["scopes"][0]["accounts"][0]["debit"], "0.80")
        self.assertEqual(result["vouchers"][1]["lines"][0]["amount"], "-0.80")
        self.assertEqual(result["vouchers"][1]["lines"][0]["credit"], "0.00")
        subtotal = serialize_income_trace(trace(self.statement, OPERATING))
        terms = {term["item_id"]: term["amount"] for term in subtotal["formula"]["terms"]}
        self.assertEqual(terms[ADMIN], "-0.70")
        self.assertNotIn("amount_cents", result)


class IncomeTraceRealStateTests(TestCase):
    def test_real_voucher_references_and_no_read_or_recomputation_after_b1(self):
        owner = teacher("income_trace_owner")
        resource, source = source_case(owner, "INCOME-TRACE")
        source.accounts += [
            {"code": "6001", "name": "主营业务收入", "kind": "income", "normal_side": "credit"},
            {"code": "4103", "name": "本年利润", "kind": "equity", "normal_side": "credit"},
        ]
        source.save(update_fields=["accounts"])
        ledger_book = new_book(owner, resource)
        business = create_voucher(owner, ledger_book.pk, uuid4(), payload_for(
            source, number="TRACE-1", lines=[
                {"account": "1002", "debit": "1.31"},
                {"account": "6001", "credit": "0.50"},
                {"account": "6001", "credit": "0.81"},
            ]), ready=True)
        create_voucher(owner, ledger_book.pk, uuid4(), payload_for(source, number="TRACE-2", lines=[
            {"account": "6001", "debit": "1.31"}, {"account": "4103", "credit": "1.31"},
        ]), ready=True)
        snapshot = load_report_state(owner, ledger_book.pk)
        with CaptureQueriesContext(connection) as queries:
            statement = calculate_income_statement(snapshot)
            with patch("teaching.reports.income_statement.analyze_closing", side_effect=AssertionError),                     patch("teaching.reports.income_statement.resolve_mapping", side_effect=AssertionError):
                value = serialize_income_trace(trace(statement, REVENUE))
                total = trace(statement, NET)
        self.assertEqual(len(queries), 0)
        self.assertEqual(total.amount_cents, 131)
        self.assertEqual(value["amount"], "1.31")
        self.assertEqual(value["state_digest"], snapshot.state_digest)
        self.assertEqual([voucher["id"] for voucher in value["vouchers"]], [str(business["id"])])
        self.assertEqual([(line["position"], line["amount"]) for line in value["vouchers"][0]["lines"]],
                         [(2, "0.50"), (3, "0.81")])
