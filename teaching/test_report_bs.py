"""B4 动态资产负债表与按列追溯专项测试。

黄金账例数据取自 tests/fixtures/reports，逐项展开稀疏预期后比较全部 28 项；
真实模型用例通过已校验凭证入口创建动态账套，不绕过凭证校验、不补造业务完整性证据。
"""

import json
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext

from .accounting_books import initialize_book
from .dynamic_ledgers import load_report_state
from .dynamic_vouchers import create_voucher
from .reports.balance_sheet import calculate_balance_sheet
from .reports.balance_trace import BalanceTraceError, trace_balance_sheet
from .reports.mapping import resolve_mapping
from .reports.period_rules import annual_column_flags
from .reports.state import ReportState
from .reports.state_version import build_state_digest
from .reports.template import REPORT_ITEMS, load_template
from .test_accounting_books import source_case, teacher

ROOT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "reports"
ITEMS = REPORT_ITEMS["balance_sheet"]
FORMULAS = tuple(ITEMS[index] for index in (7, 10, 11, 18, 20, 21, 26, 27))


def cents(text):
    return int((Decimal(text) * 100).to_integral_value())


def load_cases():
    paths = sorted((ROOT / "golden").glob("*.json")) + sorted((ROOT / "synthetic").glob("*.json"))
    return [json.loads(path.read_text(encoding="utf-8")) for path in paths]


def fixture_state(case):
    """把账例 JSON 装配成与生产同构的 ReportState（不访问数据库）。"""
    template = load_template()
    accounts = {row["code"]: {"name": row["name"], "kind": row["kind"],
                              "normal_side": row["normal_side"], "parent": row["parent"],
                              "postable": row["postable"]} for row in case["accounts"]}
    opening = {row["code"]: {"debit_cents": row["debit_cents"],
                             "credit_cents": row["credit_cents"]} for row in case["opening"]}
    zero = {"debit_cents": 0, "credit_cents": 0}
    debit, credit = Counter(), Counter()
    vouchers = []
    for voucher in case["vouchers"]:
        lines = tuple({
            "id": f"{voucher['number']}-{line['position']}", "position": line["position"],
            "account_code": line["account_code"], "debit_cents": line["debit_cents"],
            "credit_cents": line["credit_cents"],
        } for line in voucher["lines"])
        for line in lines:
            debit[line["account_code"]] += line["debit_cents"]
            credit[line["account_code"]] += line["credit_cents"]
        vouchers.append({
            "id": voucher["number"], "number": voucher["number"], "date": voucher["date"],
            "created_at": f"{voucher['date']}T00:00:00", "revision": 0,
            "memo": voucher["memo"], "business_id": voucher["number"], "lines": lines,
        })
    direct = {}
    for code in accounts:
        entry = opening.get(code, zero)
        opening_net = entry["debit_cents"] - entry["credit_cents"]
        direct[code] = {
            "opening_debit": entry["debit_cents"],
            "opening_credit": entry["credit_cents"],
            "opening_net": opening_net, "pre_start_net": opening_net,
            "period_debit": debit[code], "period_credit": credit[code],
            "range_opening_net": opening_net,
            "closing_net": opening_net + debit[code] - credit[code],
            "side": "debit" if opening_net + debit[code] - credit[code] >= 0 else "credit",
        }
    children = {}
    for code, row in accounts.items():
        if row["parent"]:
            children.setdefault(row["parent"], []).append(code)
    aggregate = {}
    for code in accounts:
        subtree, stack = [code], list(children.get(code, []))
        while stack:
            child = stack.pop()
            subtree.append(child)
            stack.extend(children.get(child, []))
        aggregate[code] = {key: sum(direct[item][key] for item in subtree)
                           for key in ("opening_net", "period_debit", "period_credit", "closing_net")}
    plan = resolve_mapping(template, "balance_sheet", accounts, direct, required_accounts=tuple(
        code for code, entry in opening.items() if entry["debit_cents"] or entry["credit_cents"]))
    opening_complete = (bool(case.get("opening")) and set(opening) == set(accounts)
                        and not plan.issues)
    period = case["company"]["book"]["period"]
    flags = annual_column_flags(date.fromisoformat(period["start"]),
                                date.fromisoformat(period["end"]),
                                opening_complete=opening_complete, activity_complete=True)
    book_id = case["case_id"]
    return ReportState(
        book_id=book_id, period=period, accounts=accounts, opening=opening, direct=direct,
        aggregate=aggregate, vouchers=tuple(vouchers), counts={}, flags=flags, diagnostics=(),
        template=template, has_draft_vouchers=any(row["status"] == "draft" for row in case["case_businesses"]),
        state_digest=build_state_digest(
            template=template, book_id=book_id, period=period, accounts=accounts,
            opening=opening, vouchers=tuple(vouchers),
            annual_evidence={"businesses": None, "has_drafts": False, "has_late_ready": False},
            flags=flags),
    )


