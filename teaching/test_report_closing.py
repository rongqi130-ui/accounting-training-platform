from copy import deepcopy
from itertools import product
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext

from .dynamic_ledgers import load_report_state
from .dynamic_vouchers import create_voucher
from .reports.closing import BusinessMovement, analyze_closing
from .reports.state import ReportState
from .reports.template import load_template
from .test_accounting_books import source_case, teacher
from .test_dynamic_vouchers import new_book, payload_for


def account(code, kind, normal_side, parent=None):
    return {"code": code, "name": code, "kind": kind, "normal_side": normal_side,
            "parent": parent, "postable": True}


CHART = {
    row["code"]: row for row in (
        account("1002", "asset", "debit"), account("1405", "asset", "debit"),
        account("1601", "asset", "debit"), account("2202", "liability", "credit"),
        account("2211", "liability", "credit"), account("2221", "liability", "credit"),
        account("4001", "equity", "credit"), account("4103", "equity", "credit"),
        account("4104", "equity", "credit"), account("5001", "cost", "debit"),
        account("6001", "income", "credit"), account("6117", "income", "credit"),
        account("6401", "expense", "debit"), account("6601", "expense", "debit"),
        account("6602", "expense", "debit"), account("6801", "expense", "debit"),
    )
}


def bill(number, *postings, day="2026-01-31", sequence=None):
    assert postings and all(signed for _, signed in postings)
    assert sum(signed for _, signed in postings) == 0
    return {"id": f"id-{number}", "number": number, "date": day,
            "created_at": f"{day}T12:{sequence or 0:02}:00+00:00", "revision": 0,
            "memo": "凭证摘要不参与分类", "business_id": "fixture-business",
            "lines": tuple(
                {"id": f"{number}-{position}", "position": position, "account_code": code,
                 "debit_cents": max(signed, 0), "credit_cents": max(-signed, 0)}
                for position, (code, signed) in enumerate(postings, start=1)
            )}


def state(*vouchers, opening=None, chart=None):
    opening = opening or {}
    chart = CHART if chart is None else chart
    assert sum(opening.values()) == 0
    return ReportState(
        book_id="test-book", period={"start": "2026-01-01", "end": "2026-01-31"},
        accounts=chart,
        opening={code: {"debit_cents": max(net, 0), "credit_cents": max(-net, 0)}
                 for code, net in opening.items()},
        direct={code: {"opening_net": opening.get(code, 0)} for code in chart},
        aggregate={}, vouchers=tuple(vouchers), counts={}, flags={}, diagnostics=(),
        template=load_template(), state_digest="fixture-state",
    )


def sale(number="sale", amount=100):
    return bill(number, ("1002", amount), ("6001", -amount))


def income_close(number="close", amount=100):
    return bill(number, ("6001", amount), ("4103", -amount))


def income_reverse(number="reverse", amount=100):
    return bill(number, ("4103", amount), ("6001", -amount))


