"""3B-3C-FINAL acceptance against immutable 3B-3T-01 Git objects."""

import hashlib
import json
import os
import re
import subprocess
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest import skipUnless
from uuid import NAMESPACE_URL, uuid4, uuid5

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from .dynamic_ledgers import load_report_state, serialize_cents
from .dynamic_vouchers import create_voucher
from .models import AccountingBook, Case, CaseContent, CaseResource, DynamicVoucher, DynamicVoucherLine
from .reports.closing import analyze_closing
from .reports.income_statement import calculate_income_statement
from .reports.income_trace import IncomeTraceError, trace_income_statement
from .test_accounting_books import teacher

FIXTURE_COMMIT = "893f3bd38651888a65b46e25242f324be138e6b5"
FIXTURE_DIR = "tests/fixtures/reports"
FIXTURE_REPO = os.environ.get("K0_FINAL_FIXTURE_REPO")
GOLDEN_IDS = ("G01", "G03", "G04", "G05", "G06", "G07", "G08")
SYNTHETIC_IDS = tuple(f"S{number:02}" for number in range(1, 13))
DETAILS = {
    "IS_OPERATING_REVENUE": (-1, ("6001", "6051")),
    "IS_OPERATING_COST": (1, ("6401", "6402")),
    "IS_TAXES_AND_SURCHARGES": (1, ("6403",)),
    "IS_SELLING_EXPENSES": (1, ("6601",)),
    "IS_ADMIN_EXPENSES": (1, ("6602",)),
    "IS_FINANCE_EXPENSES": (1, ("6603",)),
    "IS_INTEREST_EXPENSE": (1, ()),
    "IS_ASSET_IMPAIRMENT_LOSS": (-1, ()),
    "IS_NON_OPERATING_INCOME": (-1, ("6301",)),
    "IS_NON_OPERATING_EXPENSE": (1, ("6711",)),
    "IS_INCOME_TAX_EXPENSE": (1, ("6801",)),
}
FORMULAS = {
    "IS_OPERATING_PROFIT": (
        ("IS_OPERATING_REVENUE", 1), ("IS_OPERATING_COST", -1), ("IS_TAXES_AND_SURCHARGES", -1),
        ("IS_SELLING_EXPENSES", -1), ("IS_ADMIN_EXPENSES", -1), ("IS_FINANCE_EXPENSES", -1),
        ("IS_ASSET_IMPAIRMENT_LOSS", 1),
    ),
    "IS_PROFIT_BEFORE_TAX": (
        ("IS_OPERATING_PROFIT", 1), ("IS_NON_OPERATING_INCOME", 1), ("IS_NON_OPERATING_EXPENSE", -1),
    ),
    "IS_NET_PROFIT": (("IS_PROFIT_BEFORE_TAX", 1), ("IS_INCOME_TAX_EXPENSE", -1)),
}
ITEMS = (
    *tuple(DETAILS)[:8], "IS_OPERATING_PROFIT", "IS_NON_OPERATING_INCOME", "IS_NON_OPERATING_EXPENSE",
    "IS_PROFIT_BEFORE_TAX", "IS_INCOME_TAX_EXPENSE", "IS_NET_PROFIT",
)


def fixture_files(repository=FIXTURE_REPO):
    def read(name):
        return subprocess.check_output(
            ["git", "-C", str(Path(repository)), "show", f"{FIXTURE_COMMIT}:{FIXTURE_DIR}/{name}"],
        )

    blobs = {}
    for row in read("manifest.sha256").decode("utf-8").splitlines():
        digest, name = row.split(maxsplit=1)
        contents = read(name)
        if hashlib.sha256(contents).hexdigest() != digest:
            raise AssertionError(f"Fixture SHA-256 mismatch: {name}")
        blobs[name] = contents
    cases = {case_id: json.loads(blobs[f"{group}/K0-{case_id}.json"])
             for group, ids in (("golden", GOLDEN_IDS), ("synthetic", SYNTHETIC_IDS)) for case_id in ids}
    if len(blobs) != 23 or sum(name.endswith(".json") for name in blobs) != len(cases):
        raise AssertionError("Unexpected fixed manifest contents")
    return cases