def expanded(amounts):
    """把稀疏预期展开为全部 28 项；未列出的金额项为真实零。"""
    return {item: cents((amounts or {}).get(item, "0.00")) for item in ITEMS}


class GoldenBalanceSheetTests(SimpleTestCase):
    def test_all_cases_match_every_expanded_item(self):
        cases = load_cases()
        self.assertEqual(len(cases), 19)
        for case in cases:
            with self.subTest(case=case["case_id"]):
                sheet = calculate_balance_sheet(fixture_state(case))
                expected = case["expected"]
                year_open = expected["availability"]["year_opening"]["available"]
                self.assertEqual(sheet.year_opening.available, year_open)
                self.assertEqual(sheet.blocked, expected["blocking"]["balance_sheet"])
                self.assertEqual([item.id for item in sheet.items], list(ITEMS))
                for column, key in (("closing", "closing"), ("year_opening", "year_opening")):
                    expected_amounts = expected["balance_sheet"]["amounts"][key]
                    wanted = expanded(expected_amounts) if expected_amounts is not None else None
                    for item in sheet.items:
                        amount = getattr(item, f"{column}_cents")
                        if wanted is None:
                            self.assertIsNone(amount, f"{case['case_id']} {column} {item.id}")
                        else:
                            self.assertEqual(amount, wanted[item.id],
                                             f"{case['case_id']} {column} {item.id}")
                if not sheet.blocked:
                    self._assert_formulas(sheet)
                    self._assert_contributions(sheet)

    def _assert_formulas(self, sheet):
        formulas = {item: terms for _, item, terms in sheet.closing.formulas}
        self.assertEqual(set(formulas), set(FORMULAS))
        for item, terms in formulas.items():
            total = sum(sign * amount for _, sign, amount in terms)
            self.assertEqual(total, sheet.amount(item))

    def _assert_contributions(self, sheet):
        for column in (sheet.closing, sheet.year_opening):
            if not column.available:
                continue
            for item in ITEMS:
                if item in FORMULAS:
                    continue
                rows = [row for row in column.contributions if row.item == item]
                self.assertEqual(sum(row.amount_cents for row in rows), column.amounts[item])

    def test_legal_loss_and_blocked_reports_are_expressed_as_numbers_or_nulls(self):
        cases = {case["case_id"]: case for case in load_cases()}
        loss = calculate_balance_sheet(fixture_state(cases["K0-G05"]))
        self.assertFalse(loss.blocked)
        self.assertEqual(loss.amount("BS_UNDISTRIBUTED_PROFIT"), -8000000)
        self.assertIn("C14c", [row.code for row in loss.diagnostics])
        blocked = calculate_balance_sheet(fixture_state(cases["K0-S04"]))
        self.assertTrue(blocked.blocked)
        self.assertIsNone(blocked.amount("BS_TOTAL_ASSETS"))
        self.assertIn("C04", [row.code for row in blocked.diagnostics])
        missing = calculate_balance_sheet(fixture_state(cases["K0-S12"]))
        self.assertTrue(missing.blocked)
        self.assertTrue({"C19c", "C20"} <= {row.code for row in missing.diagnostics})

    def test_case_seven_blocks_only_the_income_statement_side(self):
        case = {row["case_id"]: row for row in load_cases()}["K0-G07"]
        sheet = calculate_balance_sheet(fixture_state(case))
        self.assertFalse(sheet.blocked)
        self.assertEqual(sheet.amount("BS_TOTAL_ASSETS"), 8000000)
        self.assertEqual(sheet.amount("BS_UNDISTRIBUTED_PROFIT"), 3000000)