class ClosingRulesTests(SimpleTestCase):
    def test_t1_to_t4_exhaustive_and_mutually_exclusive(self):
        categories = ["4103", "4104", "6001", "1002"]
        expected = {
            frozenset(("4103", "6001")): "T1",
            frozenset(("4103", "4104")): "T2",
        }
        for bits in product((False, True), repeat=4):
            selected = [code for code, present in zip(categories, bits) if present]
            if not selected:
                continue  # B1 rejects vouchers without lines.
            with self.subTest(selected=selected):
                postings = [(code, 10) for code in selected]
                voucher = bill("classified", *postings, (selected[0], -10 * len(selected)))
                classification, = analyze_closing(state(voucher)).vouchers
                reference = expected.get(frozenset(selected), "T3" if bits[0] else "T4")
                self.assertEqual(classification.kind, reference)

    def test_golden_case_one_business_occurrences_invariant_before_and_after_closing(self):
        # 3B-3-PREP V1.2 / K0 errata table 10-3. Fixtures in whole yuan, converted once.
        rows = [
            (2, ("1002", 500000), ("4001", -500000)),
            (5, ("1405", 200000), ("2221", 26000), ("2202", -226000)),
            (6, ("2221", 13000), ("1002", -13000)),
            (10, ("1002", 339000), ("6001", -300000), ("2221", -39000)),
            (12, ("1601", 100000), ("1002", -100000)),
            (15, ("6401", 150000), ("1405", -150000)),
            (20, ("6602", 30000), ("2211", -30000)),
            (22, ("6602", 10000), ("6601", 20000), ("1002", -30000)),
            (31, ("6801", 22500), ("2221", -22500)),
            (31, ("6001", 300000), ("4103", -300000)),
            (31, ("4103", 232500), ("6401", -150000), ("6602", -40000),
             ("6601", -20000), ("6801", -22500)),
        ]
        vouchers = [bill(f"记-{i:03}", *((code, amount * 100) for code, amount in lines),
                         day=f"2026-01-{day:02}", sequence=i)
                    for i, (day, *lines) in enumerate(rows, start=1)]
        before = analyze_closing(state(*vouchers[:9]))
        after = analyze_closing(state(*vouchers))
        self.assertFalse(before.blocked or after.blocked)
        self.assertEqual([voucher.kind for voucher in after.vouchers], ["T4"] * 9 + ["T1"] * 2)
        expected = {"6001": BusinessMovement(0, 30000000), "6401": BusinessMovement(15000000, 0),
                    "6601": BusinessMovement(2000000, 0), "6602": BusinessMovement(4000000, 0),
                    "6801": BusinessMovement(2250000, 0)}
        self.assertEqual(before.business_movements, expected)
        self.assertEqual(after.business_movements, expected)
        self.assertEqual(sum(m.credit_cents - m.debit_cents for m in expected.values()), 6750000)
        self.assertEqual([event.line.direction for event in after.events], ["debit"] + ["credit"] * 4)
        self.assertTrue(all(event.pending_after_cents == 0 for event in after.events))

    def test_three_forward_batches_are_valid(self):
        result = analyze_closing(state(sale(), income_close("A", 15), income_close("B", 30),
                                       income_close("C", 55)))
        self.assertFalse(result.blocked)
        self.assertEqual([event.pending_after_cents for event in result.events], [-85, -55, 0])
        self.assertEqual([item.reason for item in result.diagnostics], ["closing_in_batches"])

    def test_partial_closing_warns_without_changing_occurrences(self):
        result = analyze_closing(state(sale(), income_close(amount=40)))
        self.assertFalse(result.blocked)
        disclosure, = result.diagnostics
        self.assertEqual((disclosure.code, disclosure.severity, disclosure.pending_cents), ("C06c", "warn", -60))
        self.assertEqual(result.business_movements, {"6001": BusinessMovement(0, 100)})

    def test_partial_and_complete_reversals_can_be_redone(self):
        for amount in (35, 100):
            with self.subTest(amount=amount):
                result = analyze_closing(state(sale(), income_close(), income_reverse(amount=amount),
                                               income_close("redo", amount)))
                self.assertFalse(result.blocked)
                self.assertEqual([event.operation for event in result.events], ["forward", "reversal", "forward"])
                self.assertEqual([event.pending_after_cents for event in result.events], [0, -amount, 0])
                self.assertIn("closing_redone", {item.reason for item in result.diagnostics})
                self.assertEqual(result.business_movements["6001"], BusinessMovement(0, 100))

    def test_expense_reversal_is_bounded_in_mirrored_direction(self):
        expense = bill("expense", ("6602", 100), ("1002", -100))
        close = bill("close-expense", ("4103", 100), ("6602", -100))
        reversal = bill("reverse-expense", ("6602", 60), ("4103", -60))
        repeat = bill("redo-expense", ("4103", 60), ("6602", -60))
        result = analyze_closing(state(expense, close, reversal, repeat))
        self.assertEqual([event.operation for event in result.events], ["forward", "reversal", "forward"])
        self.assertEqual([event.pending_after_cents for event in result.events], [0, 60, 0])
        self.assertEqual(result.business_movements["6602"], BusinessMovement(100, 0))

    def test_over_reversal_refuses_before_later_forward_and_locates_line(self):
        result = analyze_closing(state(sale(), income_close(), income_reverse("r1", 60),
                                       income_reverse("r2", 41), income_close("future", 100)))
        self.assertTrue(result.blocked)
        self.assertIsNone(result.business_movements)
        self.assertIsNone(result.transfer_net_cents)
        diagnostic, = result.diagnostics
        self.assertEqual((diagnostic.error_code, diagnostic.reason), ("E02", "reversal_exceeds_forward"))
        line = diagnostic.line
        self.assertEqual((line.number, line.voucher_index, line.position), ("r2", 4, 2))
        self.assertEqual((line.amount_cents, line.direction, line.reversible_before_cents), (41, "credit", 40))

    def test_cannot_close_more_than_pending_or_repeat_a_fully_closed_amount(self):
        for vouchers in (
            (sale(), income_close(amount=101)),
            (sale(), income_close(), income_close("double", 1)),
            (sale(amount=30), income_close(amount=31), sale("later")),
        ):
            with self.subTest(vouchers=vouchers):
                result = analyze_closing(state(*vouchers))
                self.assertTrue(result.blocked)
                self.assertEqual(result.diagnostics[-1].reason, "closing_exceeds_pending")

    def test_sales_return_expense_reversal_and_pure_profit_loss_adjustment_are_t4(self):
        vouchers = (sale(), bill("return", ("6001", 20), ("1002", -20)),
                    bill("expense", ("6602", 30), ("1002", -30)),
                    bill("expense-adjust", ("1002", 5), ("6602", -5)),
                    bill("reallocate", ("6601", 10), ("6602", -10)))
        result = analyze_closing(state(*vouchers))
        self.assertEqual([row.kind for row in result.vouchers], ["T4"] * 5)
        self.assertEqual(result.business_movements, {
            "6001": BusinessMovement(20, 100), "6602": BusinessMovement(30, 15),
            "6601": BusinessMovement(10, 0),
        })

    def test_opening_unclosed_profit_funds_closing_without_entering_current_activity(self):
        result = analyze_closing(state(income_close(amount=70), opening={"1002": 70, "6001": -70}))
        self.assertFalse(result.blocked)
        self.assertEqual(result.events[0].line.pending_before_cents, -70)
        self.assertEqual(result.events[0].pending_after_cents, 0)
        self.assertEqual(result.business_movements, {})

    def test_abnormal_balance_requires_opposite_of_actual_side_not_default(self):
        sales_return = bill("return", ("6001", 25), ("1002", -25))
        expense_credit = bill("credit-expense", ("1002", 10), ("6601", -10))
        close_abnormal = bill("abnormal-close", ("4103", 25), ("6001", -25),
                              ("6601", 10), ("4103", -10))
        result = analyze_closing(state(sales_return, expense_credit, close_abnormal))
        self.assertFalse(result.blocked)
        self.assertEqual([(event.operation, event.line.direction) for event in result.events],
                         [("forward", "credit"), ("forward", "debit")])
        self.assertEqual([event.pending_after_cents for event in result.events], [0, 0])

    def test_wrong_way_at_opening_without_observed_forward_is_not_funded_by_opening(self):
        result = analyze_closing(state(income_reverse(amount=20), opening={"1002": 100, "6001": -100}))
        self.assertTrue(result.blocked)
        self.assertEqual(result.diagnostics[0].reason, "reversal_exceeds_forward")
        self.assertEqual(result.diagnostics[0].line.reversible_before_cents, 0)

    def test_activity_between_batches_increases_available_pending_amount(self):
        result = analyze_closing(state(sale(), income_close("first", 60), sale("new", 50),
                                       income_close("second", 90)))
        self.assertFalse(result.blocked)
        self.assertEqual([event.line.pending_before_cents for event in result.events], [-100, -90])
        self.assertEqual(result.business_movements["6001"], BusinessMovement(0, 150))

    def test_later_business_can_flip_balance_and_be_settled_on_its_actual_side(self):
        sale_return = bill("late-return", ("6001", 30), ("1002", -30))
        result = analyze_closing(state(sale(), income_close(), sale_return, income_reverse("settle", 30)))
        self.assertFalse(result.blocked)
        self.assertEqual([event.operation for event in result.events], ["forward", "forward"])
        self.assertEqual(result.business_movements["6001"], BusinessMovement(30, 100))

    def test_complete_reversal_can_cross_zero_when_new_business_intervened(self):
        sale_return = bill("late-return", ("6001", 30), ("1002", -30))
        result = analyze_closing(state(sale(), income_close(), sale_return, income_reverse("undo-all", 100),
                                       income_close("settle-again", 70)))
        self.assertFalse(result.blocked)
        self.assertEqual([event.operation for event in result.events], ["forward", "reversal", "forward"])
        self.assertEqual([event.pending_after_cents for event in result.events], [0, -70, 0])

    def test_t2_net_transfer_includes_reverse_and_real_chart_children(self):
        chart = {**CHART,
                 "4103": {**CHART["4103"], "postable": False},
                 "4104": {**CHART["4104"], "postable": False},
                 "4103.a": account("4103.a", "equity", "credit", "4103"),
                 "4104.a": account("4104.a", "equity", "credit", "4104")}
        transfer = bill("transfer", ("4103.a", 650), ("4104.a", -650))
        reverse = bill("transfer-reverse", ("4104.a", 125), ("4103.a", -125))
        other = bill("distribution-only", ("4104.a", 75), ("1002", -75))
        result = analyze_closing(state(transfer, reverse, other, chart=chart))
        self.assertEqual([voucher.kind for voucher in result.vouchers], ["T2", "T2", "T4"])
        self.assertEqual(result.transfer_net_cents, 525)
        loss = analyze_closing(state(reverse, chart=chart))
        self.assertEqual(loss.transfer_net_cents, -125)
        self.assertEqual(result.business_movements, {})

    def test_mixed_or_unrecognized_t3_suppresses_business_amounts_and_v12(self):
        for voucher in (
            bill("combined", ("4103", 50), ("6001", 40), ("2221", -90)),
            bill("mixed-distribution", ("4103", 50), ("6001", 40), ("4104", -90)),
            bill("cost-pool", ("4103", 10), ("5001", -10)),
            bill("self", ("4103", 10), ("4103", -10)),
        ):
            with self.subTest(voucher=voucher["number"]):
                result = analyze_closing(state(sale(), voucher))
                self.assertEqual([row.kind for row in result.vouchers], ["T4", "T3"])
                self.assertTrue(result.blocked)
                self.assertIsNone(result.business_movements)
                self.assertIsNone(result.transfer_net_cents)
                self.assertEqual(result.diagnostics[0].error_code, "E01")

    def test_unmapped_profit_loss_activity_remains_available_for_later_c03(self):
        subsidy = bill("subsidy", ("1002", 10), ("6117", -10))
        close = bill("close-subsidy", ("6117", 10), ("4103", -10))
        result = analyze_closing(state(subsidy, close))
        self.assertFalse(result.blocked)
        self.assertEqual([row.kind for row in result.vouchers], ["T4", "T1"])
        self.assertEqual(result.business_movements["6117"], BusinessMovement(0, 10))

    def test_same_day_creation_sequence_and_position_are_used(self):
        vouchers = (
            bill("Z-SALE", ("1002", 100), ("6001", -100), sequence=1),
            bill("M-CLOSE", ("6001", 60), ("4103", -60), ("6001", 40), ("4103", -40), sequence=2),
            bill("A-REVERSE", ("4103", 100), ("6001", -100), sequence=3),
        )
        snapshot = state(*vouchers)
        before = deepcopy(snapshot.vouchers)
        result = analyze_closing(snapshot)
        self.assertFalse(result.blocked)
        self.assertEqual(result.state_digest, snapshot.state_digest)
        self.assertEqual([(event.line.number, event.line.position) for event in result.events],
                         [("M-CLOSE", 1), ("M-CLOSE", 3), ("A-REVERSE", 2)])
        self.assertEqual(snapshot.vouchers, before)
        with self.assertRaises(TypeError):
            result.business_movements["6001"] = BusinessMovement(0, 0)

    def test_line_order_cannot_be_netted_to_hide_excess(self):
        bad_first_position = bill("two-directions", ("6001", -10), ("6001", 10),
                                  ("4103", 10), ("4103", -10))
        result = analyze_closing(state(sale(), bad_first_position))
        self.assertTrue(result.blocked)
        self.assertEqual(result.diagnostics[0].line.position, 1)


class ClosingRealReportStateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("closing_owner")
        resource, cls.source = source_case(cls.owner, "CLOSING-B3")
        cls.source.accounts.extend([
            {"code": "6001", "name": "主营业务收入", "kind": "income", "normal_side": "credit"},
            {"code": "4103", "name": "本年利润", "kind": "equity", "normal_side": "credit"},
        ])
        cls.source.save(update_fields=["accounts"])
        cls.book = new_book(cls.owner, resource)

    def test_through_real_voucher_service_and_report_state_without_b3_database_reads(self):
        for number, lines in (
            ("Z-SALE", [{"account": "1002", "debit": "100.00"},
                        {"account": "6001", "credit": "100.00"}]),
            ("A-CLOSE", [{"account": "6001", "debit": "100.00"},
                         {"account": "4103", "credit": "100.00"}]),
        ):
            create_voucher(self.owner, self.book.pk, uuid4(),
                           payload_for(self.source, number=number, lines=lines), ready=True)
        snapshot = load_report_state(self.owner, self.book.pk)
        with CaptureQueriesContext(connection) as captured:
            result = analyze_closing(snapshot)
        self.assertEqual(len(captured), 0)
        self.assertEqual([row.kind for row in result.vouchers], ["T4", "T1"])
        self.assertEqual(snapshot.direct["6001"]["period_debit"], 10000)
        self.assertEqual(result.business_movements["6001"], BusinessMovement(0, 10000))
        self.assertEqual(result.state_digest, snapshot.state_digest)

    def test_negative_red_letter_amount_remains_rejected_by_existing_voucher_service(self):
        invalid = payload_for(self.source, lines=[{"account": "1002", "debit": "-0.01"},
                                                  {"account": "6001", "credit": "-0.01"}])
        with self.assertRaises(ValidationError):
            create_voucher(self.owner, self.book.pk, uuid4(), invalid, ready=True)
        self.assertEqual(self.book.vouchers.count(), 0)