def transfer_from_fixture(fixture):
    """Independent net debit for vouchers whose account set is exactly the T2 pair."""
    return sum(
        row["debit_cents"] - row["credit_cents"]
        for voucher in fixture["vouchers"] if {line["account_code"] for line in voucher["lines"]} == {"4103", "4104"}
        for row in voucher["lines"] if row["account_code"] == "4103"
    )


@skipUnless(FIXTURE_REPO, "set K0_FINAL_FIXTURE_REPO to the fixed fixture Git repository")
class IncomeFinalFixtureTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("income_final")
        cls.fixtures = fixture_files()

    def import_book(self, key, *, linked=True, keep_closing=True, native_writer=False):
        fixture = self.fixtures[key]
        period = fixture["company"]["book"]["period"]
        resource = CaseResource.objects.create(creator=self.owner, code=f"FINAL-{key}-{uuid4().hex[:8]}",
                                               title=fixture["title"], mode=Case.Mode.INDIVIDUAL)
        book = AccountingBook.objects.create(resource=resource, source_revision=resource.revision,
                                            created_by=self.owner, request_key=uuid4())
        declared = fixture["case_businesses"]

        def identifier(label):
            return uuid5(NAMESPACE_URL, f"k0-final/{key}/{label}")

        business_ids = {row["id"]: identifier(row["id"]) for row in declared}
        by_memo = {}
        for row in declared:
            self.assertNotIn(row["memo"], by_memo)
            by_memo[row["memo"]] = row

        CaseContent.objects.create(
            book=book, company={"name": fixture["company"]["name"], "period_start": period["start"],
                                "period_end": period["end"]},
            accounts=[{**row, "parent_code": row["parent"]} for row in fixture["accounts"]],
            opening_balances=[{"account": row["code"], "debit": serialize_cents(row["debit_cents"]),
                               "credit": serialize_cents(row["credit_cents"])} for row in fixture["opening"]],
            transactions=[{**row, "id": str(business_ids[row["id"]])} for row in declared],
        )
        for row in declared:
            if row["status"] == "draft":
                # This mirrors the declared unfinished business as model state;
                # no amounts are invented for its missing voucher.
                DynamicVoucher.objects.create(
                    book=book, date=row["date"], memo=row["memo"], business_id=business_ids[row["id"]],
                    request_key=uuid4(), creation_fingerprint="0" * 64, status=DynamicVoucher.Status.DRAFT,
                )

        unmatched = []
        first_sequence = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for index, posting in enumerate(fixture["vouchers"]):
            if not keep_closing and posting["type"] == "closing":
                continue
            # K0 v1.0 fixture vouchers omit business_id. Exact unique memo matching
            # after removing the documented display suffix supplies a test crosswalk.
            # A transaction date is never used to infer coverage.
            memo = re.sub(r"（(?:业务|结转)）$", "", posting["memo"])
            declared_row = by_memo.get(memo) if linked else None
            if declared_row is None:
                unmatched.append(posting["number"])
                business_id = identifier(f"unlinked/{posting['number']}")
            else:
                business_id = business_ids[declared_row["id"]]
            if native_writer:
                self.assertIsNotNone(declared_row)
                create_voucher(
                    self.owner, book.pk, uuid4(),
                    {"number": f"{key}-{index + 1:03}", "date": posting["date"], "memo": posting["memo"],
                     "business_id": str(business_id),
                     "lines": [
                         {"account": row["account_code"],
                          "debit": serialize_cents(row["debit_cents"]) if row["debit_cents"] else None,
                          "credit": serialize_cents(row["credit_cents"]) if row["credit_cents"] else None}
                         for row in posting["lines"]
                     ]}, ready=True,
                )
                continue
            voucher = DynamicVoucher.objects.create(
                book=book, number=posting["number"], date=posting["date"], memo=posting["memo"],
                business_id=business_id, request_key=uuid4(), creation_fingerprint="0" * 64,
                status=DynamicVoucher.Status.READY,
            )
            # The freeze specifies array order but no creation time. Distinct
            # adapter timestamps preserve that sequence even on Windows clock ties.
            DynamicVoucher.objects.filter(pk=voucher.pk).update(created_at=first_sequence + timedelta(seconds=index))
            DynamicVoucherLine.objects.bulk_create([
                DynamicVoucherLine(voucher=voucher, position=row["position"], account_code=row["account_code"],
                                   debit=Decimal(row["debit_cents"]) / 100 if row["debit_cents"] else None,
                                   credit=Decimal(row["credit_cents"]) / 100 if row["credit_cents"] else None)
                for row in posting["lines"]
            ])
        return book, unmatched

    def figures(self, fixture, column):
        expected = fixture["expected"]["income_statement"]["amounts"][column]
        if expected is None:
            return (None,) * 14
        default = "0.00" if fixture["expected"]["income_statement"]["zero_default"] else None
        return tuple(expected.get(item, None if item == "IS_INTEREST_EXPENSE" else default) for item in ITEMS)

    def verify_traces(self, fixture, statement):
        business = [voucher for voucher in fixture["vouchers"] if voucher["type"] == "business"]
        rows = {item.id: item for item in statement.items}
        for item in ITEMS:
            for col, amount in (("period", rows[item].period_cents), ("ytd", rows[item].ytd_cents)):
                if amount is None:
                    with self.assertRaisesMessage(IncomeTraceError, "report_column_unavailable"):
                        trace_income_statement(statement, item, col, state_digest=statement.state_digest)
                    continue
                trace = trace_income_statement(statement, item, col, state_digest=statement.state_digest)
                self.assertEqual(trace.amount_cents, amount)
                if item in FORMULAS:
                    self.assertEqual(trace.vouchers, ())
                    self.assertEqual(tuple((term.item_id, term.sign) for term in trace.formula.terms), FORMULAS[item])
                    self.assertEqual(sum(term.amount_cents for term in trace.formula.terms), amount)
                    for term in trace.formula.terms:
                        child = rows[term.item_id]
                        self.assertEqual(term.amount_cents, term.sign * getattr(child, f"{col}_cents"))
                    continue
                sign, codes = DETAILS[item]
                expected = [
                    (voucher["number"], voucher["date"], line["position"], line["account_code"],
                     line["debit_cents"], line["credit_cents"],
                     sign * (line["debit_cents"] - line["credit_cents"]))
                    for voucher in business for line in voucher["lines"] if line["account_code"] in codes
                ]
                self.assertEqual(
                    [(voucher.number, voucher.date, line.position, line.account_code, line.debit_cents,
                      line.credit_cents, line.amount_cents) for voucher in trace.vouchers for line in voucher.lines],
                    expected,
                )
                self.assertEqual(sum(row[-1] for row in expected), amount)
                self.assertEqual(trace.total_vouchers, len({row[0] for row in expected}))

    def check_cases(self, ids):
        for key in ids:
            with self.subTest(case=key):
                self.check_case(key)

    def check_case(self, key):
        fixture = self.fixtures[key]
        expected = fixture["expected"]
        book, unmatched = self.import_book(key)
        self.assertEqual(unmatched, ["记-003", "记-004"] if key == "S02" else [])
        snapshot = load_report_state(self.owner, book.pk)
        with CaptureQueriesContext(connection) as queries:
            closing = analyze_closing(snapshot)
            report = calculate_income_statement(snapshot)
            self.verify_traces(fixture, report)
        self.assertEqual(len(queries), 0)
        self.assertEqual(tuple(row.id for row in report.items), ITEMS)
        amounts = {column: tuple(None if (value := getattr(row, f"{column}_cents")) is None
                                 else serialize_cents(value) for row in report.items) for column in ("period", "ytd")}
        observed = {
            "period_net": amounts["period"][-1], "ytd_net": amounts["ytd"][-1],
            "blocked": report.blocked, "v12": report.v12.status, "v12_reasons": report.v12.reasons,
            "transfer": closing.transfer_net_cents, "year_opening": snapshot.flags["year_opening_reason"],
            "ytd_reason": report.ytd_reason, "codes": sorted({row.code for row in report.diagnostics}),
        }
        print(f"FINAL {key} {json.dumps(observed, ensure_ascii=False, sort_keys=True)}", flush=True)
        self.assertEqual(report.blocked, expected["income_statement"]["status"] == "blocked")
        self.assertEqual(amounts["period"], self.figures(fixture, "period"), "period values")
        if key == "S04":
            # 3B-3C-FINAL explicitly supersedes the fixture's opening dependency.
            self.assertIsNone(expected["income_statement"]["amounts"]["ytd"])
            self.assertEqual(amounts["ytd"], amounts["period"])
            self.assertTrue(snapshot.flags["cumulative_available"])
        else:
            self.assertEqual(amounts["ytd"], self.figures(fixture, "ytd"), "ytd values")
            self.assertEqual(snapshot.flags["cumulative_available"], expected["availability"]["ytd"]["available"])
        self.assertEqual(snapshot.flags["year_opening_available"], expected["availability"]["year_opening"]["available"])
        self.assertEqual(snapshot.flags["year_opening_reason"], expected["availability"]["year_opening"]["reason"])
        if key == "S12":
            self.assertEqual(expected["availability"]["ytd"]["reason"], "opening_incomplete")
            self.assertEqual(snapshot.flags["cumulative_reason"], "annual_activity_incomplete")
            self.assertEqual(report.ytd_reason, "income_statement_blocked")
            self.assertIn(("C20", "system"), {(row.code, row.owner) for row in report.diagnostics})
            self.assertIsNone(report.contributions)
        elif key != "S04":
            self.assertEqual(snapshot.flags["cumulative_reason"], expected["availability"]["ytd"]["reason"])
        if key in {"S02", "S11"}:
            self.assertIn(("C19d", "system", "annual_activity_incomplete"),
                          {(row.code, row.owner, row.reason) for row in report.diagnostics})
        self.assertEqual(closing.transfer_net_cents, transfer_from_fixture(fixture))
        for observed_row, posting in zip(closing.vouchers, fixture["vouchers"], strict=True):
            self.assertEqual(observed_row.number, posting["number"])
            self.assertEqual(observed_row.kind == "T4", posting["type"] == "business")

        closing_numbers = {row["number"] for row in fixture["vouchers"] if row["type"] == "closing"}
        if closing_numbers:
            before = replace(snapshot, vouchers=tuple(row for row in snapshot.vouchers
                                                      if row["number"] not in closing_numbers))
            self.assertEqual(analyze_closing(before).business_movements, closing.business_movements)

        v12 = expected["v12"]
        subjects = {row["code"] for row in fixture["accounts"] if row["kind"] in {"income", "expense"}}
        subjects.add("4103")
        if v12["net_profit_cents"] is not None:
            # Verify the arithmetic even where the report cannot certify the
            # 4103 opening provenance or an unmapped item blocks the statement.
            audited = closing.transfer_net_cents + sum(
                row["opening_net_cents"] - row["closing_net_cents"] for row in expected["ledger"]
                if row["code"] in subjects
            )
            self.assertEqual(audited, v12["net_profit_cents"])
            for row in expected["ledger"]:
                if row["code"] in subjects:
                    direct = snapshot.direct[row["code"]]
                    self.assertEqual((direct["opening_net"], direct["closing_net"]),
                                     (row["opening_net_cents"], row["closing_net_cents"]))
        if key in {"G03", "S10"}:
            self.assertTrue(v12["applicable"])
            self.assertEqual(report.v12.status, "not_applicable")
            self.assertEqual(report.v12.reasons, ("current_profit_opening_origin_unverified",))
            self.assertEqual(report.items[-1].period_cents, v12["net_profit_cents"])
        elif v12["applicable"]:
            self.assertEqual(report.v12.status, "passed")
            self.assertEqual(report.v12.difference_cents, v12["diff_cents"])
            self.assertEqual(report.items[-1].period_cents, v12["net_profit_cents"])
        else:
            self.assertEqual(report.v12.status, "not_applicable")
        if key == "G07":
            self.assertIn(("C03b", "6117", "block_report"),
                          {(row.code, row.account_code, row.severity) for row in report.diagnostics})
        if key == "S10":
            forward_only = replace(snapshot, vouchers=snapshot.vouchers[:1])
            self.assertEqual(analyze_closing(forward_only).transfer_net_cents, 6_000_000)
            self.assertEqual(closing.transfer_net_cents, 3_000_000)

    def test_seven_golden_cases(self):
        self.check_cases(GOLDEN_IDS)

    def test_twelve_synthetic_cases(self):
        self.check_cases(SYNTHETIC_IDS)

    def test_golden_01_explicit_exclude_closing_variant_preserves_all_current_amounts(self):
        with_closing, _ = self.import_book("G01")
        before_closing, _ = self.import_book("G01", keep_closing=False)
        full = load_report_state(self.owner, with_closing.pk)
        variant = load_report_state(self.owner, before_closing.pk)
        self.assertEqual(analyze_closing(full).business_movements, analyze_closing(variant).business_movements)
        self.assertEqual(tuple(item.period_cents for item in calculate_income_statement(full).items),
                         tuple(item.period_cents for item in calculate_income_statement(variant).items))
        expected = self.fixtures["G01"]["variants"][0]["expected_overrides"]["net_profit_cents"]
        self.assertEqual(calculate_income_statement(variant).items[-1].period_cents, expected)

    def test_matching_dates_without_business_ids_are_not_annual_completion(self):
        unlinked, unlinked_vouchers = self.import_book("G01", linked=False)
        linked, _ = self.import_book("G01")
        self.assertEqual(len(unlinked_vouchers), 11)
        missing = load_report_state(self.owner, unlinked.pk)
        completed = load_report_state(self.owner, linked.pk)
        self.assertEqual([row["date"] for row in missing.vouchers], [row["date"] for row in completed.vouchers])
        self.assertTrue(missing.flags["year_opening_available"])
        self.assertEqual(missing.flags["cumulative_reason"], "annual_activity_incomplete")
        self.assertTrue(completed.flags["cumulative_available"])

    def test_zero_period_and_missing_or_unfinished_business_evidence_remain_distinct(self):
        zero, _ = self.import_book("S11")
        zero_result = calculate_income_statement(load_report_state(self.owner, zero.pk))
        self.assertEqual(zero_result.items[-1].period_cents, 0)
        self.assertFalse(zero_result.ytd_available)

        incomplete, _ = self.import_book("G01")
        snapshot = incomplete.content_snapshot
        missing = uuid4()
        # Same day as existing ready vouchers, but a distinct business ID.
        snapshot.transactions.append({"id": str(missing), "date": "2026-01-31", "status": "ready"})
        snapshot.save(update_fields=["transactions"])
        absent = load_report_state(self.owner, incomplete.pk)
        self.assertTrue(absent.flags["year_opening_available"])
        self.assertEqual(absent.flags["cumulative_reason"], "annual_activity_incomplete")

        snapshot.transactions[-1]["status"] = "draft"
        snapshot.save(update_fields=["transactions"])
        DynamicVoucher.objects.create(
            book=incomplete, date="2026-01-31", memo="unfinished", business_id=missing,
            request_key=uuid4(), creation_fingerprint="0" * 64, status=DynamicVoucher.Status.DRAFT,
        )
        unfinished = load_report_state(self.owner, incomplete.pk)
        result = calculate_income_statement(unfinished)
        self.assertEqual(result.items[-1].period_cents, 6_750_000)
        self.assertEqual(result.ytd_reason, "annual_activity_incomplete")
        self.assertIn("C19d", {row.code for row in result.diagnostics})
        self.assertNotEqual(unfinished.state_digest, absent.state_digest)

    def test_writer_number_format_gap_and_ascii_replay_of_golden_01(self):
        original, _ = self.import_book("G01")
        snapshot = original.content_snapshot
        for index, (fixture, stored) in enumerate(zip(self.fixtures["G01"]["vouchers"],
                                                       original.vouchers.order_by("created_at"), strict=True), start=1):
            payload = {"number": fixture["number"], "memo": fixture["memo"], "date": fixture["date"],
                       "business_id": str(stored.business_id), "lines": [
                           {"account": row["account_code"],
                            "debit": serialize_cents(row["debit_cents"]) if row["debit_cents"] else None,
                            "credit": serialize_cents(row["credit_cents"]) if row["credit_cents"] else None}
                           for row in fixture["lines"]
                       ]}
            with self.assertRaises(ValidationError) as error:
                create_voucher(self.owner, original.pk, uuid4(), payload, ready=True)
            self.assertEqual(set(error.exception.error_dict), {"number"})
            payload["number"] = f"REPLAY-{index:03}"
            create_voucher(self.owner, original.pk, uuid4(), payload, ready=True)
        original.vouchers.exclude(number__startswith="REPLAY-").delete()
        replay = load_report_state(self.owner, original.pk)
        self.assertEqual(len(replay.vouchers), 11)
        self.assertEqual(snapshot.company["period_start"], "2026-01-01")
        report = calculate_income_statement(replay)
        self.assertEqual(report.items[-1].period_cents, 6750000)
        income = trace_income_statement(report, "IS_OPERATING_REVENUE", "ytd", state_digest=report.state_digest)
        self.assertEqual([(row.number, row.lines[0].position) for row in income.vouchers], [("REPLAY-004", 2)])