class BalanceTraceTests(SimpleTestCase):
    def sheet(self, case_id):
        case = {row["case_id"]: row for row in load_cases()}[case_id]
        state = fixture_state(case)
        return state, calculate_balance_sheet(state)

    def test_receivables_reclass_and_fixed_asset_contra_are_traceable(self):
        state, sheet = self.sheet("K0-G04")
        receivable = trace_balance_sheet(sheet, state, "BS_ACCOUNTS_RECEIVABLE")
        self.assertEqual(receivable.amount_cents, 1500000)
        rows = {row.code: row for row in receivable.accounts}
        self.assertEqual(rows["2203"].amount_cents, 1500000)
        self.assertEqual(rows["1122"].amount_cents, 0)
        self.assertEqual(rows["1122"].excluded_cents, -2000000)
        self.assertEqual(rows["1122"].condition, "debit_balance")
        self.assertTrue(any("重分类" in note for note in receivable.notes))
        fixed = trace_balance_sheet(sheet, state, "BS_FIXED_ASSETS")
        self.assertEqual(fixed.amount_cents, 38000000)
        self.assertEqual({row.code for row in fixed.accounts}, {"1601", "1602"})
        self.assertEqual({row.code: row.amount_cents for row in fixed.accounts},
                         {"1601": 50000000, "1602": -12000000})
        self.assertTrue(any("备抵" in note for note in fixed.notes))

    def test_undistributed_profit_composition_uses_one_formula(self):
        state, sheet = self.sheet("K0-G03")
        trace = trace_balance_sheet(sheet, state, "BS_UNDISTRIBUTED_PROFIT")
        self.assertEqual(trace.amount_cents, 31350000)
        amounts = {row.code: row.amount_cents for row in trace.accounts}
        self.assertEqual(amounts.get("4103"), 28350000)
        self.assertEqual(amounts.get("4104"), 3000000)
        self.assertTrue(any("未分配利润 = " in note for note in trace.notes))
        self.assertEqual(trace.voucher_count, 11)

    def test_year_opening_column_uses_opening_balances_without_vouchers(self):
        state, sheet = self.sheet("K0-S01")
        trace = trace_balance_sheet(sheet, state, "BS_CASH", column="year_opening")
        self.assertEqual(trace.amount_cents, 10500000)
        self.assertEqual(trace.voucher_count, 0)
        self.assertTrue(all(not row.vouchers for row in trace.accounts))
        self.assertTrue(any("期初余额" in note for note in trace.notes))

    def test_totals_reference_template_subitems(self):
        state, sheet = self.sheet("K0-G01")
        trace = trace_balance_sheet(sheet, state, "BS_TOTAL_CURRENT_ASSETS")
        self.assertEqual(trace.amount_cents, 74600000)
        self.assertEqual({term.item_id for term in trace.terms},
                         {"BS_CASH", "BS_NOTES_RECEIVABLE", "BS_ACCOUNTS_RECEIVABLE",
                          "BS_PREPAYMENTS", "BS_OTHER_RECEIVABLES", "BS_INVENTORY",
                          "BS_OTHER_CURRENT_ASSETS"})
        self.assertEqual(sum(term.sign * term.amount_cents for term in trace.terms), trace.amount_cents)
        self.assertEqual(trace.accounts, ())

    def test_unavailable_blocked_and_stale_requests_are_refused(self):
        state, sheet = self.sheet("K0-G08")
        with self.assertRaises(BalanceTraceError) as caught:
            trace_balance_sheet(sheet, state, "BS_CASH", column="year_opening")
        self.assertEqual(caught.exception.code, "column_unavailable")
        blocked_state, blocked_sheet = self.sheet("K0-S04")
        with self.assertRaises(BalanceTraceError) as caught:
            trace_balance_sheet(blocked_sheet, blocked_state, "BS_CASH")
        self.assertEqual(caught.exception.code, "report_blocked")
        stale = "sha256:" + "0" * 64
        with self.assertRaises(BalanceTraceError) as caught:
            trace_balance_sheet(sheet, state, "BS_CASH", state_digest=stale)
        self.assertEqual(caught.exception.code, "report_state_changed")
        with self.assertRaises(BalanceTraceError) as caught:
            trace_balance_sheet(sheet, state, "BS_UNKNOWN")
        self.assertEqual(caught.exception.code, "unknown_item")

    def test_voucher_display_is_capped_at_200_without_changing_the_amount(self):
        state = _many_voucher_state(250)
        sheet = calculate_balance_sheet(state)
        trace = trace_balance_sheet(sheet, state, "BS_CASH")
        self.assertEqual(trace.amount_cents, 25000)
        self.assertEqual(trace.voucher_count, 250)
        self.assertTrue(trace.truncated)
        self.assertEqual(len(trace.accounts), 1)
        self.assertEqual(len(trace.accounts[0].vouchers), 200)
        self.assertTrue(any("仅展示前 200 张" in note for note in trace.notes))


