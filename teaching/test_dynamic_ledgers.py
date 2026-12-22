import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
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
    MAX_LEDGER_CENTS, MAX_LEDGER_ENTRIES, MAX_LEDGER_LINES, MAX_LEDGER_RESPONSE_BYTES,
    MAX_LEDGER_VOUCHERS, _calculate_account_ledger, _cents, _read_ledger_balances,
    check_response_size, ledger_balance, ledger_direction, ledger_response_body,
    ledger_warnings, money, read_account_ledger, read_ledger_source, serialize_cents,
)
from .dynamic_vouchers import (
    VoucherDiscarded, create_voucher, discard_draft, reopen_voucher, update_voucher,
)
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


def sample_source(rows, *, opening=(0, 0), start=date(2026, 12, 1), end=date(2026, 12, 31)):
    """Minimal already-validated `read_ledger_source` shape for the pure-calculation tests."""
    grouped = {}
    for row in rows:
        key = (row["number"], row["date"])
        voucher = grouped.setdefault(key, {
            "id": row.get("voucher_id", str(uuid4())),
            "number": row["number"],
            "date": row["date"],
            "revision": row.get("revision", 1),
            "created_at": row.get("created_at", datetime(2026, 12, 1, 9, 0)),
            "memo": row.get("memo", "摘要"),
            "business_id": str(uuid4()),
            "lines": [],
        })
        voucher["lines"].append({
            "id": str(uuid4()),
            "position": row["position"],
            "account_code": row.get("account", "1002"),
            "debit_cents": row.get("debit", 0),
            "credit_cents": row.get("credit", 0),
        })
    return {
        "book": {"id": "book-1", "period": {"start": date(2026, 12, 1), "end": date(2026, 12, 31)}},
        "account": {"code": "1002", "name": "银行存款", "kind": "asset",
                    "normal_side": "debit", "postable": True},
        "range": {"start": start, "end": end,
                  "defaulted": start == date(2026, 12, 1) and end == date(2026, 12, 31)},
        "opening": {"debit_cents": opening[0], "credit_cents": opening[1]},
        "parent_openings": [],
        "vouchers": list(grouped.values()),
        "counts": {},
    }


class LedgerBalanceMathTests(SimpleTestCase):
    def test_directions_and_signed_balances(self):
        cases = {
            0: ("0.00", "balanced", "0.00"),
            1: ("0.01", "debit", "0.01"),
            -1: ("-0.01", "credit", "0.01"),
            123456: ("1234.56", "debit", "1234.56"),
            -100000: ("-1000.00", "credit", "1000.00"),
        }
        for cents, (net, side, amount) in cases.items():
            with self.subTest(cents=cents):
                self.assertEqual(ledger_direction(cents), side)
                self.assertEqual(ledger_balance(cents),
                                 {"net": net, "side": side, "amount": amount})
                self.assertNotEqual(net, "-0.00")

    def test_serialization_ceiling_is_exact_and_symmetric(self):
        self.assertEqual(MAX_LEDGER_CENTS, 10 ** 19 - 1)
        self.assertEqual(serialize_cents(MAX_LEDGER_CENTS), "99999999999999999.99")
        self.assertEqual(serialize_cents(-MAX_LEDGER_CENTS), "-99999999999999999.99")
        for cents in (MAX_LEDGER_CENTS + 1, -(MAX_LEDGER_CENTS + 1), 10 ** 19):
            with self.subTest(cents=cents), self.assertRaises(ValidationError) as caught:
                serialize_cents(cents)
            self.assertEqual(code_of(caught.exception), "ledger_overflow")
            self.assertEqual(params_of(caught.exception), {"limit": MAX_LEDGER_CENTS, "actual": cents})
            self.assertNotIn("e+", str(caught.exception).lower())

    def test_capacity_product_stays_below_the_serialization_ceiling(self):
        self.assertLess(MAX_LEDGER_LINES * 99999999999999, MAX_LEDGER_CENTS)

    def test_design_example_matches_the_hand_calculation(self):
        source = sample_source([
            {"number": "DZ-1", "date": date(2026, 12, 3), "position": 1, "debit": 50000},
            {"number": "DZ-1", "date": date(2026, 12, 3), "position": 2, "credit": 50000,
             "account": "4001"},
            {"number": "DZ-2", "date": date(2026, 12, 8), "position": 1, "credit": 20000},
            {"number": "DZ-2", "date": date(2026, 12, 8), "position": 2, "debit": 20000,
             "account": "4001"},
            {"number": "DZ-3", "date": date(2026, 12, 15), "position": 1, "debit": 30000},
        ], opening=(100000, 0), start=date(2026, 12, 8), end=date(2026, 12, 15))
        result = _calculate_account_ledger(source)
        self.assertEqual(set(result), {"book", "account", "range", "opening_balance",
                                       "range_opening_balance", "entries", "totals",
                                       "closing_balance"})
        self.assertEqual(result["range"], {"start": "2026-12-08", "end": "2026-12-15",
                                           "defaulted": False})
        self.assertEqual(result["opening_balance"], {
            "debit": "1000.00", "credit": "0.00", "net": "1000.00", "side": "debit",
            "amount": "1000.00",
        })
        self.assertEqual(result["range_opening_balance"],
                         {"net": "1500.00", "side": "debit", "amount": "1500.00"})
        self.assertEqual([
            (entry["voucher_number"], entry["voucher_date"], entry["position"],
             entry["debit"], entry["credit"], entry["balance"]["net"])
            for entry in result["entries"]
        ], [
            ("DZ-2", "2026-12-08", 1, None, "200.00", "1300.00"),
            ("DZ-3", "2026-12-15", 1, "300.00", None, "1600.00"),
        ])
        self.assertEqual(result["totals"], {"debit": "300.00", "credit": "200.00", "entry_count": 2})
        self.assertEqual(result["closing_balance"],
                         {"net": "1600.00", "side": "debit", "amount": "1600.00"})

    def test_cumulative_overflow_is_rejected_both_signs(self):
        big = 9 * 10 ** 18
        sources = (
            sample_source([{"number": "DZ-1", "date": date(2026, 12, 10), "position": 1,
                            "debit": big}], opening=(big, 0)),
            sample_source([{"number": "DZ-1", "date": date(2026, 12, 10), "position": 1,
                            "credit": big}], opening=(0, big)),
        )
        for source in sources:
            with self.subTest(opening=source["opening"]), self.assertRaises(ValidationError) as caught:
                _calculate_account_ledger(source)
            self.assertEqual(code_of(caught.exception), "ledger_overflow")

    def test_result_carries_no_warnings_and_no_balance_mutation(self):
        source = sample_source([{"number": "DZ-1", "date": date(2026, 12, 10), "position": 1,
                                 "debit": 100}], opening=(100, 0))
        before = deepcopy(source)
        result = _calculate_account_ledger(source)
        self.assertEqual(source, before)
        self.assertNotIn("warnings", result)
        self.assertEqual(result["entries"][0]["balance"],
                         {"net": "2.00", "side": "debit", "amount": "2.00"})

    def test_result_never_contains_binary_floats(self):
        source = sample_source([{"number": "DZ-1", "date": date(2026, 12, 10), "position": 1,
                                 "debit": 101}], opening=(999, 0))
        result = _calculate_account_ledger(source)

        def walk(value):
            if isinstance(value, dict):
                for item in value.values():
                    walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)
            else:
                self.assertNotIsInstance(value, float)

        walk(result)


class LedgerBalanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("ledger_balance_owner")

    def make_book(self, code, amount="1000.00"):
        resource, source = source_case(self.owner, code, amount=amount)
        return new_book(self.owner, resource), source

    def add(self, book, source, number, day, lines, *, ready=True):
        return create_voucher(self.owner, book.pk, uuid4(),
                              payload_for(source, number=number, date=day, lines=lines),
                              ready=ready)

    def read(self, book, code="1002", **kwargs):
        return _read_ledger_balances(self.owner, book.pk, code, **kwargs)

    def example(self, code="I2-EXAMPLE"):
        book, source = self.make_book(code)
        self.add(book, source, "DZ-1", "2026-12-03", [
            {"account": "1002", "debit": "500.00"}, {"account": "4001", "credit": "500.00"}])
        self.add(book, source, "DZ-2", "2026-12-08", [
            {"account": "1002", "credit": "200.00"}, {"account": "4001", "debit": "200.00"}])
        self.add(book, source, "DZ-3", "2026-12-15", [
            {"account": "1002", "debit": "300.00"}, {"account": "4001", "credit": "300.00"}])
        return book

    def test_empty_book_keeps_the_original_opening(self):
        book, _ = self.make_book("I2-EMPTY")
        result = self.read(book)
        self.assertEqual(result["opening_balance"], {
            "debit": "1000.00", "credit": "0.00", "net": "1000.00", "side": "debit",
            "amount": "1000.00",
        })
        self.assertEqual(result["range_opening_balance"],
                         {"net": "1000.00", "side": "debit", "amount": "1000.00"})
        self.assertEqual(result["entries"], [])
        self.assertEqual(result["totals"], {"debit": "0.00", "credit": "0.00", "entry_count": 0})
        self.assertEqual(result["closing_balance"],
                         {"net": "1000.00", "side": "debit", "amount": "1000.00"})
        self.assertEqual(result["range"], {"start": "2026-12-01", "end": "2026-12-31",
                                           "defaulted": True})

    def test_zero_opening_is_balanced_without_negative_zero(self):
        book, _ = self.make_book("I2-ZERO", amount="0.00")
        result = self.read(book)
        self.assertEqual(result["opening_balance"], {
            "debit": "0.00", "credit": "0.00", "net": "0.00", "side": "balanced",
            "amount": "0.00",
        })
        self.assertEqual(result["closing_balance"],
                         {"net": "0.00", "side": "balanced", "amount": "0.00"})
        self.assertNotIn("-0.00", str(result))

    def test_credit_opening_and_debit_entries_switch_the_actual_side(self):
        book, source = self.make_book("I2-CREDIT")
        self.add(book, source, "DZ-1", "2026-12-05", [
            {"account": "4001", "debit": "400.00"}, {"account": "1002", "credit": "400.00"}])
        result = self.read(book, "4001")
        self.assertEqual(result["opening_balance"], {
            "debit": "0.00", "credit": "1000.00", "net": "-1000.00", "side": "credit",
            "amount": "1000.00",
        })
        self.assertEqual(result["closing_balance"],
                         {"net": "-600.00", "side": "credit", "amount": "600.00"})
        self.add(book, source, "DZ-2", "2026-12-06", [
            {"account": "4001", "debit": "700.00"}, {"account": "1002", "credit": "700.00"}])
        result = self.read(book, "4001")
        self.assertEqual(result["closing_balance"],
                         {"net": "100.00", "side": "debit", "amount": "100.00"})
        self.assertEqual(result["totals"], {"debit": "1100.00", "credit": "0.00", "entry_count": 2})

    def test_last_entry_can_return_the_balance_to_zero(self):
        book, source = self.make_book("I2-BACKTOZERO")
        self.add(book, source, "DZ-1", "2026-12-10", [
            {"account": "1002", "credit": "1000.00"}, {"account": "4001", "debit": "1000.00"}])
        result = self.read(book)
        self.assertEqual(result["entries"][0]["balance"],
                         {"net": "0.00", "side": "balanced", "amount": "0.00"})
        self.assertEqual(result["entries"][0]["balance"], result["closing_balance"])
        self.assertEqual(result["totals"], {"debit": "0.00", "credit": "1000.00", "entry_count": 1})

    def test_normal_side_does_not_override_the_actual_side(self):
        book, source = self.make_book("I2-NORMAL")
        self.add(book, source, "DZ-1", "2026-12-10", [
            {"account": "4001", "debit": "1600.00"}, {"account": "1002", "credit": "1600.00"}])
        result = self.read(book, "4001")
        self.assertEqual(result["account"]["normal_side"], "credit")
        self.assertEqual(result["account"]["normal_side_label"], "贷方")
        self.assertEqual(result["closing_balance"],
                         {"net": "600.00", "side": "debit", "amount": "600.00"})

    def test_debit_balance_can_cross_into_credit(self):
        book, source = self.make_book("I2-CROSS")
        self.add(book, source, "DZ-1", "2026-12-10", [
            {"account": "1002", "credit": "1300.00"}, {"account": "4001", "debit": "1300.00"}])
        result = self.read(book)
        self.assertEqual(result["closing_balance"],
                         {"net": "-300.00", "side": "credit", "amount": "300.00"})
        self.assertEqual(result["entries"][0]["balance"], result["closing_balance"])

    def test_every_account_kind_reports_its_labels(self):
        resource, content = source_case(self.owner, "I2-KINDS")
        content.accounts = [
            {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit"},
            {"code": "2001", "name": "应付账款", "kind": "liability", "normal_side": "credit"},
            {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
            {"code": "5001", "name": "主营业务收入", "kind": "income", "normal_side": "credit"},
            {"code": "6001", "name": "管理费用", "kind": "expense", "normal_side": "debit"},
        ]
        content.opening_balances = []
        content.save(update_fields=["accounts", "opening_balances"])
        book = new_book(self.owner, resource)
        self.add(book, content, "DZ-1", "2026-12-10", [
            {"account": "6001", "debit": "100.00"}, {"account": "5001", "credit": "100.00"}])
        cases = {
            "6001": ("expense", "费用", "debit", "借方", "100.00", "debit"),
            "5001": ("income", "收入", "credit", "贷方", "100.00", "credit"),
            "2001": ("liability", "负债", "credit", "贷方", "0.00", "balanced"),
        }
        for code, (kind, kind_label, side, side_label, amount, closing_side) in cases.items():
            with self.subTest(code=code):
                account = self.read(book, code)["account"]
                self.assertEqual((account["kind"], account["kind_label"],
                                  account["normal_side"], account["normal_side_label"]),
                                 (kind, kind_label, side, side_label))
                self.assertEqual(self.read(book, code)["closing_balance"], {
                    "net": amount if closing_side != "credit" else f"-{amount}",
                    "side": closing_side, "amount": amount,
                })

    def test_design_example_end_to_end(self):
        book = self.example("I2-DESIGN")
        result = self.read(book, start_date="2026-12-08", end_date="2026-12-15")
        self.assertEqual(result["range"], {"start": "2026-12-08", "end": "2026-12-15",
                                           "defaulted": False})
        self.assertEqual(result["range_opening_balance"],
                         {"net": "1500.00", "side": "debit", "amount": "1500.00"})
        self.assertEqual([(entry["voucher_number"], entry["voucher_date"], entry["position"],
                           entry["debit"], entry["credit"], entry["balance"]["net"])
                          for entry in result["entries"]], [
            ("DZ-2", "2026-12-08", 1, None, "200.00", "1300.00"),
            ("DZ-3", "2026-12-15", 1, "300.00", None, "1600.00"),
        ])
        self.assertEqual(result["totals"], {"debit": "300.00", "credit": "200.00", "entry_count": 2})
        self.assertEqual(result["closing_balance"],
                         {"net": "1600.00", "side": "debit", "amount": "1600.00"})
        self.assertEqual(result["account"], {
            "code": "1002", "name": "借方科目", "kind": "asset", "kind_label": "资产",
            "normal_side": "debit", "normal_side_label": "借方", "postable": True,
        })
        self.assertEqual(result["book"]["period"], {"start": "2026-12-01", "end": "2026-12-31"})
        self.assertNotIn("warnings", result)

    def test_opening_balance_is_independent_of_the_range(self):
        book = self.example("I2-OPENING")
        full = self.read(book)
        prior = self.read(book, start_date="2026-12-08")
        self.assertEqual(full["opening_balance"], prior["opening_balance"])
        self.assertEqual(full["range_opening_balance"],
                         {"net": "1000.00", "side": "debit", "amount": "1000.00"})
        self.assertEqual(prior["range_opening_balance"],
                         {"net": "1500.00", "side": "debit", "amount": "1500.00"})

    def test_cents_accumulate_without_float_drift(self):
        book, source = self.make_book("I2-CENTS", amount="0.00")
        self.add(book, source, "DZ-1", "2026-12-05", [
            {"account": "1002", "debit": "0.01"}, {"account": "4001", "credit": "0.01"}])
        self.add(book, source, "DZ-2", "2026-12-06", [
            {"account": "1002", "debit": "0.02"}, {"account": "4001", "credit": "0.02"}])
        result = self.read(book)
        self.assertEqual(result["closing_balance"],
                         {"net": "0.03", "side": "debit", "amount": "0.03"})
        self.assertEqual(result["totals"], {"debit": "0.03", "credit": "0.00", "entry_count": 2})
        self.assertNotIn("0.030", str(result))

    def test_single_entry_near_the_storage_limit_stays_exact(self):
        book, source = self.make_book("I2-LARGE")
        self.add(book, source, "DZ-1", "2026-12-05", [
            {"account": "1002", "debit": "999999999999.99"},
            {"account": "4001", "credit": "999999999999.99"}])
        result = self.read(book)
        self.assertEqual(result["totals"]["debit"], "999999999999.99")
        self.assertEqual(result["closing_balance"]["net"], "1000000000999.99")
        self.assertEqual(result["closing_balance"]["amount"], "1000000000999.99")


class LedgerDateRangeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("ledger_range_owner")

    def setUp(self):
        resource, self.source = source_case(self.owner, "I2-RANGE", amount="1000.00")
        self.book = new_book(self.owner, resource)
        for number, day, lines in (
            ("DZ-1", "2026-12-03", [{"account": "1002", "debit": "500.00"},
                                    {"account": "4001", "credit": "500.00"}]),
            ("DZ-2", "2026-12-08", [{"account": "4001", "debit": "200.00"},
                                    {"account": "1002", "credit": "200.00"}]),
            ("DZ-3", "2026-12-15", [{"account": "1002", "debit": "300.00"},
                                    {"account": "4001", "credit": "300.00"}]),
        ):
            create_voucher(self.owner, self.book.pk, uuid4(),
                           payload_for(self.source, number=number, date=day, lines=lines), ready=True)

    def read(self, **kwargs):
        return _read_ledger_balances(self.owner, self.book.pk, "1002", **kwargs)

    def numbers(self, result):
        return [entry["voucher_number"] for entry in result["entries"]]

    def test_default_range_covers_the_whole_period(self):
        result = self.read()
        self.assertEqual(result["range"], {"start": "2026-12-01", "end": "2026-12-31",
                                           "defaulted": True})
        self.assertEqual(self.numbers(result), ["DZ-1", "DZ-2", "DZ-3"])
        self.assertEqual(result["closing_balance"]["net"], "1600.00")

    def test_explicit_full_period_is_not_defaulted(self):
        result = self.read(start_date="2026-12-01", end_date="2026-12-31")
        self.assertEqual(result["range"], {"start": "2026-12-01", "end": "2026-12-31",
                                           "defaulted": False})
        self.assertEqual(self.numbers(result), ["DZ-1", "DZ-2", "DZ-3"])

    def test_start_only_defaults_the_end(self):
        result = self.read(start_date="2026-12-08")
        self.assertEqual(result["range"], {"start": "2026-12-08", "end": "2026-12-31",
                                           "defaulted": True})
        self.assertEqual(self.numbers(result), ["DZ-2", "DZ-3"])
        self.assertEqual(result["range_opening_balance"],
                         {"net": "1500.00", "side": "debit", "amount": "1500.00"})

    def test_end_only_defaults_the_start(self):
        result = self.read(end_date="2026-12-08")
        self.assertEqual(result["range"], {"start": "2026-12-01", "end": "2026-12-08",
                                           "defaulted": True})
        self.assertEqual(self.numbers(result), ["DZ-1", "DZ-2"])
        self.assertEqual(result["totals"], {"debit": "500.00", "credit": "200.00", "entry_count": 2})
        self.assertEqual(result["closing_balance"]["net"], "1300.00")

    def test_single_day_range_keeps_both_boundaries(self):
        result = self.read(start_date="2026-12-08", end_date="2026-12-08")
        self.assertEqual(self.numbers(result), ["DZ-2"])
        self.assertEqual(result["range_opening_balance"]["net"], "1500.00")
        self.assertEqual(result["totals"], {"debit": "0.00", "credit": "200.00", "entry_count": 1})
        self.assertEqual(result["closing_balance"]["net"], "1300.00")

    def test_range_without_entries_keeps_the_accumulated_balance(self):
        result = self.read(start_date="2026-12-20", end_date="2026-12-20")
        self.assertEqual(result["entries"], [])
        self.assertEqual(result["range_opening_balance"]["net"], "1600.00")
        self.assertEqual(result["closing_balance"]["net"], "1600.00")
        self.assertEqual(result["totals"], {"debit": "0.00", "credit": "0.00", "entry_count": 0})

    def test_start_is_inclusive_and_prior_entries_fill_the_opening(self):
        result = self.read(start_date="2026-12-15", end_date="2026-12-31")
        self.assertEqual(result["range_opening_balance"]["net"], "1300.00")
        self.assertEqual(self.numbers(result), ["DZ-3"])
        self.assertEqual(result["closing_balance"]["net"], "1600.00")

    def test_end_is_inclusive_and_later_vouchers_are_excluded(self):
        result = self.read(end_date="2026-12-03")
        self.assertEqual(self.numbers(result), ["DZ-1"])
        self.assertEqual(result["totals"], {"debit": "500.00", "credit": "0.00", "entry_count": 1})
        self.assertEqual(result["closing_balance"]["net"], "1500.00")

    def test_entries_after_the_end_date_never_reach_the_totals(self):
        result = self.read(end_date="2026-12-07")
        self.assertEqual(self.numbers(result), ["DZ-1"])
        self.assertEqual(result["totals"]["entry_count"], 1)
        self.assertNotIn("DZ-2", str(result))


class LedgerSortingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("ledger_sorting_owner")

    def setUp(self):
        resource, self.source = source_case(self.owner, "I2-SORTING", amount="1000.00")
        self.book = new_book(self.owner, resource)

    def add(self, number, day, lines):
        return create_voucher(self.owner, self.book.pk, uuid4(),
                              payload_for(self.source, number=number, date=day, lines=lines),
                              ready=True)

    def numbers(self, result):
        return [entry["voucher_number"] for entry in result["entries"]]

    def test_same_day_numbers_follow_code_point_order(self):
        self.add("DZ-2", "2026-12-20", [{"account": "1002", "debit": "20.00"},
                                        {"account": "4001", "credit": "20.00"}])
        self.add("DZ-10", "2026-12-20", [{"account": "1002", "debit": "10.00"},
                                         {"account": "4001", "credit": "10.00"}])
        result = _read_ledger_balances(self.owner, self.book.pk, "1002")
        self.assertEqual(self.numbers(result), ["DZ-10", "DZ-2"])
        self.assertEqual([entry["balance"]["net"] for entry in result["entries"]],
                         ["1010.00", "1030.00"])

    def test_entries_sort_by_date_before_creation_order(self):
        self.add("DZ-3", "2026-12-15", [{"account": "1002", "debit": "30.00"},
                                        {"account": "4001", "credit": "30.00"}])
        self.add("DZ-1", "2026-12-03", [{"account": "1002", "debit": "10.00"},
                                        {"account": "4001", "credit": "10.00"}])
        self.add("DZ-2", "2026-12-03", [{"account": "1002", "debit": "20.00"},
                                        {"account": "4001", "credit": "20.00"}])
        result = _read_ledger_balances(self.owner, self.book.pk, "1002")
        self.assertEqual(self.numbers(result), ["DZ-1", "DZ-2", "DZ-3"])

    def test_same_voucher_keeps_every_target_line_in_position_order(self):
        self.add("DZ-MULTI", "2026-12-10", [
            {"account": "1002", "debit": "10.00"},
            {"account": "1002", "debit": "20.00"},
            {"account": "1002", "credit": "5.00"},
            {"account": "4001", "debit": "5.00"},
            {"account": "4001", "credit": "30.00"},
        ])
        result = _read_ledger_balances(self.owner, self.book.pk, "1002")
        self.assertEqual([entry["position"] for entry in result["entries"]], [1, 2, 3])
        self.assertEqual(result["totals"], {"debit": "30.00", "credit": "5.00", "entry_count": 3})
        self.assertEqual([entry["balance"]["net"] for entry in result["entries"]],
                         ["1010.00", "1030.00", "1025.00"])

    def test_repeated_calculation_is_identical(self):
        self.add("DZ-1", "2026-12-10", [{"account": "1002", "debit": "10.00"},
                                        {"account": "4001", "credit": "10.00"}])
        first = _read_ledger_balances(self.owner, self.book.pk, "1002")
        second = _read_ledger_balances(self.owner, self.book.pk, "1002")
        self.assertEqual(first, second)
        self.assertEqual([entry["balance"] for entry in first["entries"]],
                         [entry["balance"] for entry in second["entries"]])


class LedgerCalculationIsolationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("ledger_isolation_owner")

    def make_book(self, code):
        resource, source = source_case(self.owner, code, amount="1000.00")
        return new_book(self.owner, resource), source

    def add(self, book, source, number, lines):
        return create_voucher(self.owner, book.pk, uuid4(),
                              payload_for(source, number=number, lines=lines), ready=True)

    def test_books_with_the_same_account_code_stay_isolated(self):
        first, first_source = self.make_book("I2-ISO-A")
        second, _ = self.make_book("I2-ISO-B")
        self.add(first, first_source, "DZ-1", [
            {"account": "1002", "debit": "100.00"}, {"account": "4001", "credit": "100.00"}])
        mine = _read_ledger_balances(self.owner, first.pk, "1002")
        theirs = _read_ledger_balances(self.owner, second.pk, "1002")
        self.assertEqual(mine["closing_balance"]["net"], "1100.00")
        self.assertEqual(theirs["closing_balance"]["net"], "1000.00")
        self.assertEqual(theirs["entries"], [])
        self.assertNotEqual(mine["book"]["id"], theirs["book"]["id"])

    def test_only_target_account_lines_enter_the_entries(self):
        book, source = self.make_book("I2-ONLY")
        self.add(book, source, "DZ-1", [
            {"account": "4001", "debit": "200.00"}, {"account": "1002", "credit": "200.00"}])
        result = _read_ledger_balances(self.owner, book.pk, "4001")
        self.assertEqual([(entry["voucher_number"], entry["debit"], entry["credit"])
                          for entry in result["entries"]], [("DZ-1", "200.00", None)])
        self.assertEqual(result["opening_balance"]["net"], "-1000.00")
        self.assertEqual(result["closing_balance"]["net"], "-800.00")

    def test_parent_openings_never_enter_the_leaf_balance(self):
        resource, content = source_case(self.owner, "I2-PARENT")
        content.accounts = CHART
        content.opening_balances = CHART_OPENING
        content.save(update_fields=["accounts", "opening_balances"])
        book = new_book(self.owner, resource)
        result = _read_ledger_balances(self.owner, book.pk, "1002")
        self.assertEqual(result["opening_balance"]["net"], "10.00")
        self.assertEqual(result["range_opening_balance"]["net"], "10.00")
        self.assertEqual(result["closing_balance"]["net"], "10.00")
        self.assertNotIn("parent_openings", result)

    def test_pure_calculation_uses_no_sql_after_the_read(self):
        book, source = self.make_book("I2-NOSQL")
        self.add(book, source, "DZ-1", [
            {"account": "1002", "debit": "10.00"}, {"account": "4001", "credit": "10.00"}])
        loaded = read_ledger_source(self.owner, book.pk, "1002")
        before = deepcopy(loaded)
        with CaptureQueriesContext(connection) as queries:
            result = _calculate_account_ledger(loaded)
        self.assertEqual(len(queries.captured_queries), 0)
        self.assertEqual(loaded, before)
        self.assertEqual(result["closing_balance"]["net"], "1010.00")

    def test_composed_entry_still_uses_four_selects(self):
        book, source = self.make_book("I2-FOUR")
        self.add(book, source, "DZ-1", [
            {"account": "1002", "debit": "10.00"}, {"account": "4001", "credit": "10.00"}])
        with CaptureQueriesContext(connection) as queries:
            result = _read_ledger_balances(self.owner, book.pk, "1002")
        self.assertEqual(len(queries.captured_queries), 4)
        self.assertTrue(all(item["sql"].lstrip().upper().startswith("SELECT")
                            for item in queries.captured_queries))
        self.assertEqual(sum(1 for item in queries.captured_queries
                             if "LEFT OUTER JOIN" in item["sql"]), 1)
        self.assertEqual(result["closing_balance"]["net"], "1010.00")

    def test_calculation_does_not_change_database_rows(self):
        book, source = self.make_book("I2-READONLY")
        self.add(book, source, "DZ-1", [
            {"account": "1002", "debit": "10.00"}, {"account": "4001", "credit": "10.00"}])

        def snapshot():
            return (list(DynamicVoucher.objects.filter(book=book).order_by("number").values()),
                    list(DynamicVoucherLine.objects.filter(voucher__book=book)
                         .order_by("voucher_id", "position").values()))

        before = snapshot()
        _read_ledger_balances(self.owner, book.pk, "1002")
        self.assertEqual(snapshot(), before)


class LedgerLifecycleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("ledger_lifecycle_owner")

    def setUp(self):
        resource, self.source = source_case(self.owner, "I2-LIFECYCLE", amount="1000.00")
        self.book = new_book(self.owner, resource)

    def create(self, number="DZ-1", debit="100.00", *, ready=True):
        return create_voucher(self.owner, self.book.pk, uuid4(), payload_for(
            self.source, number=number, lines=[
                {"account": "1002", "debit": debit}, {"account": "4001", "credit": debit}],
        ), ready=ready)

    def read(self):
        return _read_ledger_balances(self.owner, self.book.pk, "1002")

    def test_draft_vouchers_are_excluded(self):
        self.create(ready=False)
        result = self.read()
        self.assertEqual(result["entries"], [])
        self.assertEqual(result["closing_balance"]["net"], "1000.00")

    def test_ready_vouchers_are_included(self):
        self.create()
        result = self.read()
        self.assertEqual(result["totals"], {"debit": "100.00", "credit": "0.00", "entry_count": 1})
        self.assertEqual(result["closing_balance"]["net"], "1100.00")

    def test_update_recalculates_with_the_new_revision(self):
        voucher = self.create()
        update_voucher(self.owner, self.book.pk, voucher["id"], 0, payload_for(
            self.source, number="DZ-1", lines=[
                {"account": "1002", "debit": "250.00"}, {"account": "4001", "credit": "250.00"}],
        ), ready=True)
        result = self.read()
        self.assertEqual(result["entries"][0]["revision"], 1)
        self.assertEqual(result["closing_balance"]["net"], "1250.00")

    def test_reopen_removes_the_voucher_and_resubmission_restores_it(self):
        voucher = self.create()
        reopen_voucher(self.owner, self.book.pk, voucher["id"], 0)
        self.assertEqual(self.read()["closing_balance"]["net"], "1000.00")
        self.assertEqual(self.read()["entries"], [])
        update_voucher(self.owner, self.book.pk, voucher["id"], 1, payload_for(
            self.source, number="DZ-1", lines=[
                {"account": "1002", "debit": "700.00"}, {"account": "4001", "credit": "700.00"}],
        ), ready=True)
        result = self.read()
        self.assertEqual(result["entries"][0]["revision"], 2)
        self.assertEqual(result["closing_balance"]["net"], "1700.00")

    def test_discarded_draft_does_not_change_the_ledger(self):
        draft = self.create(number="DZ-TRASH", ready=False)
        discard_draft(self.owner, self.book.pk, draft["id"], 0)
        result = self.read()
        self.assertEqual(result["entries"], [])
        self.assertEqual(result["closing_balance"]["net"], "1000.00")
        self.assertEqual(result["totals"]["entry_count"], 0)


def custom_book(owner, code, accounts, opening):
    resource, content = source_case(owner, code)
    content.accounts = accounts
    content.opening_balances = opening
    content.save(update_fields=["accounts", "opening_balances"])
    return new_book(owner, resource), content


WARNING_MESSAGE = "父级科目期初余额未计入末级明细账；汇总核算将在 3B-2B 提供。"


class LedgerWarningTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("ledger_warning_owner")

    def test_no_parent_opening_returns_an_empty_array(self):
        resource, _ = source_case(self.owner, "I3-NOWARN")
        book = new_book(self.owner, resource)
        result = read_account_ledger(self.owner, book.pk, "1002")
        self.assertEqual(result["warnings"], [])

    def test_parent_openings_are_reported_once_with_actual_amounts(self):
        book, _ = custom_book(self.owner, "I3-WARN", CHART, CHART_OPENING)
        result = read_account_ledger(self.owner, book.pk, "1002")
        self.assertEqual(result["warnings"], [{
            "code": "parent_opening_balance_unallocated",
            "accounts": [
                {"code": "1000", "debit": "100.00", "credit": "0.00",
                 "net": "100.00", "side": "debit"},
                {"code": "1001", "debit": "50.00", "credit": "0.00",
                 "net": "50.00", "side": "debit"},
            ],
            "total": {"debit": "150.00", "credit": "0.00"},
            "message": WARNING_MESSAGE,
        }])
        self.assertEqual(result["opening_balance"]["net"], "10.00")
        self.assertEqual(result["closing_balance"]["net"], "10.00")

    def test_multiple_roots_and_reverse_sides_are_ordered_by_code_point(self):
        accounts = [
            {"code": "1000", "name": "资产", "kind": "asset", "normal_side": "debit"},
            {"code": "1001", "name": "流动资产", "kind": "asset", "normal_side": "debit",
             "parent_code": "1000"},
            {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit",
             "parent_code": "1001"},
            {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
            {"code": "9001", "name": "其他权益", "kind": "equity", "normal_side": "credit"},
            {"code": "9002", "name": "其他权益明细", "kind": "equity", "normal_side": "credit",
             "parent_code": "9001"},
        ]
        opening = [
            {"account": "1000", "credit": "30.00"},
            {"account": "9001", "debit": "20.00"},
            {"account": "1002", "debit": "40.00"},
            {"account": "4001", "credit": "30.00"},
        ]
        book, _ = custom_book(self.owner, "I3-WARN-MULTI", accounts, opening)
        warning = read_account_ledger(self.owner, book.pk, "1002")["warnings"][0]
        self.assertEqual([row["code"] for row in warning["accounts"]], ["1000", "9001"])
        self.assertEqual(warning["accounts"][0], {
            "code": "1000", "debit": "0.00", "credit": "30.00", "net": "-30.00",
            "side": "credit",
        })
        self.assertEqual(warning["accounts"][1], {
            "code": "9001", "debit": "20.00", "credit": "0.00", "net": "20.00",
            "side": "debit",
        })
        self.assertEqual(warning["total"], {"debit": "20.00", "credit": "30.00"})

    def test_zero_net_parent_total_still_warns(self):
        opening = [
            {"account": "1000", "debit": "100.00"},
            {"account": "1001", "credit": "100.00"},
            {"account": "1002", "debit": "10.00"},
            {"account": "4001", "credit": "10.00"},
        ]
        book, _ = custom_book(self.owner, "I3-WARN-ZERO", CHART, opening)
        warning = read_account_ledger(self.owner, book.pk, "1002")["warnings"][0]
        self.assertEqual(warning["total"], {"debit": "100.00", "credit": "100.00"})
        self.assertEqual([row["net"] for row in warning["accounts"]], ["100.00", "-100.00"])

    def test_explicit_zero_parent_row_does_not_warn(self):
        opening = [
            {"account": "1000", "debit": "0.00"},
            {"account": "1002", "debit": "10.00"},
            {"account": "4001", "credit": "10.00"},
        ]
        book, _ = custom_book(self.owner, "I3-WARN-EXPLICIT", CHART, opening)
        self.assertEqual(read_account_ledger(self.owner, book.pk, "1002")["warnings"], [])

    def test_warnings_do_not_depend_on_the_date_range_or_change_numbers(self):
        book, content = custom_book(self.owner, "I3-WARN-RANGE", CHART, CHART_OPENING)
        create_voucher(self.owner, book.pk, uuid4(), payload_for(content, number="DZ-1", lines=[
            {"account": "1002", "debit": "100.00"}, {"account": "4001", "credit": "100.00"},
        ]), ready=True)
        full = read_account_ledger(self.owner, book.pk, "1002")
        empty = read_account_ledger(self.owner, book.pk, "1002",
                                    start_date="2026-12-20", end_date="2026-12-20")
        self.assertEqual(full["warnings"], empty["warnings"])
        self.assertEqual(empty["entries"], [])
        self.assertEqual(empty["closing_balance"]["net"], "110.00")
        plain = _read_ledger_balances(self.owner, book.pk, "1002")
        self.assertEqual({key: value for key, value in full.items() if key != "warnings"}, plain)

    def test_warning_assembly_writes_nothing(self):
        book, _ = custom_book(self.owner, "I3-WARN-READONLY", CHART, CHART_OPENING)

        def snapshot():
            return (list(DynamicVoucher.objects.filter(book=book).values()),
                    list(DynamicVoucherLine.objects.filter(voucher__book=book).values()),
                    list(CaseContent.objects.filter(book=book).values()))

        before = snapshot()
        read_account_ledger(self.owner, book.pk, "1002")
        self.assertEqual(snapshot(), before)

    def test_warning_amounts_use_the_serialization_ceiling(self):
        over = 10 ** 19
        for opening, label in (
            ([{"code": "X", "debit_cents": over, "credit_cents": 0}], "account"),
            ([{"code": "A", "debit_cents": 9 * 10 ** 18, "credit_cents": 0},
              {"code": "B", "debit_cents": 9 * 10 ** 18, "credit_cents": 0}], "total"),
        ):
            with self.subTest(scope=label), self.assertRaises(ValidationError) as caught:
                ledger_warnings({"parent_openings": opening})
            self.assertEqual(code_of(caught.exception), "ledger_overflow")


class LedgerServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("ledger_service_owner")
        cls.resource, cls.source = source_case(cls.owner, "I3-SERVICE", amount="1000.00")
        cls.book = new_book(cls.owner, cls.resource)

    def setUp(self):
        for number, day, lines in (
            ("DZ-1", "2026-12-03", [{"account": "1002", "debit": "500.00"},
                                    {"account": "4001", "credit": "500.00"}]),
            ("DZ-2", "2026-12-08", [{"account": "1002", "credit": "200.00"},
                                    {"account": "4001", "debit": "200.00"}]),
            ("DZ-3", "2026-12-15", [{"account": "1002", "debit": "300.00"},
                                    {"account": "4001", "credit": "300.00"}]),
        ):
            create_voucher(self.owner, self.book.pk, uuid4(),
                           payload_for(self.source, number=number, date=day, lines=lines), ready=True)

    def test_service_returns_the_complete_contract_in_order(self):
        result = read_account_ledger(self.owner, self.book.pk, "1002",
                                     start_date="2026-12-08", end_date="2026-12-15")
        self.assertEqual(list(result), [
            "book", "account", "range", "opening_balance", "range_opening_balance",
            "entries", "totals", "closing_balance", "warnings",
        ])
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["closing_balance"],
                         {"net": "1600.00", "side": "debit", "amount": "1600.00"})
        self.assertEqual(result["totals"], {"debit": "300.00", "credit": "200.00",
                                            "entry_count": 2})

    def test_service_matches_calculation_plus_warnings(self):
        service = read_account_ledger(self.owner, self.book.pk, "1002")
        plain = _read_ledger_balances(self.owner, self.book.pk, "1002")
        self.assertEqual(service["warnings"], [])
        self.assertEqual({key: value for key, value in service.items() if key != "warnings"}, plain)

    def test_success_path_keeps_four_selects(self):
        with CaptureQueriesContext(connection) as queries:
            read_account_ledger(self.owner, self.book.pk, "1002")
        self.assertEqual(len(queries.captured_queries), 4)
        self.assertEqual(sum(1 for item in queries.captured_queries
                             if "LEFT OUTER JOIN" in item["sql"]), 1)

    def test_every_value_is_json_ready(self):
        result = read_account_ledger(self.owner, self.book.pk, "1002")

        def walk(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    self.assertIsInstance(key, str)
                    walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)
            else:
                self.assertIn(type(value), (str, int, bool, type(None)))

        walk(result)
        encoded = json.dumps(result, ensure_ascii=False)
        self.assertIn("1600.00", encoded)
        self.assertNotIn("UUID", encoded)
        self.assertNotIn("Decimal", encoded)

    def test_service_never_exposes_models_uuid_or_dates(self):
        result = read_account_ledger(self.owner, self.book.pk, "1002")
        self.assertIsInstance(result["book"]["id"], str)
        self.assertIsInstance(result["book"]["period"]["start"], str)
        self.assertIsInstance(result["entries"][0]["voucher_id"], str)
        self.assertIsInstance(result["entries"][0]["voucher_date"], str)
        self.assertIsInstance(result["entries"][0]["revision"], int)


class LedgerResponseSizeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("ledger_size_owner")
        cls.end = date(2026, 12, 31)

    def make_book(self, code, opening=None, memo="动态业务凭证"):
        resource, source = source_case(self.owner, code)
        if opening is not None:
            source.accounts = CHART
            source.opening_balances = opening
            source.save(update_fields=["accounts", "opening_balances"])
        book = new_book(self.owner, resource)
        create_voucher(self.owner, book.pk, uuid4(), payload_for(
            source, number="DZ-1", memo=memo, lines=[
                {"account": "1002", "debit": "100.00"}, {"account": "4001", "credit": "100.00"}],
        ), ready=True)
        return book

    def size(self, result):
        return check_response_size(result, self.end)

    def test_equality_is_allowed_and_one_byte_less_is_rejected(self):
        book = self.make_book("I3-SIZE-EQUAL")
        result = read_account_ledger(self.owner, book.pk, "1002")
        actual = self.size(result)
        with patch("teaching.dynamic_ledgers.MAX_LEDGER_RESPONSE_BYTES", actual):
            self.assertEqual(read_account_ledger(self.owner, book.pk, "1002")["closing_balance"],
                             result["closing_balance"])
        with patch("teaching.dynamic_ledgers.MAX_LEDGER_RESPONSE_BYTES", actual - 1):
            with self.assertRaises(ValidationError) as caught:
                read_account_ledger(self.owner, book.pk, "1002")
        inner = caught.exception.error_dict["book"][0]
        self.assertEqual(inner.code, "ledger_capacity_exceeded")
        self.assertEqual(inner.params, {
            "scope": "response", "limit": actual - 1, "actual": actual,
            "end": "2026-12-31", "truncated": False, "label": "响应体",
        })

    def test_warnings_count_towards_the_response_size(self):
        book = self.make_book("I3-SIZE-WARN", CHART_OPENING)
        result = read_account_ledger(self.owner, book.pk, "1002")
        with_warnings = self.size(result)
        without = {**result, "warnings": []}
        without_warnings = self.size(without)
        self.assertGreater(with_warnings, without_warnings)
        with patch("teaching.dynamic_ledgers.MAX_LEDGER_RESPONSE_BYTES", without_warnings):
            with self.assertRaises(ValidationError) as caught:
                read_account_ledger(self.owner, book.pk, "1002")
        self.assertEqual(code_of(caught.exception), "ledger_capacity_exceeded")
        self.assertEqual(params_of(caught.exception)["actual"], with_warnings)

    def test_multibyte_text_is_measured_in_utf8_bytes(self):
        book = self.make_book("I3-SIZE-UTF8", memo="中文摘要凭证")
        result = read_account_ledger(self.owner, book.pk, "1002")
        body = ledger_response_body(result)
        characters = len(body.decode("utf-8"))
        self.assertGreater(len(body), characters)
        with patch("teaching.dynamic_ledgers.MAX_LEDGER_RESPONSE_BYTES", characters):
            with self.assertRaises(ValidationError) as caught:
                read_account_ledger(self.owner, book.pk, "1002")
        self.assertEqual(params_of(caught.exception)["actual"], len(body))
        self.assertEqual(params_of(caught.exception)["limit"], characters)

    def test_json_escapes_are_counted_in_the_serialized_size(self):
        book = self.make_book("I3-SIZE-ESCAPE", memo='引号"反斜杠\\换行\n结束')
        result = read_account_ledger(self.owner, book.pk, "1002")
        body = ledger_response_body(result)
        self.assertIn(b'\\"', body)
        actual = len(body)
        with patch("teaching.dynamic_ledgers.MAX_LEDGER_RESPONSE_BYTES", actual):
            self.assertEqual(self.size(result), actual)
        with patch("teaching.dynamic_ledgers.MAX_LEDGER_RESPONSE_BYTES", actual - 1):
            with self.assertRaises(ValidationError):
                read_account_ledger(self.owner, book.pk, "1002")

    def test_rejection_returns_no_partial_payload(self):
        book = self.make_book("I3-SIZE-NOPARTIAL")
        actual = self.size(read_account_ledger(self.owner, book.pk, "1002"))
        with patch("teaching.dynamic_ledgers.MAX_LEDGER_RESPONSE_BYTES", actual - 1):
            try:
                read_account_ledger(self.owner, book.pk, "1002")
            except ValidationError as caught:
                inner = caught.error_dict["book"][0]
                self.assertEqual(inner.code, "ledger_capacity_exceeded")
                self.assertNotIn("entries", inner.params)
                self.assertFalse(inner.params["truncated"])
            else:
                self.fail("response above the limit must be rejected")

    def test_published_response_limit_is_eight_mebibytes(self):
        self.assertEqual(MAX_LEDGER_RESPONSE_BYTES, 8 * 1024 * 1024)


def one_target_voucher(lines_per_voucher):
    return ([("1002", str(lines_per_voucher - 1), None)]
            + [("4001", None, "1.00")] * (lines_per_voucher - 1))


def many_target_voucher(target_lines):
    return ([("1002", "1.00", None)] * target_lines
            + [("4001", None, "1.00")] * target_lines)


class LedgerRealCapacityTests(TestCase):
    """Real rows in an isolated database; no lowered constants and no mocks."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("ledger_i3_capacity_owner")

    def book(self, code):
        resource, _ = source_case(self.owner, code, amount="0.00")
        return new_book(self.owner, resource)

    def add_bulk(self, book, specs):
        vouchers = [
            DynamicVoucher(
                id=uuid4(), book=book, number=f"DZ-{index:05d}", date=date(2026, 12, 10),
                business_id=uuid4(), memo="批量凭证", status=DynamicVoucher.Status.READY,
                revision=1, request_key=uuid4(), creation_fingerprint=fingerprint(),
            )
            for index in range(1, len(specs) + 1)
        ]
        DynamicVoucher.objects.bulk_create(vouchers, batch_size=500)
        lines = []
        for voucher, rows in zip(vouchers, specs):
            for position, (account, debit, credit) in enumerate(rows, 1):
                lines.append(DynamicVoucherLine(
                    voucher=voucher, position=position, account_code=account,
                    debit=Decimal(debit) if debit else None,
                    credit=Decimal(credit) if credit else None,
                ))
        DynamicVoucherLine.objects.bulk_create(lines, batch_size=1000)

    def counts(self, book):
        return (DynamicVoucher.objects.filter(book=book).count(),
                DynamicVoucherLine.objects.filter(voucher__book=book).count())

    def assert_unchanged(self, book, before):
        self.assertEqual(self.counts(book), before)

    def assert_capacity_error(self, caught, *, scope, limit, actual):
        inner = caught.exception.error_dict["book"][0]
        self.assertEqual(inner.code, "ledger_capacity_exceeded")
        self.assertEqual(inner.params["scope"], scope)
        self.assertEqual(inner.params["limit"], limit)
        self.assertEqual(inner.params["actual"], actual)
        self.assertFalse(inner.params["truncated"])
        self.assertEqual(inner.params["end"], "2026-12-31")

    def test_voucher_count_boundary(self):
        for count, accepted in ((1999, True), (2000, True), (2001, False)):
            with self.subTest(vouchers=count):
                book = self.book(f"I3-CAP-A-{count}")
                self.add_bulk(book, [[("1002", "1.00", None), ("4001", None, "1.00")]] * count)
                before = self.counts(book)
                if accepted:
                    result = read_account_ledger(self.owner, book.pk, "1002")
                    self.assertEqual(result["totals"]["entry_count"], count)
                    self.assertEqual(result["closing_balance"]["net"], f"{count}.00")
                else:
                    with self.assertRaises(ValidationError) as caught:
                        read_account_ledger(self.owner, book.pk, "1002")
                    self.assert_capacity_error(caught, scope="vouchers", limit=2000, actual=2001)
                self.assert_unchanged(book, before)

    def test_line_count_boundary(self):
        cases = (
            (19999, [one_target_voucher(10)] * 1999 + [one_target_voucher(9)], True),
            (20000, [one_target_voucher(10)] * 2000, True),
            (20001, [one_target_voucher(10)] * 1999 + [one_target_voucher(11)], False),
        )
        for lines, specs, accepted in cases:
            with self.subTest(lines=lines):
                book = self.book(f"I3-CAP-B-{lines}")
                self.add_bulk(book, specs)
                before = self.counts(book)
                if accepted:
                    result = read_account_ledger(self.owner, book.pk, "1002")
                    self.assertEqual(result["totals"]["entry_count"], 2000)
                else:
                    with self.assertRaises(ValidationError) as caught:
                        read_account_ledger(self.owner, book.pk, "1002")
                    self.assert_capacity_error(caught, scope="lines", limit=20000, actual=20001)
                self.assert_unchanged(book, before)

    def test_entry_count_boundary(self):
        cases = (
            (4999, [many_target_voucher(5)] * 999 + [many_target_voucher(4)], True),
            (5000, [many_target_voucher(5)] * 1000, True),
            (5001, [many_target_voucher(5)] * 1000 + [many_target_voucher(1)], False),
        )
        for entries, specs, accepted in cases:
            with self.subTest(entries=entries):
                book = self.book(f"I3-CAP-C-{entries}")
                self.add_bulk(book, specs)
                before = self.counts(book)
                if accepted:
                    result = read_account_ledger(self.owner, book.pk, "1002")
                    self.assertEqual(result["totals"]["entry_count"], entries)
                    self.assertLess(len(ledger_response_body(result)), MAX_LEDGER_RESPONSE_BYTES)
                else:
                    with self.assertRaises(ValidationError) as caught:
                        read_account_ledger(self.owner, book.pk, "1002")
                    self.assert_capacity_error(caught, scope="entries", limit=5000, actual=5001)
                self.assert_unchanged(book, before)

    def test_join_sentinel_reports_lines_when_the_last_voucher_is_cut(self):
        book = self.book("I3-CAP-D-LINES")
        specs = [[("1002", "1.00", None), ("4001", None, "1.00")]] * 11001
        self.add_bulk(book, specs)
        before = self.counts(book)
        with self.assertRaises(ValidationError) as caught:
            read_account_ledger(self.owner, book.pk, "1002")
        inner = caught.exception.error_dict["book"][0]
        self.assertEqual(inner.code, "ledger_capacity_exceeded")
        self.assertEqual(inner.params["scope"], "lines")
        self.assertEqual(inner.params["actual"], 22001)
        self.assertTrue(inner.params["truncated"])
        self.assert_unchanged(book, before)

    def test_join_sentinel_reports_vouchers_for_placeholder_rows(self):
        book = self.book("I3-CAP-D-VOUCHERS")
        self.add_bulk(book, [[]] * 22001)
        before = self.counts(book)
        with self.assertRaises(ValidationError) as caught:
            read_account_ledger(self.owner, book.pk, "1002")
        inner = caught.exception.error_dict["book"][0]
        self.assertEqual(inner.code, "ledger_capacity_exceeded")
        self.assertEqual(inner.params["scope"], "vouchers")
        self.assertEqual(inner.params["actual"], 22001)
        self.assertTrue(inner.params["truncated"])
        self.assert_unchanged(book, before)

    def test_placeholder_rows_are_not_counted_as_lines_or_entries(self):
        book = self.book("I3-CAP-D-PLACEHOLDER")
        specs = ([[]] * 2
                 + [[("1002", "1.00", None), ("4001", None, "1.00")]] * 999)
        self.add_bulk(book, specs)
        with self.assertRaises(ValidationError) as caught:
            read_account_ledger(self.owner, book.pk, "1002")
        self.assertEqual(code_of(caught.exception), "ledger_damaged_voucher")
        self.assertIn("两行分录", params_of(caught.exception)["reason"])


class LedgerLifecycleServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("ledger_i3_lifecycle_owner")
        cls.resource, cls.source = source_case(cls.owner, "I3-LIFECYCLE", amount="1000.00")
        cls.book = new_book(cls.owner, cls.resource)

    def payload(self, debit="100.00", *, number="DZ-1", memo="动态业务凭证"):
        return payload_for(self.source, number=number, memo=memo, lines=[
            {"account": "1002", "debit": debit}, {"account": "4001", "credit": debit}])

    def read(self):
        return read_account_ledger(self.owner, self.book.pk, "1002")

    def assert_ledger(self, result, *, entries, closing, revision=None, debit=None):
        self.assertEqual(result["totals"]["entry_count"], entries)
        self.assertEqual(result["closing_balance"]["net"], closing)
        self.assertEqual(result["opening_balance"]["net"], "1000.00")
        self.assertEqual(result["warnings"], [])
        if entries:
            self.assertEqual(result["entries"][-1]["balance"], result["closing_balance"])
            self.assertEqual(result["entries"][-1]["revision"], revision)
            self.assertEqual(result["entries"][-1]["debit"], debit)

    def test_full_lifecycle_keeps_every_stage_consistent(self):
        voucher = create_voucher(self.owner, self.book.pk, uuid4(), self.payload(),
                                 ready=False)
        self.assert_ledger(self.read(), entries=0, closing="1000.00")

        update_voucher(self.owner, self.book.pk, voucher["id"], 0, self.payload("150.00"),
                       ready=False)
        self.assert_ledger(self.read(), entries=0, closing="1000.00")

        update_voucher(self.owner, self.book.pk, voucher["id"], 1, self.payload("150.00"),
                       ready=True)
        self.assert_ledger(self.read(), entries=1, closing="1150.00", revision=2, debit="150.00")

        update_voucher(self.owner, self.book.pk, voucher["id"], 2, self.payload("250.00"),
                       ready=True)
        self.assert_ledger(self.read(), entries=1, closing="1250.00", revision=3, debit="250.00")

        reopen_voucher(self.owner, self.book.pk, voucher["id"], 3)
        self.assert_ledger(self.read(), entries=0, closing="1000.00")

        update_voucher(self.owner, self.book.pk, voucher["id"], 4, self.payload("300.00"),
                       ready=False)
        self.assert_ledger(self.read(), entries=0, closing="1000.00")

        update_voucher(self.owner, self.book.pk, voucher["id"], 5, self.payload("300.00"),
                       ready=True)
        self.assert_ledger(self.read(), entries=1, closing="1300.00", revision=6, debit="300.00")

    def test_reads_do_not_modify_vouchers_or_the_snapshot(self):
        voucher = create_voucher(self.owner, self.book.pk, uuid4(), self.payload(), ready=True)

        def snapshot():
            return (list(DynamicVoucher.objects.filter(book=self.book).values()),
                    list(DynamicVoucherLine.objects.filter(voucher__book=self.book).values()),
                    list(CaseContent.objects.filter(book=self.book).values()))

        before = snapshot()
        for _ in range(3):
            self.read()
        self.assertEqual(snapshot(), before)
        self.assertEqual(DynamicVoucher.objects.get(pk=voucher["id"]).revision, 0)

    def test_discarded_request_key_is_rejected_and_a_new_key_is_accepted(self):
        key, draft_payload = uuid4(), self.payload(number="DZ-TRASH")
        draft = create_voucher(self.owner, self.book.pk, key, draft_payload, ready=False)
        discard_draft(self.owner, self.book.pk, draft["id"], 0)
        self.assert_ledger(self.read(), entries=0, closing="1000.00")
        with self.assertRaises(VoucherDiscarded):
            create_voucher(self.owner, self.book.pk, key, draft_payload, ready=True)
        created = create_voucher(self.owner, self.book.pk, uuid4(), draft_payload, ready=True)
        self.assertEqual(created["number"], "DZ-TRASH")
        self.assert_ledger(self.read(), entries=1, closing="1100.00", revision=0, debit="100.00")


class LedgerServiceConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.owner = teacher("ledger_i3_concurrency_owner")
        self.resource, self.source = source_case(self.owner, "I3-CONCURRENCY", amount="1000.00")
        self.book = new_book(self.owner, self.resource)
        self.actor_id = self.owner.pk
        self.first = self.create("DZ-1", "100.00")
        self.create("DZ-2", "200.00")

    def create(self, number, debit):
        return create_voucher(self.owner, self.book.pk, uuid4(), payload_for(
            self.source, number=number, lines=[
                {"account": "1002", "debit": debit}, {"account": "4001", "credit": debit}],
        ), ready=True)

    def read(self, book=None):
        return read_account_ledger(self.owner, (book or self.book).pk, "1002")

    def read_with_calculation_gate(self, mutate):
        import teaching.dynamic_ledgers as module

        original = module._calculate_account_ledger
        reached, resume = Event(), Event()

        def gated(source):
            reached.set()
            if not resume.wait(15):
                raise TimeoutError("mutation did not finish")
            return original(source)

        def reader():
            try:
                actor = get_user_model().objects.get(pk=self.actor_id)
                with patch.object(module, "_calculate_account_ledger", gated):
                    return read_account_ledger(actor, self.book.pk, "1002")
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(reader)
            self.assertTrue(reached.wait(15), "service never reached the calculation")
            try:
                mutate()
            finally:
                resume.set()
            return pending.result(timeout=15)

    def read_with_snapshot_gate(self, mutate):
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
                    return read_account_ledger(actor, self.book.pk, "1002")
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(reader)
            self.assertTrue(reached.wait(15), "service never reached the snapshot statement")
            try:
                mutate()
            finally:
                resume.set()
            return pending.result(timeout=15)

    def test_update_committed_before_read_is_visible(self):
        update_voucher(self.owner, self.book.pk, self.first["id"], 0, payload_for(
            self.source, number="DZ-1", lines=[
                {"account": "1002", "debit": "777.00"}, {"account": "4001", "credit": "777.00"}],
        ), ready=True)
        result = self.read()
        self.assertEqual(result["entries"][0]["revision"], 1)
        self.assertEqual(result["entries"][0]["debit"], "777.00")
        self.assertEqual(result["closing_balance"]["net"], "1977.00")

    def test_update_after_read_is_not_visible_to_the_in_flight_calculation(self):
        def mutate():
            update_voucher(self.owner, self.book.pk, self.first["id"], 0, payload_for(
                self.source, number="DZ-1", lines=[
                    {"account": "1002", "debit": "999.00"},
                    {"account": "4001", "credit": "999.00"}],
            ), ready=True)

        result = self.read_with_calculation_gate(mutate)
        self.assertEqual(result["entries"][0]["revision"], 0)
        self.assertEqual(result["entries"][0]["debit"], "100.00")
        self.assertEqual(result["closing_balance"]["net"], "1300.00")
        self.assertEqual(self.read()["closing_balance"]["net"], "2199.00")

    def test_reopen_before_read_excludes_the_voucher(self):
        reopen_voucher(self.owner, self.book.pk, self.first["id"], 0)
        result = self.read()
        self.assertEqual([entry["voucher_number"] for entry in result["entries"]], ["DZ-2"])
        self.assertEqual(result["closing_balance"]["net"], "1200.00")

    def test_reopen_after_read_keeps_the_in_flight_version(self):
        def mutate():
            reopen_voucher(self.owner, self.book.pk, self.first["id"], 0)

        result = self.read_with_calculation_gate(mutate)
        self.assertEqual([entry["voucher_number"] for entry in result["entries"]],
                         ["DZ-1", "DZ-2"])
        self.assertEqual(result["closing_balance"]["net"], "1300.00")
        self.assertEqual(self.read()["closing_balance"]["net"], "1200.00")

    def test_reopen_then_promote_shows_the_new_revision(self):
        reopen_voucher(self.owner, self.book.pk, self.first["id"], 0)
        update_voucher(self.owner, self.book.pk, self.first["id"], 1, payload_for(
            self.source, number="DZ-1", lines=[
                {"account": "1002", "debit": "350.00"}, {"account": "4001", "credit": "350.00"}],
        ), ready=True)
        result = self.read()
        self.assertEqual(result["entries"][0]["revision"], 2)
        self.assertEqual(result["closing_balance"]["net"], "1550.00")

    def test_two_readers_observe_the_same_result(self):
        barrier = Barrier(2)

        def reader():
            try:
                actor = get_user_model().objects.get(pk=self.actor_id)
                barrier.wait(15)
                return read_account_ledger(actor, self.book.pk, "1002")
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [future.result(timeout=15) for future in
                       (pool.submit(reader), pool.submit(reader))]
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0]["totals"]["entry_count"], 2)

    def test_two_books_with_the_same_account_code_stay_isolated(self):
        other_resource, other_source = source_case(self.owner, "I3-CONCURRENCY-B", amount="1000.00")
        other = new_book(self.owner, other_resource)
        create_voucher(self.owner, other.pk, uuid4(), payload_for(
            other_source, number="DZ-9", lines=[
                {"account": "1002", "debit": "50.00"}, {"account": "4001", "credit": "50.00"}],
        ), ready=True)
        mine = self.read()
        theirs = self.read(other)
        self.assertEqual(mine["closing_balance"]["net"], "1300.00")
        self.assertEqual(theirs["closing_balance"]["net"], "1050.00")
        self.assertEqual([entry["voucher_number"] for entry in theirs["entries"]], ["DZ-9"])

    def test_group_revocation_mid_read_only_affects_the_next_query(self):
        result = self.read_with_snapshot_gate(lambda: self.owner.groups.clear())
        self.assertEqual(result["closing_balance"]["net"], "1300.00")
        actor = get_user_model().objects.get(pk=self.actor_id)
        with self.assertRaises(PermissionDenied):
            read_account_ledger(actor, self.book.pk, "1002")

    def test_deactivation_mid_read_only_affects_the_next_query(self):
        result = self.read_with_snapshot_gate(
            lambda: get_user_model().objects.filter(pk=self.actor_id).update(is_active=False))
        self.assertEqual(result["closing_balance"]["net"], "1300.00")
        actor = get_user_model().objects.get(pk=self.actor_id)
        with self.assertRaises(PermissionDenied):
            read_account_ledger(actor, self.book.pk, "1002")


class LedgerDamagedServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("ledger_i3_damaged_owner")
        cls.other = teacher("ledger_i3_other_teacher")

    def make_book(self, code="I3-DAMAGED"):
        resource, source = source_case(self.owner, code)
        return new_book(self.owner, resource), source

    def raw_voucher(self, book, number, lines, *, day=date(2026, 12, 10)):
        voucher = DynamicVoucher.objects.create(
            book=book, number=number, date=day, business_id=uuid4(), memo="损坏凭证",
            status=DynamicVoucher.Status.READY, revision=1, request_key=uuid4(),
            creation_fingerprint=fingerprint(),
        )
        DynamicVoucherLine.objects.bulk_create([
            DynamicVoucherLine(voucher=voucher, position=index, **line)
            for index, line in enumerate(lines, 1)
        ])
        return voucher

    def test_unauthorized_and_unknown_books_are_denied(self):
        book, _ = self.make_book("I3-DAMAGED-AUTH")
        student = get_user_model().objects.create_user("i3_damaged_student")
        with self.assertRaisesMessage(PermissionDenied, "仅教师可以初始化及访问自有案例账套。"):
            read_account_ledger(student, book.pk, "1002")
        with self.assertRaisesMessage(PermissionDenied, "无法访问该动态账套。"):
            read_account_ledger(self.other, book.pk, "1002")
        with self.assertRaisesMessage(PermissionDenied, "无法访问该动态账套。"):
            read_account_ledger(self.owner, uuid4(), "1002")

    def test_missing_snapshot_is_reported_before_the_date_check(self):
        book, _ = self.make_book("I3-DAMAGED-SNAPSHOT")
        snapshot = CaseContent.objects.get(book=book)
        snapshot.document_attachments.all().delete()
        CaseAssessment.objects.filter(content=snapshot).delete()
        snapshot.delete()
        with self.assertRaises(ValidationError) as caught:
            read_account_ledger(self.owner, book.pk, "1002", start_date="2026/12/01")
        self.assertEqual(code_of(caught.exception), "book_snapshot_missing")

    def test_damaged_snapshot_variants_keep_their_codes(self):
        book, _ = self.make_book("I3-DAMAGED-SNAPSHOT2")
        cases = [
            ("科目表不是列表", {"accounts": {}}),
            ("期初不平衡", {"opening_balances": [{"account": "1002", "debit": "2.00"}]}),
            ("期初科目不存在", {"opening_balances": [{"account": "9999", "debit": "1.00"}]}),
            ("期初科目重复", {"opening_balances": [
                {"account": "1002", "debit": "1.00"},
                {"account": "1002", "credit": "1.00"},
            ]}),
            ("期间无效", {"company": {"period_start": "2026-12-31", "period_end": "2026-12-01"}}),
        ]
        for label, changes in cases:
            with self.subTest(case=label):
                original = CaseContent.objects.filter(book=book).values(*changes).get()
                try:
                    CaseContent.objects.filter(book=book).update(**changes)
                    with self.assertRaises(ValidationError) as caught:
                        read_account_ledger(self.owner, book.pk, "1002")
                    self.assertEqual(code_of(caught.exception), "ledger_snapshot_damaged")
                finally:
                    CaseContent.objects.filter(book=book).update(**original)

    def test_date_and_account_errors_keep_field_codes(self):
        book, _ = self.make_book("I3-DAMAGED-INPUT")
        cases = [
            ({"start_date": "2026-11-30"}, "start_date", "date_out_of_period"),
            ({"end_date": "2027-01-01"}, "end_date", "date_out_of_period"),
            ({"start_date": "2026-12-20", "end_date": "2026-12-10"}, "end_date",
             "date_range_invalid"),
            ({"start_date": "2026/12/01"}, "start_date", "date_invalid"),
            ({"account_code": "9999"}, "account_code", "account_not_found"),
        ]
        for kwargs, field, code in cases:
            with self.subTest(kwargs=kwargs):
                arguments = {"account_code": "1002", **kwargs}
                with self.assertRaises(ValidationError) as caught:
                    read_account_ledger(self.owner, book.pk, **arguments)
                self.assertEqual(code_of(caught.exception, field), code)

    def test_parent_accounts_are_rejected_through_the_service(self):
        resource, content = source_case(self.owner, "I3-DAMAGED-PARENT")
        content.accounts = CHART
        content.opening_balances = CHART_OPENING
        content.save(update_fields=["accounts", "opening_balances"])
        book = new_book(self.owner, resource)
        with self.assertRaises(ValidationError) as caught:
            read_account_ledger(self.owner, book.pk, "1001")
        self.assertEqual(code_of(caught.exception, "account_code"), "account_not_postable")
        self.assertIn("3B-2B", caught.exception.error_dict["account_code"][0].message)

    def test_voucher_damage_variants_keep_their_codes(self):
        cases = [
            ("零分录", [], "两行分录"),
            ("两边皆空", [{"account_code": "1002"}, {"account_code": "4001"}], "借方或贷方"),
            ("未知科目", [
                {"account_code": "9999", "debit": Decimal("1.00")},
                {"account_code": "4001", "credit": Decimal("1.00")},
            ], "未知科目"),
        ]
        for label, lines, reason in cases:
            with self.subTest(case=label):
                book, _ = self.make_book(f"I3-DAMAGED-V-{label}")
                self.raw_voucher(book, "DZ-BAD", lines)
                with self.assertRaises(ValidationError) as caught:
                    read_account_ledger(self.owner, book.pk, "1002")
                self.assertEqual(code_of(caught.exception), "ledger_damaged_voucher")
                self.assertIn(reason, params_of(caught.exception)["reason"])

        book, _ = self.make_book("I3-DAMAGED-V-UNBAL")
        self.raw_voucher(book, "DZ-BAD", [
            {"account_code": "1002", "debit": Decimal("1.00")},
            {"account_code": "4001", "credit": Decimal("2.00")},
        ])
        with self.assertRaises(ValidationError) as caught:
            read_account_ledger(self.owner, book.pk, "1002")
        self.assertEqual(code_of(caught.exception), "ledger_unbalanced_voucher")
        self.assertEqual(params_of(caught.exception)["difference"], "-1.00")
        self.assertIn("借贷不平衡", caught.exception.error_dict["book"][0].message)

    def test_parent_account_line_and_too_many_lines_are_damaged(self):
        resource, content = source_case(self.owner, "I3-DAMAGED-LINES")
        content.accounts = CHART
        content.opening_balances = CHART_OPENING
        content.save(update_fields=["accounts", "opening_balances"])
        book = new_book(self.owner, resource)
        self.raw_voucher(book, "DZ-PARENT-LINE", [
            {"account_code": "1000", "debit": Decimal("1.00")},
            {"account_code": "4001", "credit": Decimal("1.00")},
        ])
        with self.assertRaises(ValidationError) as caught:
            read_account_ledger(self.owner, book.pk, "1002")
        self.assertIn("父级科目", params_of(caught.exception)["reason"])

        lines = [{"account_code": "1002", "debit": Decimal("30.00")}]
        lines += [{"account_code": "4001", "credit": Decimal("1.00")}] * 30
        book2, _ = self.make_book("I3-DAMAGED-31LINES")
        self.raw_voucher(book2, "DZ-31", lines)
        with self.assertRaises(ValidationError) as caught:
            read_account_ledger(self.owner, book2.pk, "1002")
        self.assertIn("30 行", params_of(caught.exception)["reason"])

    def test_voucher_before_the_period_is_damaged(self):
        book, _ = self.make_book("I3-DAMAGED-EARLY")
        self.raw_voucher(book, "DZ-EARLY", [
            {"account_code": "1002", "debit": Decimal("1.00")},
            {"account_code": "4001", "credit": Decimal("1.00")},
        ], day=date(2026, 11, 30))
        with self.assertRaises(ValidationError) as caught:
            read_account_ledger(self.owner, book.pk, "1002")
        self.assertIn("早于账套会计期间", params_of(caught.exception)["reason"])

    def test_damaged_voucher_after_the_end_date_is_excluded(self):
        book, source = self.make_book("I3-DAMAGED-AFTER")
        create_voucher(self.owner, book.pk, uuid4(), payload_for(
            source, number="DZ-OK", lines=[
                {"account": "1002", "debit": "9.00"}, {"account": "4001", "credit": "9.00"}],
        ), ready=True)
        self.raw_voucher(book, "DZ-LATE", [], day=date(2027, 1, 5))
        result = read_account_ledger(self.owner, book.pk, "1002", end_date="2026-12-31")
        self.assertEqual(result["totals"]["entry_count"], 1)
        self.assertEqual(result["closing_balance"]["net"], "5009.00")

    def test_capacity_is_checked_before_voucher_integrity(self):
        book, _ = self.make_book("I3-DAMAGED-PRIORITY")
        vouchers = [
            DynamicVoucher(
                id=uuid4(), book=book, number=f"DZ-{index:05d}", date=date(2026, 12, 10),
                business_id=uuid4(), memo="批量", status=DynamicVoucher.Status.READY,
                revision=1, request_key=uuid4(), creation_fingerprint=fingerprint(),
            )
            for index in range(1, 2002)
        ]
        DynamicVoucher.objects.bulk_create(vouchers, batch_size=500)
        lines = []
        for voucher in vouchers:
            lines.append(DynamicVoucherLine(voucher=voucher, position=1, account_code="1002",
                                            debit=Decimal("1.00")))
            lines.append(DynamicVoucherLine(voucher=voucher, position=2, account_code="4001",
                                            credit=Decimal("1.00")))
        DynamicVoucherLine.objects.bulk_create(lines, batch_size=1000)
        self.raw_voucher(book, "DZ-ZERO", [])
        with self.assertRaises(ValidationError) as caught:
            read_account_ledger(self.owner, book.pk, "1002")
        inner = caught.exception.error_dict["book"][0]
        self.assertEqual(inner.code, "ledger_capacity_exceeded")
        self.assertEqual(inner.params["scope"], "vouchers")
        self.assertFalse(inner.params["truncated"])
