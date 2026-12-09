from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from decimal import Decimal
from threading import Barrier, Event
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, connections
from django.db.models.deletion import ProtectedError
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext

from .dynamic_ledgers import (
    MAX_LEDGER_ENTRIES, MAX_LEDGER_LINES, MAX_LEDGER_VOUCHERS, _cents, money, read_ledger_source,
)
from .dynamic_vouchers import create_voucher, reopen_voucher, update_voucher
from .models import CaseAssessment, CaseContent, DynamicVoucher, DynamicVoucherLine
from .test_accounting_books import source_case, teacher
from .test_dynamic_vouchers import new_book, payload_for

BALANCED = [{"account": "1002", "debit": "100.00"}, {"account": "4001", "credit": "100.00"}]
CHART = [
    {"code": "1000", "name": "资产", "kind": "asset", "normal_side": "debit"},
    {"code": "1001", "name": "流动资产", "kind": "asset", "normal_side": "debit", "parent_code": "1000"},
    {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit", "parent_code": "1001"},
    {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
]
CHART_OPENING = [
    {"account": "1000", "debit": "100.00"},
    {"account": "1001", "debit": "50.00"},
    {"account": "1002", "debit": "10.00"},
    {"account": "4001", "credit": "160.00"},
]


def code_of(exc, field="book"):
    return exc.error_dict[field][0].code


def params_of(exc, field="book"):
    return exc.error_dict[field][0].params


def fingerprint():
    return "0" * 64


class LedgerReadTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("ledger_owner")
        cls.other = teacher("ledger_other_teacher")
        cls.student = get_user_model().objects.create_user("ledger_student")
        cls.inactive = get_user_model().objects.create_user("ledger_inactive", is_active=False)
        cls.resource, cls.source = source_case(cls.owner, "LEDGER-01")
        cls.book = new_book(cls.owner, cls.resource)

    def create(self, **changes):
        payload = payload_for(self.source, **changes)
        return create_voucher(self.owner, self.book.pk, uuid4(), payload, ready=True)

    def read(self, code="1002", **kwargs):
        return read_ledger_source(self.owner, self.book.pk, code, **kwargs)

    def damaged_voucher(self, *, number="DZ-BAD", voucher_date=date(2026, 12, 10), lines):
        voucher = DynamicVoucher.objects.create(
            book=self.book, number=number, date=voucher_date, business_id=uuid4(),
            memo="损坏凭证", status=DynamicVoucher.Status.READY, revision=1,
            request_key=uuid4(), creation_fingerprint=fingerprint(),
        )
        DynamicVoucherLine.objects.bulk_create([
            DynamicVoucherLine(voucher=voucher, position=index, **line)
            for index, line in enumerate(lines, 1)
        ])
        return voucher

    def test_internal_voucher_fields_cover_the_integrity_contract(self):
        self.create()
        voucher = self.read()["vouchers"][0]
        self.assertEqual(set(voucher), {"id", "number", "date", "revision", "created_at",
                                        "memo", "business_id", "lines"})
        self.assertEqual(set(voucher["lines"][0]), {"id", "position", "account_code",
                                                    "debit_cents", "credit_cents"})
        self.assertIsNotNone(voucher["business_id"])

    def test_success_returns_validated_source_without_balances(self):
        self.create()
        result = self.read()
        self.assertEqual(result["book"]["id"], str(self.book.pk))
        self.assertEqual(result["book"]["period"], {"start": date(2026, 12, 1), "end": date(2026, 12, 31)})
        self.assertEqual(result["account"], {"code": "1002", "name": "借方科目", "kind": "asset",
                                             "normal_side": "debit", "postable": True})
        self.assertEqual(result["range"], {"start": date(2026, 12, 1), "end": date(2026, 12, 31),
                                           "defaulted": True})
        self.assertEqual(result["opening"], {"debit_cents": 500000, "credit_cents": 0})
        self.assertEqual(result["parent_openings"], [])
        self.assertEqual(result["counts"], {"rows": 4, "vouchers": 1, "lines": 4, "entries": 2})
        self.assertEqual(len(result["vouchers"]), 1)
        self.assertEqual([line["debit_cents"] for line in result["vouchers"][0]["lines"]
                          if line["account_code"] == "1002"], [10, 20])
        for forbidden in ("closing_balance", "totals", "warnings", "range_opening_balance"):
            self.assertNotIn(forbidden, result)

    def test_anonymous_and_inactive_actors_short_circuit_without_queries(self):
        for actor, label in ((AnonymousUser(), "匿名"), (self.inactive, "停用")):
            with self.subTest(actor=label), CaptureQueriesContext(connection) as queries:
                with self.assertRaisesMessage(PermissionDenied, "仅教师可以初始化及访问自有案例账套。"):
                    read_ledger_source(actor, self.book.pk, "1002")
                self.assertEqual(len(queries.captured_queries), 0)

    def test_student_and_other_teacher_are_denied_with_expected_sql_counts(self):
        with CaptureQueriesContext(connection) as queries:
            with self.assertRaisesMessage(PermissionDenied, "仅教师可以初始化及访问自有案例账套。"):
                read_ledger_source(self.student, self.book.pk, "1002")
        self.assertEqual(len(queries.captured_queries), 1)

        with CaptureQueriesContext(connection) as queries:
            with self.assertRaisesMessage(PermissionDenied, "无法访问该动态账套。"):
                read_ledger_source(self.other, self.book.pk, "1002")
        self.assertEqual(len(queries.captured_queries), 2)

        with CaptureQueriesContext(connection) as queries:
            with self.assertRaisesMessage(PermissionDenied, "无法访问该动态账套。"):
                read_ledger_source(self.owner, "not-a-uuid", "1002")
        self.assertEqual(len(queries.captured_queries), 2)

    def test_validation_failures_before_the_voucher_read_use_three_selects(self):
        with CaptureQueriesContext(connection) as queries:
            with self.assertRaises(ValidationError):
                self.read(start_date=date(2026, 11, 30))
        self.assertEqual(len(queries.captured_queries), 3)

        with CaptureQueriesContext(connection) as queries:
            with self.assertRaises(ValidationError):
                self.read("9999")
        self.assertEqual(len(queries.captured_queries), 3)

        original = CaseContent.objects.filter(book=self.book).values_list("accounts", flat=True).get()
        try:
            CaseContent.objects.filter(book=self.book).update(accounts=[])
            with CaptureQueriesContext(connection) as queries:
                with self.assertRaises(ValidationError):
                    self.read()
            self.assertEqual(len(queries.captured_queries), 3)
        finally:
            CaseContent.objects.filter(book=self.book).update(accounts=original)

    def test_missing_snapshot_reports_book_snapshot_missing(self):
        snapshot = CaseContent.objects.get(book=self.book)
        snapshot.document_attachments.all().delete()
        CaseAssessment.objects.filter(content=snapshot).delete()
        snapshot.delete()
        with CaptureQueriesContext(connection) as queries:
            with self.assertRaises(ValidationError) as caught:
                self.read()
        self.assertEqual(code_of(caught.exception), "book_snapshot_missing")
        self.assertEqual(len(queries.captured_queries), 3)

    def test_damaged_snapshot_variants_are_rejected_with_reason(self):
        cases = [
            ("科目表不是列表", {"accounts": {}}),
            ("科目编码重复", {"accounts": [
                {"code": "1002", "name": "A", "kind": "asset", "normal_side": "debit"},
                {"code": "1002", "name": "B", "kind": "asset", "normal_side": "debit"},
            ]}),
            ("科目类型无效", {"accounts": [
                {"code": "1002", "name": "A", "kind": "unknown", "normal_side": "debit"},
            ]}),
            ("父级不存在", {"accounts": [
                {"code": "1002", "name": "A", "kind": "asset", "normal_side": "debit", "parent_code": "9999"},
            ]}),
            ("自引用", {"accounts": [
                {"code": "1002", "name": "A", "kind": "asset", "normal_side": "debit", "parent_code": "1002"},
            ]}),
            ("循环引用", {"accounts": [
                {"code": "A", "name": "A", "kind": "asset", "normal_side": "debit", "parent_code": "B"},
                {"code": "B", "name": "B", "kind": "asset", "normal_side": "debit", "parent_code": "A"},
            ]}),
            ("期初科目不存在", {"opening_balances": [{"account": "9999", "debit": "1.00"}]}),
            ("期初科目重复", {"opening_balances": [
                {"account": "1002", "debit": "1.00"},
                {"account": "1002", "credit": "1.00"},
            ]}),
            ("期初不平衡", {"opening_balances": [{"account": "1002", "debit": "2.00"}]}),
            ("期初双边", {"opening_balances": [
                {"account": "1002", "debit": "1.00", "credit": "1.00"},
            ]}),
            ("期初精度", {"opening_balances": [{"account": "1002", "debit": "1.005"}]}),
            ("期间无效", {"company": {"period_start": "2026-12-31", "period_end": "2026-12-01"}}),
        ]
        for label, changes in cases:
            with self.subTest(case=label):
                original = CaseContent.objects.filter(book=self.book).values(*changes).get()
                try:
                    CaseContent.objects.filter(book=self.book).update(**changes)
                    with self.assertRaises(ValidationError) as caught:
                        self.read()
                    self.assertEqual(code_of(caught.exception), "ledger_snapshot_damaged")
                    self.assertTrue(params_of(caught.exception)["reason"])
                finally:
                    CaseContent.objects.filter(book=self.book).update(**original)

    def test_range_defaults_and_flags(self):
        cases = [
            ({}, {"start": date(2026, 12, 1), "end": date(2026, 12, 31), "defaulted": True}),
            ({"start_date": date(2026, 12, 10)},
             {"start": date(2026, 12, 10), "end": date(2026, 12, 31), "defaulted": True}),
            ({"end_date": date(2026, 12, 20)},
             {"start": date(2026, 12, 1), "end": date(2026, 12, 20), "defaulted": True}),
            ({"start_date": date(2026, 12, 1), "end_date": date(2026, 12, 31)},
             {"start": date(2026, 12, 1), "end": date(2026, 12, 31), "defaulted": False}),
            ({"start_date": "", "end_date": ""},
             {"start": date(2026, 12, 1), "end": date(2026, 12, 31), "defaulted": True}),
            ({"start_date": date(2026, 12, 15), "end_date": date(2026, 12, 15)},
             {"start": date(2026, 12, 15), "end": date(2026, 12, 15), "defaulted": False}),
        ]
        for kwargs, expected in cases:
            with self.subTest(kwargs=kwargs):
                self.assertEqual(self.read(**kwargs)["range"], expected)

    def test_date_parameters_are_validated_with_field_codes(self):
        cases = [
            ({"start_date": date(2026, 11, 30)}, "start_date", "date_out_of_period"),
            ({"end_date": date(2027, 1, 1)}, "end_date", "date_out_of_period"),
            ({"start_date": date(2026, 12, 20), "end_date": date(2026, 12, 10)}, "end_date", "date_range_invalid"),
            ({"start_date": datetime(2026, 12, 1, 0, 0)}, "start_date", "date_invalid"),
            ({"end_date": datetime(2026, 12, 31, 23, 59)}, "end_date", "date_invalid"),
            ({"start_date": 20261201}, "start_date", "date_invalid"),
            ({"start_date": "2026/12/01"}, "start_date", "date_invalid"),
            ({"start_date": "20261201"}, "start_date", "date_invalid"),
            ({"start_date": " 2026-12-01"}, "start_date", "date_invalid"),
            ({"end_date": "2026-12-01T00:00:00"}, "end_date", "date_invalid"),
            ({"end_date": "2026-02-30"}, "end_date", "date_invalid"),
        ]
        for kwargs, field, code in cases:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValidationError) as caught:
                    self.read(**kwargs)
                self.assertEqual(code_of(caught.exception, field), code)

    def test_account_lookup_is_exact_and_rejects_parents(self):
        with self.assertRaises(ValidationError) as caught:
            self.read("9999")
        self.assertEqual(code_of(caught.exception, "account_code"), "account_not_found")

        for value in ("", None, 1002):
            with self.subTest(value=value), self.assertRaises(ValidationError) as caught:
                self.read(value)
            self.assertEqual(code_of(caught.exception, "account_code"), "account_code_invalid")

        resource, _ = source_case(self.owner, code="LEDGER-LOWER", debit_code="bank", credit_code="capital")
        book = new_book(self.owner, resource)
        with self.assertRaises(ValidationError) as caught:
            read_ledger_source(self.owner, book.pk, "BANK")
        self.assertEqual(code_of(caught.exception, "account_code"), "account_not_found")
        self.assertEqual(read_ledger_source(self.owner, book.pk, "bank")["account"]["code"], "bank")

    def test_only_ready_vouchers_are_counted(self):
        create_voucher(self.owner, self.book.pk, uuid4(),
                       payload_for(self.source, number="DZ-DRAFT", lines=BALANCED), ready=False)
        self.assertEqual(self.read()["counts"], {"rows": 0, "vouchers": 0, "lines": 0, "entries": 0})
        self.create(number="DZ-READY", lines=BALANCED)
        self.assertEqual(self.read()["counts"], {"rows": 2, "vouchers": 1, "lines": 2, "entries": 1})

    def test_zero_line_ready_voucher_is_damaged_without_phantom_lines(self):
        DynamicVoucher.objects.create(
            book=self.book, number="DZ-ZERO", date=date(2026, 12, 10), business_id=uuid4(),
            memo="零分录", status=DynamicVoucher.Status.READY, revision=1,
            request_key=uuid4(), creation_fingerprint=fingerprint(),
        )
        with self.assertRaises(ValidationError) as caught:
            self.read()
        inner = caught.exception.error_dict["book"][0]
        self.assertEqual(inner.code, "ledger_damaged_voucher")
        self.assertIn("至少需要两行分录", inner.message)

    def test_unbalanced_voucher_reports_difference(self):
        self.damaged_voucher(lines=[
            {"account_code": "1002", "debit": Decimal("100.00")},
            {"account_code": "4001", "credit": Decimal("90.00")},
        ])
        with self.assertRaises(ValidationError) as caught:
            self.read()
        inner = caught.exception.error_dict["book"][0]
        self.assertEqual(inner.code, "ledger_unbalanced_voucher")
        self.assertEqual(inner.params["difference"], "10.00")

    def test_voucher_line_anomalies_are_damaged(self):
        cases = [
            ("未知科目", [
                {"account_code": "1002", "debit": Decimal("1.00")},
                {"account_code": "NOPE", "credit": Decimal("1.00")},
            ]),
            ("两边皆空", [
                {"account_code": "1002", "debit": Decimal("1.00")},
                {"account_code": "4001", "credit": Decimal("1.00")},
                {"account_code": "1002"},
            ]),
            ("单行", [{"account_code": "1002", "debit": Decimal("1.00")}]),
        ]
        for label, lines in cases:
            with self.subTest(case=label):
                voucher = self.damaged_voucher(number=f"DZ-{label}", lines=lines)
                with self.assertRaises(ValidationError) as caught:
                    self.read()
                self.assertEqual(code_of(caught.exception), "ledger_damaged_voucher")
                DynamicVoucher.objects.filter(pk=voucher.pk).delete()

    def test_line_count_above_write_limit_is_damaged(self):
        lines = [{"account_code": "1002", "debit": Decimal("1.00")} for _ in range(31)]
        self.damaged_voucher(number="DZ-31", lines=lines)
        with self.assertRaises(ValidationError) as caught:
            self.read()
        inner = caught.exception.error_dict["book"][0]
        self.assertEqual(inner.code, "ledger_damaged_voucher")
        self.assertEqual(inner.params["limit"], 30)
        self.assertEqual(inner.params["actual"], 31)

    def test_voucher_before_period_start_is_damaged(self):
        self.damaged_voucher(number="DZ-EARLY", voucher_date=date(2026, 11, 30), lines=[
            {"account_code": "1002", "debit": Decimal("1.00")},
            {"account_code": "4001", "credit": Decimal("1.00")},
        ])
        with self.assertRaises(ValidationError) as caught:
            self.read()
        self.assertEqual(code_of(caught.exception), "ledger_damaged_voucher")
        self.assertIn("早于", params_of(caught.exception)["reason"])

    def test_vouchers_after_query_end_are_out_of_scope(self):
        self.create(number="DZ-OK", lines=BALANCED)
        self.damaged_voucher(number="DZ-LATE", voucher_date=date(2026, 12, 25), lines=[
            {"account_code": "1002", "debit": Decimal("100.00")},
            {"account_code": "4001", "credit": Decimal("90.00")},
        ])
        early = self.read(end_date=date(2026, 12, 15))
        self.assertEqual(early["counts"]["vouchers"], 1)
        with self.assertRaises(ValidationError) as caught:
            self.read(end_date=date(2026, 12, 31))
        self.assertEqual(code_of(caught.exception), "ledger_unbalanced_voucher")

    def test_source_edits_do_not_change_the_book_snapshot(self):
        self.source.opening_balances[0]["debit"] = "9999.00"
        self.source.company["name"] = "后来编辑的来源"
        self.source.save(update_fields=["opening_balances", "company"])
        result = self.read()
        self.assertEqual(result["opening"], {"debit_cents": 500000, "credit_cents": 0})
        self.assertEqual(result["book"]["period"]["start"], date(2026, 12, 1))

    def test_books_with_the_same_account_code_stay_isolated(self):
        self.create(number="DZ-1", lines=BALANCED)
        other_resource, other_source = source_case(self.owner, code="LEDGER-02")
        other_book = new_book(self.owner, other_resource)
        create_voucher(self.owner, other_book.pk, uuid4(),
                       payload_for(other_source, number="DZ-9", lines=BALANCED), ready=True)
        mine = self.read()
        theirs = read_ledger_source(self.owner, other_book.pk, "1002")
        self.assertEqual(mine["counts"]["vouchers"], 1)
        self.assertEqual(theirs["counts"]["vouchers"], 1)
        self.assertEqual(mine["vouchers"][0]["number"], "DZ-1")
        self.assertEqual(theirs["vouchers"][0]["number"], "DZ-9")
        self.assertNotEqual(mine["book"]["id"], theirs["book"]["id"])


class LedgerChartTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("ledger_chart_owner")

    def chart_book(self, opening, code="LEDGER-CHART"):
        resource, content = source_case(self.owner, code=code)
        content.accounts = CHART
        content.opening_balances = opening
        content.save(update_fields=["accounts", "opening_balances"])
        return new_book(self.owner, resource)

    def test_three_level_chart_rejects_middle_and_parent_nodes(self):
        book = self.chart_book(CHART_OPENING)
        for code in ("1000", "1001"):
            with self.subTest(code=code), self.assertRaises(ValidationError) as caught:
                read_ledger_source(self.owner, book.pk, code)
            self.assertEqual(code_of(caught.exception, "account_code"), "account_not_postable")
            self.assertIn("3B-2B", caught.exception.error_dict["account_code"][0].message)
        result = read_ledger_source(self.owner, book.pk, "1002")
        self.assertEqual(result["opening"], {"debit_cents": 1000, "credit_cents": 0})
        self.assertEqual(result["account"]["code"], "1002")

    def test_parent_openings_are_kept_and_not_allocated(self):
        book = self.chart_book(CHART_OPENING)
        result = read_ledger_source(self.owner, book.pk, "1002")
        self.assertEqual(result["parent_openings"], [
            {"code": "1000", "debit_cents": 10000, "credit_cents": 0},
            {"code": "1001", "debit_cents": 5000, "credit_cents": 0},
        ])
        self.assertEqual(result["opening"], {"debit_cents": 1000, "credit_cents": 0})

    def test_reverse_direction_parent_opening_is_preserved(self):
        book = self.chart_book([
            {"account": "1000", "credit": "30.00"},
            {"account": "1002", "debit": "30.00"},
        ], code="LEDGER-REVERSE")
        result = read_ledger_source(self.owner, book.pk, "1002")
        self.assertEqual(result["parent_openings"], [
            {"code": "1000", "debit_cents": 0, "credit_cents": 3000},
        ])
        self.assertEqual(result["opening"], {"debit_cents": 3000, "credit_cents": 0})

    def test_voucher_line_on_parent_account_is_damaged(self):
        book = self.chart_book(CHART_OPENING, code="LEDGER-PARENTLINE")
        DynamicVoucher.objects.create(
            book=book, number="DZ-P", date=date(2026, 12, 10), business_id=uuid4(),
            memo="父级记账", status=DynamicVoucher.Status.READY, revision=1,
            request_key=uuid4(), creation_fingerprint=fingerprint(),
        )
        voucher = DynamicVoucher.objects.get(book=book, number="DZ-P")
        DynamicVoucherLine.objects.bulk_create([
            DynamicVoucherLine(voucher=voucher, position=1, account_code="1000", debit=Decimal("1.00")),
            DynamicVoucherLine(voucher=voucher, position=2, account_code="4001", credit=Decimal("1.00")),
        ])
        with self.assertRaises(ValidationError) as caught:
            read_ledger_source(self.owner, book.pk, "1002")
        self.assertEqual(code_of(caught.exception), "ledger_damaged_voucher")
        self.assertIn("父级科目", params_of(caught.exception)["reason"])


class LedgerCapacityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("ledger_capacity_owner")
        cls.resource, cls.source = source_case(cls.owner, "LEDGER-CAP")
        cls.book = new_book(cls.owner, cls.resource)

    def create_many(self, count, lines=BALANCED):
        for index in range(count):
            create_voucher(self.owner, self.book.pk, uuid4(),
                           payload_for(self.source, number=f"DZ-{index:03d}", lines=lines), ready=True)

    def raw_voucher(self, number, lines):
        voucher = DynamicVoucher.objects.create(
            book=self.book, number=number, date=date(2026, 12, 10), business_id=uuid4(),
            memo="容量探针", status=DynamicVoucher.Status.READY, revision=1,
            request_key=uuid4(), creation_fingerprint=fingerprint(),
        )
        DynamicVoucherLine.objects.bulk_create([
            DynamicVoucherLine(voucher=voucher, position=index, **line)
            for index, line in enumerate(lines, 1)
        ])
        return voucher

    def zero_line(self, number):
        return self.raw_voucher(number, [])

    def limits(self, lines, vouchers):
        return patch.multiple(
            "teaching.dynamic_ledgers",
            MAX_LEDGER_LINES=lines,
            MAX_LEDGER_VOUCHERS=vouchers,
            MAX_JOIN_ROWS=lines + vouchers,
        )

    def read(self):
        return read_ledger_source(self.owner, self.book.pk, "1002")

    def error(self, **constraints):
        with self.limits(**constraints), self.assertRaises(ValidationError) as caught:
            self.read()
        return caught.exception.error_dict["book"][0]

    def test_real_entry_lines_at_the_limit_are_accepted(self):
        self.create_many(2)
        with self.limits(4, 10):
            result = self.read()
        self.assertEqual(result["counts"], {"rows": 4, "vouchers": 2, "lines": 4, "entries": 2})

    def test_placeholder_rows_are_not_counted_as_entry_lines(self):
        self.create_many(1)
        self.zero_line("DZ-Z1")
        self.zero_line("DZ-Z2")
        inner = self.error(lines=1, vouchers=10)
        self.assertEqual(inner.code, "ledger_capacity_exceeded")
        self.assertEqual(inner.params["scope"], "lines")
        self.assertEqual(inner.params["actual"], 2)
        self.assertFalse(inner.params["truncated"])

    def test_voucher_limit_is_rejected(self):
        self.create_many(2)
        inner = self.error(lines=100, vouchers=1)
        self.assertEqual(inner.params["scope"], "vouchers")
        self.assertEqual(inner.params["actual"], 2)
        self.assertFalse(inner.params["truncated"])

    def test_entry_limit_is_rejected(self):
        self.create_many(2)
        with patch("teaching.dynamic_ledgers.MAX_LEDGER_ENTRIES", 1), \
                self.assertRaises(ValidationError) as caught:
            self.read()
        inner = caught.exception.error_dict["book"][0]
        self.assertEqual(inner.params["scope"], "entries")
        self.assertEqual(inner.params["actual"], 2)

    def test_line_limit_is_checked_before_voucher_limit(self):
        self.create_many(2)
        inner = self.error(lines=3, vouchers=1)
        self.assertEqual(inner.params["scope"], "lines")
        self.assertEqual(inner.params["actual"], 4)

    def test_join_sentinel_with_placeholder_rows_reports_vouchers(self):
        for index in range(4):
            self.zero_line(f"DZ-Z{index}")
        inner = self.error(lines=1, vouchers=2)
        self.assertEqual(inner.code, "ledger_capacity_exceeded")
        self.assertEqual(inner.params["scope"], "vouchers")
        self.assertEqual(inner.params["actual"], 4)
        self.assertTrue(inner.params["truncated"])

    def test_truncated_last_voucher_is_never_used(self):
        self.create_many(1)
        self.raw_voucher("DZ-BIG", [
            {"account_code": "1002", "debit": Decimal("1.00")},
            {"account_code": "1002", "debit": Decimal("2.00")},
            {"account_code": "1002", "debit": Decimal("3.00")},
            {"account_code": "4001", "credit": Decimal("3.00")},
            {"account_code": "4001", "credit": Decimal("3.00")},
        ])
        inner = self.error(lines=3, vouchers=2)
        self.assertEqual(inner.params["scope"], "lines")
        self.assertEqual(inner.params["actual"], 6)
        self.assertTrue(inner.params["truncated"])
        self.assertEqual(inner.params["limit"], 3)
        self.assertEqual(inner.params["end"], "2026-12-31")

    def test_zero_line_voucher_below_capacity_reaches_integrity_checks(self):
        self.create_many(1)
        self.zero_line("DZ-EMPTY")
        with self.assertRaises(ValidationError) as caught:
            self.read()
        inner = caught.exception.error_dict["book"][0]
        self.assertEqual(inner.code, "ledger_damaged_voucher")
        self.assertIn("至少需要两行分录", inner.message)

    def test_capacity_error_exposes_limits_without_partial_results(self):
        self.create_many(1)
        with patch("teaching.dynamic_ledgers.MAX_LEDGER_ENTRIES", 0), \
                self.assertRaises(ValidationError) as caught:
            self.read()
        inner = caught.exception.error_dict["book"][0]
        self.assertEqual(inner.code, "ledger_capacity_exceeded")
        self.assertEqual(inner.params["limit"], 0)
        self.assertEqual(inner.params["actual"], 1)
        self.assertIn("%(actual)s", inner.message)


class LedgerContractTests(SimpleTestCase):
    def test_integer_cents_reject_sub_cent_values(self):
        self.assertEqual(_cents(Decimal("0.10")), 10)
        self.assertEqual(_cents(Decimal("0")), 0)
        self.assertIsNone(_cents(Decimal("1.005")))
        self.assertIsNone(_cents(Decimal("NaN")))
        self.assertIsNone(_cents(1.5))

    def test_money_is_signed_and_never_negative_zero(self):
        self.assertEqual(money(0), "0.00")
        self.assertEqual(money(-1), "-0.01")
        self.assertEqual(money(1999999999999980000), "19999999999999800.00")

    def test_published_capacity_constants_match_the_design(self):
        self.assertEqual((MAX_LEDGER_VOUCHERS, MAX_LEDGER_LINES, MAX_LEDGER_ENTRIES), (2000, 20000, 5000))


def is_ledger_select(sql):
    return sql.lstrip().upper().startswith("SELECT") and "teaching_dynamicvoucherline" in sql.lower()


class LedgerStatementTests(TransactionTestCase):
    def setUp(self):
        self.owner = teacher("ledger_sql_owner")
        self.resource, self.source = source_case(self.owner, "LEDGER-SQL")
        self.book = new_book(self.owner, self.resource)

    def create(self, number="DZ-001"):
        return create_voucher(self.owner, self.book.pk, uuid4(),
                              payload_for(self.source, number=number, lines=BALANCED), ready=True)

    def test_success_path_uses_four_selects_regardless_of_voucher_count(self):
        self.create(number="DZ-000")
        with CaptureQueriesContext(connection) as queries:
            read_ledger_source(self.owner, self.book.pk, "1002")
        self.assertEqual(len(queries.captured_queries), 4)
        self.assertTrue(all(item["sql"].lstrip().upper().startswith("SELECT")
                            for item in queries.captured_queries))
        self.assertEqual(sum(1 for item in queries.captured_queries
                             if "LEFT OUTER JOIN" in item["sql"]), 1)

        for index in range(1, 100):
            self.create(number=f"DZ-{index:03d}")
        with CaptureQueriesContext(connection) as queries:
            result = read_ledger_source(self.owner, self.book.pk, "1002")
        self.assertEqual(len(queries.captured_queries), 4)
        self.assertEqual(result["counts"]["vouchers"], 100)

    def test_thousand_vouchers_with_two_lines_stay_bounded(self):
        vouchers = [
            DynamicVoucher(
                id=uuid4(), book=self.book, number=f"DZ-{index:04d}", date=date(2026, 12, 10),
                business_id=uuid4(), memo="批量凭证", status=DynamicVoucher.Status.READY, revision=1,
                request_key=uuid4(), creation_fingerprint=fingerprint(),
            )
            for index in range(1000)
        ]
        DynamicVoucher.objects.bulk_create(vouchers, batch_size=500)
        lines = []
        for voucher in vouchers:
            lines.append(DynamicVoucherLine(voucher=voucher, position=1, account_code="1002",
                                            debit=Decimal("1.00")))
            lines.append(DynamicVoucherLine(voucher=voucher, position=2, account_code="4001",
                                            credit=Decimal("1.00")))
        DynamicVoucherLine.objects.bulk_create(lines, batch_size=1000)

        with CaptureQueriesContext(connection) as queries:
            result = read_ledger_source(self.owner, self.book.pk, "1002")
        self.assertEqual(len(queries.captured_queries), 4)
        self.assertEqual(result["counts"], {"rows": 2000, "vouchers": 1000, "lines": 2000, "entries": 1000})
        self.assertEqual(sum(line["debit_cents"] for voucher in result["vouchers"]
                             for line in voucher["lines"]), 100000)


class LedgerAuthorizationTests(TransactionTestCase):
    def setUp(self):
        self.owner = teacher("ledger_auth_owner")
        self.resource, self.source = source_case(self.owner, "LEDGER-AUTH")
        self.book = new_book(self.owner, self.resource)
        self.actor_id = self.owner.pk

    def read_during(self, mutate):
        reached, resume = Event(), Event()

        def reader():
            def gate(execute, sql, params, many, context):
                if sql.lstrip().upper().startswith("SELECT") and "teaching_casecontent" in sql.lower():
                    reached.set()
                    if not resume.wait(15):
                        raise TimeoutError("mutation did not finish")
                return execute(sql, params, many, context)

            try:
                actor = get_user_model().objects.get(pk=self.actor_id)
                with connection.execute_wrapper(gate):
                    return read_ledger_source(actor, self.book.pk, "1002")
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(reader)
            self.assertTrue(reached.wait(15), "read did not reach the snapshot statement")
            try:
                mutate()
            finally:
                resume.set()
            return pending.result(timeout=15)

    def test_group_removal_mid_read_only_affects_the_next_query(self):
        result = self.read_during(lambda: self.owner.groups.clear())
        self.assertEqual(result["counts"]["vouchers"], 0)
        actor = get_user_model().objects.get(pk=self.actor_id)
        with self.assertRaisesMessage(PermissionDenied, "仅教师可以初始化及访问自有案例账套。"):
            read_ledger_source(actor, self.book.pk, "1002")

    def test_deactivation_mid_read_only_affects_the_next_query(self):
        result = self.read_during(
            lambda: get_user_model().objects.filter(pk=self.actor_id).update(is_active=False))
        self.assertEqual(result["counts"]["vouchers"], 0)
        actor = get_user_model().objects.get(pk=self.actor_id)
        with self.assertRaisesMessage(PermissionDenied, "仅教师可以初始化及访问自有案例账套。"):
            read_ledger_source(actor, self.book.pk, "1002")

    def test_protect_blocks_book_resource_and_snapshot_deletion(self):
        snapshot = CaseContent.objects.get(book=self.book)
        with self.assertRaises(ProtectedError):
            self.book.delete()
        with self.assertRaises(ProtectedError):
            self.book.resource.delete()
        with self.assertRaises(ProtectedError):
            snapshot.delete()

    def test_snapshot_json_is_not_database_immutable(self):
        CaseContent.objects.filter(book=self.book).update(opening_balances=[
            {"account": "1002", "debit": "1.00", "credit": "0.00"},
            {"account": "4001", "debit": "0.00", "credit": "1.00"},
        ])
        result = read_ledger_source(self.owner, self.book.pk, "1002")
        self.assertEqual(result["opening"], {"debit_cents": 100, "credit_cents": 0})


class LedgerClosureTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("ledger_closure_owner")

    def test_leaf_net_plus_parent_direct_openings_closes_to_zero(self):
        resource, content = source_case(self.owner, code="LEDGER-CLOSURE")
        content.accounts = CHART
        content.opening_balances = CHART_OPENING
        content.save(update_fields=["accounts", "opening_balances"])
        book = new_book(self.owner, resource)
        create_voucher(self.owner, book.pk, uuid4(),
                       payload_for(content, number="DZ-1", lines=BALANCED), ready=True)
        result = read_ledger_source(self.owner, book.pk, "1002")

        snapshot = CaseContent.objects.get(book=book)
        parents = {row.get("parent_code") for row in snapshot.accounts}

        def cents(value):
            return int(Decimal(value or "0") * 100)

        def net(row):
            return cents(row.get("debit")) - cents(row.get("credit"))

        whole_book_opening = sum(net(row) for row in snapshot.opening_balances)
        leaf_opening = sum(net(row) for row in snapshot.opening_balances
                           if row["account"] not in parents)
        parent_opening = sum(net(row) for row in snapshot.opening_balances
                             if row["account"] in parents)
        line_net = sum(line["debit_cents"] - line["credit_cents"]
                       for voucher in result["vouchers"] for line in voucher["lines"])

        self.assertEqual(whole_book_opening, 0)
        self.assertEqual(line_net, 0)
        self.assertEqual(leaf_opening + line_net + parent_opening, 0)
        self.assertEqual([row["code"] for row in result["parent_openings"]], ["1000", "1001"])


class LedgerConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.owner = teacher("ledger_probe_owner")
        self.resource, self.source = source_case(self.owner, "LEDGER-PROBE")
        self.book = new_book(self.owner, self.resource)
        self.actor_id = self.owner.pk

    def create(self, lines=BALANCED, number="DZ-001"):
        return create_voucher(self.owner, self.book.pk, uuid4(),
                              payload_for(self.source, number=number, lines=lines), ready=True)

    def interleave(self, mutate):
        reached, resume = Event(), Event()
        probes = []

        def reader():
            def gate(execute, sql, params, many, context):
                if is_ledger_select(sql):
                    probes.append(sql)
                    reached.set()
                    if not resume.wait(15):
                        raise TimeoutError("writer did not finish")
                return execute(sql, params, many, context)

            try:
                actor = get_user_model().objects.get(pk=self.actor_id)
                with connection.execute_wrapper(gate):
                    return read_ledger_source(actor, self.book.pk, "1002")
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(reader)
            self.assertTrue(reached.wait(15), "ledger read did not reach the voucher statement")
            try:
                mutate()
            finally:
                resume.set()
            result = pending.result(timeout=15)
        self.assertEqual(len(probes), 1)
        self.assertIn("LEFT OUTER JOIN", probes[0])
        return result

    def test_read_during_update_sees_exactly_one_complete_revision(self):
        first = self.create()
        update_voucher(self.owner, self.book.pk, first["id"], 0, payload_for(self.source, lines=[
            {"account": "1002", "debit": "7.77"},
            {"account": "4001", "credit": "7.77"},
        ]), ready=True)

        def mutate():
            update_voucher(self.owner, self.book.pk, first["id"], 1, payload_for(self.source, lines=[
                {"account": "1002", "debit": "9.99"},
                {"account": "4001", "credit": "9.99"},
            ]), ready=True)

        result = self.interleave(mutate)
        self.assertEqual(result["counts"], {"rows": 2, "vouchers": 1, "lines": 2, "entries": 1})
        voucher = result["vouchers"][0]
        self.assertEqual((voucher["id"], voucher["revision"]), (str(first["id"]), 2))
        self.assertEqual([(line["account_code"], line["debit_cents"], line["credit_cents"])
                          for line in voucher["lines"]], [("1002", 999, 0), ("4001", 0, 999)])

    def test_read_during_reopen_excludes_the_draft_completely(self):
        first = self.create()

        def mutate():
            reopen_voucher(self.owner, self.book.pk, first["id"], 0)

        result = self.interleave(mutate)
        self.assertEqual(result["counts"], {"rows": 0, "vouchers": 0, "lines": 0, "entries": 0})
        self.assertEqual(result["vouchers"], [])

    def test_two_readers_observe_the_same_complete_source(self):
        self.create()
        barrier = Barrier(2)

        def reader():
            try:
                actor = get_user_model().objects.get(pk=self.actor_id)
                barrier.wait(15)
                return read_ledger_source(actor, self.book.pk, "1002")
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [future.result(timeout=15) for future in
                       (pool.submit(reader), pool.submit(reader))]
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0]["counts"]["lines"], 2)