def _many_voucher_state(count):
    template = load_template()
    accounts = {
        "1002": {"name": "银行存款", "kind": "asset", "normal_side": "debit",
                 "parent": None, "postable": True},
        "4001": {"name": "实收资本", "kind": "equity", "normal_side": "credit",
                 "parent": None, "postable": True},
    }
    opening = {code: {"debit_cents": 0, "credit_cents": 0} for code in accounts}
    vouchers = tuple({
        "id": f"CAP-{index:04}", "number": f"CAP-{index:04}", "date": "2026-01-10",
        "created_at": "2026-01-10T00:00:00", "revision": 0, "memo": "容量测试",
        "business_id": f"BIZ-{index:04}",
        "lines": (
            {"id": f"CAP-{index:04}-1", "position": 1, "account_code": "1002",
             "debit_cents": 100, "credit_cents": 0},
            {"id": f"CAP-{index:04}-2", "position": 2, "account_code": "4001",
             "debit_cents": 0, "credit_cents": 100},
        ),
    } for index in range(count))
    direct = {
        "1002": {"opening_net": 0, "period_debit": 100 * count, "period_credit": 0,
                 "closing_net": 100 * count},
        "4001": {"opening_net": 0, "period_debit": 0, "period_credit": 100 * count,
                 "closing_net": -100 * count},
    }
    aggregate = {code: dict(row) for code, row in direct.items()}
    period = {"start": "2026-01-01", "end": "2026-01-31"}
    flags = annual_column_flags(date(2026, 1, 1), date(2026, 1, 31),
                                opening_complete=True, activity_complete=True)
    return ReportState(
        book_id="CAPACITY", period=period, accounts=accounts, opening=opening, direct=direct,
        aggregate=aggregate, vouchers=vouchers, counts={}, flags=flags, diagnostics=(),
        template=template,
        state_digest=build_state_digest(
            template=template, book_id="CAPACITY", period=period, accounts=accounts,
            opening=opening, vouchers=vouchers,
            annual_evidence={"businesses": None, "has_drafts": False, "has_late_ready": False},
            flags=flags),
    )


G08_VOUCHERS = (
    ("G08-001", "2026-07-05", "销售收现", [("1002", 5000000, 0), ("6001", 0, 5000000)]),
    ("G08-002", "2026-07-10", "结转销售成本", [("6401", 3000000, 0), ("1405", 0, 3000000)]),
    ("G08-003", "2026-07-31", "结转收入", [("6001", 5000000, 0), ("4103", 0, 5000000)]),
    ("G08-004", "2026-07-31", "结转成本", [("4103", 3000000, 0), ("6401", 0, 3000000)]),
)
G08_ACCOUNTS = (
    ("1002", "银行存款", "asset", "debit"),
    ("1405", "库存商品", "asset", "debit"),
    ("4001", "实收资本", "equity", "credit"),
    ("4103", "本年利润", "equity", "credit"),
    ("6001", "主营业务收入", "income", "credit"),
    ("6401", "主营业务成本", "expense", "debit"),
)


def yuan(cents_value):
    return f"{Decimal(cents_value) / 100:.2f}"


class RealLedgerBalanceSheetTests(TestCase):
    """用真实动态账套模型与已校验凭证入口运行账例八。"""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("bs_real_owner")
        cls.resource, cls.source = source_case(cls.owner, "BS-G08", debit_code="1002",
                                               credit_code="4001", amount="40000.00")
        source = cls.source
        source.company.update(period_start="2026-07-01", period_end="2026-07-31")
        source.accounts = [{"code": code, "name": name, "kind": kind, "normal_side": side}
                           for code, name, kind, side in G08_ACCOUNTS]
        source.opening_balances = [
            {"account": "1002", "debit": "10000.00"},
            {"account": "1405", "debit": "30000.00"},
            {"account": "4001", "credit": "40000.00"},
            {"account": "4103", "debit": "0.00"},
            {"account": "6001", "debit": "0.00"},
            {"account": "6401", "debit": "0.00"},
        ]
        source.transactions[0]["date"] = "2026-07-05"
        source.source_documents[0]["fields"]["date"] = "2026-07-05"
        source.save(update_fields=["company", "accounts", "opening_balances",
                                   "transactions", "source_documents"])
        cls.book = initialize_book(cls.owner, cls.resource.pk, uuid4(),
                                   draft_revision=cls.resource.revision)
        business = source.transactions[0]["id"]
        document = source.source_documents[0]["id"]
        for number, day, memo, lines in G08_VOUCHERS:
            create_voucher(cls.owner, cls.book.pk, uuid4(), {
                "number": number, "date": day, "business_id": business, "memo": memo,
                "document_ids": [document],
                "lines": [({"account": code, "debit": yuan(debit)} if debit
                           else {"account": code, "credit": yuan(credit)})
                          for code, debit, credit in lines],
            }, ready=True)

    def read_state(self):
        return load_report_state(self.owner, self.book.pk)

    def test_report_state_and_balance_sheet_use_one_snapshot(self):
        with CaptureQueriesContext(connection) as capture:
            state = self.read_state()
        selects = [query for query in capture if query["sql"].lower().startswith("select")]
        snapshot = [query for query in selects if "teaching_casecontent" in query["sql"].lower()]
        joins = [query for query in selects if "teaching_dynamicvoucherline" in query["sql"].lower()]
        self.assertEqual(len(snapshot), 2)
        self.assertEqual(len(joins), 1)
        self.assertEqual(len(selects), 6)
        self.assertFalse(state.flags["year_opening_available"])
        self.assertEqual(state.flags["year_opening_reason"], "period_not_start_from_january")
        self.assertEqual(state.direct["1002"]["closing_net"], 6000000)
        with CaptureQueriesContext(connection) as calculation:
            sheet = calculate_balance_sheet(state)
        self.assertEqual(len(calculation), 0)
        self.assertFalse(sheet.blocked)
        self.assertEqual([item.id for item in sheet.items], list(ITEMS))
        self.assertEqual(sheet.amount("BS_CASH"), 6000000)
        self.assertEqual(sheet.amount("BS_TOTAL_ASSETS"), 6000000)
        self.assertEqual(sheet.amount("BS_TOTAL_LIABILITIES"), 0)
        self.assertEqual(sheet.amount("BS_TOTAL_EQUITY"), 6000000)
        self.assertEqual(sheet.amount("BS_UNDISTRIBUTED_PROFIT"), 2000000)
        self.assertEqual(sheet.amount("BS_TOTAL_LIABILITIES_AND_EQUITY"), 6000000)
        self.assertIsNone(sheet.amount("BS_CASH", "year_opening"))
        with CaptureQueriesContext(connection) as tracing:
            trace = trace_balance_sheet(sheet, state, "BS_CASH", state_digest=state.state_digest)
        self.assertEqual(len(tracing), 0)
        self.assertEqual(trace.amount_cents, 6000000)
        self.assertEqual(trace.voucher_count, 1)
        self.assertEqual(trace.state_digest, state.state_digest)

    def test_every_item_is_reachable_without_extra_queries(self):
        state = self.read_state()
        sheet = calculate_balance_sheet(state)
        with CaptureQueriesContext(connection) as tracing:
            for item_id in ITEMS:
                trace_balance_sheet(sheet, state, item_id)
        self.assertEqual(len(tracing), 0)
