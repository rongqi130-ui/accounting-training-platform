"""Exercise the joined K0 backend through its formal Django endpoints."""

from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from . import test_report_income_final as fixed
from .dynamic_ledgers import load_report_state
from .dynamic_vouchers import create_voucher
from .models import CaseContent, DynamicVoucher, DynamicVoucherLine
from .reports.report_service import BALANCE, INCOME, calculate_reports
from .reports.template import REPORT_ITEMS
from .reports.trace import trace_payload
from .test_accounting_books import teacher


def endpoint(action, book=None):
    return reverse(f"reports:{action}", kwargs={"book_id": book.pk} if book else {})


class IntegratedReportApiTests(TestCase):
    import_book = fixed.IncomeFinalFixtureTests.import_book

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("integrated_report_owner")
        cls.foreign_teacher = teacher("integrated_report_foreign")
        cls.student = get_user_model().objects.create_user("integrated_report_student")
        cls.fixtures = fixed.fixture_files(Path(__file__).resolve().parents[1])

    def setUp(self):
        self.client.force_login(self.owner)

    def get(self, action, book=None, **params):
        response = self.client.get(endpoint(action, book), params)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertEqual(response["Content-Type"], "application/json; charset=utf-8")
        self.assertNotIn("ETag", response)
        return response

    def assert_amounts(self, payload, expected, kind, key):
        self.assertEqual(tuple(row["id"] for row in payload["items"]), REPORT_ITEMS[kind])
        for row in payload["items"]:
            self.assertIn("level", row)
            self.assertIn("section", row)
            if kind == INCOME:
                self.assertIsNone(row["section"])
        for column, values in expected["amounts"].items():
            if key == "S04" and column == "ytd":
                values = expected["amounts"]["period"]  # annual activity is independent of opening usability
            with self.subTest(column=column):
                reference = []
                for item in REPORT_ITEMS[kind]:
                    default = "0.00" if expected["zero_default"] and item != "IS_INTEREST_EXPENSE" else None
                    reference.append(None if values is None else values.get(item, default))
                self.assertEqual([row["amounts"][column] for row in payload["items"]], reference)

    def test_all_fixed_cases_through_formal_api_with_g01_and_g08_verified_at_voucher_entry(self):
        for key, fixture in self.fixtures.items():
            with self.subTest(case=key):
                native = key in {"G01", "G08"}
                book, unmatched = self.import_book(key, native_writer=native)
                self.assertEqual(unmatched, ["记-003", "记-004"] if key == "S02" else [])
                with patch("teaching.reports.report_service.load_report_state", wraps=load_report_state) as load:
                    state_response = self.get("state", book)
                    load.assert_called_once()
                self.assertEqual(state_response.status_code, 200)
                state = state_response.json()
                digest = state["state"]["digest"]
                balance = self.get("balance-sheet", book, state_digest=digest)
                income = self.get("income-statement", book, state_digest=digest)
                self.assertEqual((balance.status_code, income.status_code), (200, 200))
                balance, income = balance.json(), income.json()
                self.assertEqual(balance["state"]["digest"], digest)
                self.assertEqual(income["state"]["digest"], digest)
                self.assertEqual(balance["meta"]["voucher_digest"], income["meta"]["voucher_digest"])
                self.assert_amounts(balance, fixture["expected"][BALANCE], BALANCE, key)
                self.assert_amounts(income, fixture["expected"][INCOME], INCOME, key)
                for side, payload in ((BALANCE, balance), (INCOME, income)):
                    self.assertEqual(state["availability"]["year_opening" if side == BALANCE else "ytd"]["available"],
                                     payload["columns"][1]["available"])
                if key in {"G03", "S10"}:
                    self.assertEqual(income["meta"]["v12"]["reasons"], ["current_profit_opening_origin_unverified"])
                if key == "S10":
                    self.assertEqual(income["meta"]["v12"]["transfer_net"], "30000.00")
                if key == "S02":
                    self.assertTrue(state["availability"]["year_opening"]["available"])
                    self.assertEqual(state["availability"]["ytd"]["reason"], "annual_activity_incomplete")
                    self.assertIn("C19d", {row["code"] for row in income["checks"]})
                if key == "G05":
                    self.assertIn("C14c", {row["code"] for row in balance["checks"]})
                if key == "G07":
                    self.assertTrue(balance["columns"][0]["available"])
                    self.assertFalse(income["columns"][0]["available"])
                if key == "S12":
                    for payload in (income, balance):
                        self.assertIn(("C20", "system"), {(row["code"], row["owner"]) for row in payload["checks"]})
                if native:
                    self.assertEqual(book.vouchers.filter(status="ready").count(), len(fixture["vouchers"]))
                    data = self.get("trace", book, report=INCOME, item="IS_OPERATING_REVENUE",
                                    column="period", state_digest=digest).json()
                    self.assertEqual(data["amount"], "300000.00" if key == "G01" else "50000.00")
                    self.assertTrue(all(
                        line["number"].startswith(key + "-") for rule in data["rules"] for line in rule["vouchers"]
                    ))

    def test_template_and_access_routing_policy(self):
        book, _ = self.import_book("G08", native_writer=True)
        get_template = self.get("template")
        self.assertEqual(get_template.status_code, 200)
        self.assertEqual(get_template.json()["template"]["version"], "1.2.0")
        self.assertEqual([row["items"] for row in get_template.json()["reports"]], [28, 14])
        self.client.logout()
        for route in ("template", "state", "balance-sheet", "income-statement", "trace"):
            with self.subTest(route=route):
                response = self.get(route, None if route == "template" else book)
                self.assertEqual(response.status_code, 401)
        self.client.force_login(self.student)
        self.assertEqual(self.get("template").status_code, 404)
        denied = self.get("state", book)
        self.assertEqual(denied.status_code, 404)
        self.client.force_login(self.foreign_teacher)
        foreign = self.get("state", book)
        self.assertEqual(foreign.content, denied.content)
        self.client.force_login(self.owner)
        absent = self.client.get(f"/api/reports/books/{uuid4()}/state/")
        self.assertEqual((absent.status_code, absent.content), (404, foreign.content))
        book.status = "pending"
        book.save(update_fields=["status"])
        not_ready = self.get("income-statement", book)
        self.assertEqual((not_ready.status_code, not_ready.content), (404, foreign.content))
        self.assertEqual(self.client.get("/api/reports/books/not-a-uuid/state/").status_code, 404)

    def test_method_parameters_versions_and_unavailable_results(self):
        book, _ = self.import_book("G08", native_writer=True)
        special = Client(enforce_csrf_checks=True)
        special.force_login(self.owner)
        for method in ("head", "post", "options", "put"):
            denied = getattr(special, method)(endpoint("state", book))
            self.assertEqual((denied.status_code, denied["Allow"]), (405, "GET"))
        route = endpoint("trace", book)
        for tail in ("?report=income_statement", "?report=income_statement&report=balance_sheet",
                     "?x=1", "?state_digest=bad", "?" + "a&" * 1900):
            self.assertEqual(self.client.get(route + tail).status_code, 400)
        state = self.get("state", book).json()["state"]["digest"]
        stale = "sha256:" + "0" * 64
        for action, params in (
            ("balance-sheet", {}), ("income-statement", {}),
            ("trace", {"report": INCOME, "item": "IS_OPERATING_REVENUE", "column": "period"}),
        ):
            response = self.get(action, book, **params, state_digest=stale)
            self.assertEqual(response.status_code, 409)
            self.assertEqual(set(response.json()), {"error", "state"})
            self.assertEqual(response.json()["state"], {"digest": state})
        for report, item, column in (
            (INCOME, "IS_OPERATING_REVENUE", "ytd"), (BALANCE, "BS_CASH", "year_opening"),
            (INCOME, "IS_INTEREST_EXPENSE", "period"),
        ):
            response = self.get("trace", book, report=report, item=item, column=column, state_digest=state)
            self.assertEqual(response.status_code, 422)
            self.assertEqual(set(response.json()), {"error"})
            self.assertEqual(response.json()["error"]["code"], "report_column_unavailable")
        response = self.get("trace", book, report=INCOME, item="IS_OPERATING_REVENUE", column="closing",
                            state_digest=state)
        self.assertEqual(response.status_code, 400)
        voucher = book.vouchers.order_by("number").first()
        voucher.memo += "更新"
        voucher.save(update_fields=["memo"])
        response = self.get("income-statement", book, state_digest=state)
        self.assertEqual(response.status_code, 409)
        self.assertNotEqual(response.json()["state"]["digest"], state)

    def test_both_trace_shapes_reconcile_and_totals_only_reference_children(self):
        book, _ = self.import_book("G01", native_writer=True)
        state = load_report_state(self.owner, book.pk)
        with CaptureQueriesContext(connection) as captured:
            calculation = calculate_reports(state)
            for kind, item, first, second in (
                (BALANCE, "BS_CASH", "closing", "year_opening"),
                (INCOME, "IS_OPERATING_REVENUE", "period", "ytd"),
            ):
                for col in (first, second):
                    trace = trace_payload(calculation, kind, item, col, state.state_digest)
                    self.assertEqual(sum(Decimal(rule["contribution"]) for rule in trace["rules"]),
                                     Decimal(trace["amount"]))
                    self.assertEqual(trace["state"]["digest"], state.state_digest)
                    if col == "year_opening":
                        self.assertEqual(trace["total_vouchers"], 0)
                        self.assertTrue(all(not rule["vouchers"] for rule in trace["rules"]))
            for kind, item, col in ((BALANCE, "BS_TOTAL_ASSETS", "closing"),
                                    (INCOME, "IS_NET_PROFIT", "period")):
                trace = trace_payload(calculation, kind, item, col, state.state_digest)
                self.assertTrue(trace["rules"])
                self.assertTrue(all(rule["item"] and not rule["vouchers"] for rule in trace["rules"]))
                self.assertEqual(trace["total_vouchers"], 0)
        self.assertEqual(len(captured), 0)

    def test_sparse_opening_true_missing_and_shared_closure_diagnostics(self):
        book, _ = self.import_book("G01")
        snapshot = book.content_snapshot
        snapshot.opening_balances = [row for row in snapshot.opening_balances if row["account"] != "6001"]
        snapshot.save(update_fields=["opening_balances"])
        state = self.get("state", book).json()
        self.assertEqual(state["availability"]["year_opening"]["reason"], "opening_incomplete")
        self.assertTrue(state["availability"]["ytd"]["available"])
        balance = self.get("balance-sheet", book).json()
        self.assertTrue(balance["columns"][0]["available"])
        self.assertTrue(all(row["amounts"]["year_opening"] is None for row in balance["items"]))
        actual_missing, _ = self.import_book("S12")
        unavailable = self.get("balance-sheet", actual_missing).json()
        refusal = self.get("trace", actual_missing, report=BALANCE, item="BS_CASH", column="closing",
                           state_digest=unavailable["state"]["digest"])
        self.assertEqual(refusal.status_code, 422)
        self.assertNotIn("amount", refusal.json())

        snapshot.opening_balances[0]["debit"] = "9.00"
        snapshot.save(update_fields=["opening_balances"])
        failure = self.get("balance-sheet", book)
        self.assertEqual(failure.status_code, 500)
        self.assertEqual(failure.json()["error"]["code"], "report_data_missing")
        self.assertNotIn("params", failure.json()["error"])

        parent_book, _ = self.import_book("S03")
        validated = load_report_state(self.owner, parent_book.pk)
        validated.aggregate["1122"]["closing_net"] += 1
        with patch("teaching.reports.report_service.load_report_state", return_value=validated):
            damaged = self.get("balance-sheet", parent_book).json()
        self.assertFalse(damaged["columns"][0]["available"])
        self.assertIn(("C20", "system", "aggregate_closure_mismatch"),
                      {(row["code"], row["owner"], row.get("reason")) for row in damaged["checks"]})
        self.assertTrue(all(row["amounts"]["closing"] is None for row in damaged["items"]))
        self.assertNotIn("6000001", str(damaged["checks"]))

    def test_unsupported_income_and_mixed_voucher_remain_report_local(self):
        book, _ = self.import_book("G07")
        income = self.get("income-statement", book).json()
        self.assertEqual(self.get("trace", book, report=INCOME, item="IS_NET_PROFIT", column="period",
                                  state_digest=income["state"]["digest"]).status_code, 422)
        self.assertTrue(self.get("balance-sheet", book).json()["columns"][0]["available"])
        mixed, _ = self.import_book("G01", native_writer=True)
        business_id = mixed.vouchers.first().business_id
        create_voucher(self.owner, mixed.pk, uuid4(),
                       {"number": "MIXED-1", "date": "2026-01-31", "memo": "混合",
                        "business_id": str(business_id), "lines": [
                            {"account": "4103", "debit": "1.00"}, {"account": "1002", "credit": "1.00"},
                        ]}, ready=True)
        result = self.get("income-statement", mixed).json()
        self.assertFalse(result["columns"][0]["available"])
        self.assertIn("C05", {row["code"] for row in result["checks"]})
        self.assertTrue(self.get("balance-sheet", mixed).json()["columns"][0]["available"])

    def test_real_2000_voucher_boundary_and_200_voucher_trace_for_both_reports(self):
        book, _ = self.import_book("G01", native_writer=True)
        book.vouchers.all().delete()
        snapshot = book.content_snapshot
        business_id = snapshot.transactions[0]["id"]
        snapshot.transactions = snapshot.transactions[:1]
        snapshot.save(update_fields=["transactions"])
        ready = DynamicVoucher.objects.bulk_create([
            DynamicVoucher(book=book, number=f"CAP-{i:04}", date="2026-01-10", memo="容量校验",
                           business_id=business_id, request_key=uuid4(), creation_fingerprint="0" * 64,
                           status=DynamicVoucher.Status.READY)
            for i in range(2000)
        ])
        DynamicVoucherLine.objects.bulk_create([
            line for voucher in ready for line in (
                DynamicVoucherLine(voucher=voucher, position=1, account_code="1002", debit="1.00"),
                DynamicVoucherLine(voucher=voucher, position=2, account_code="6001", credit="1.00"),
            )
        ])
        state = self.get("state", book)
        self.assertEqual(state.status_code, 200)
        digest = state.json()["state"]["digest"]
        for kind, item, column in ((BALANCE, "BS_CASH", "closing"), (INCOME, "IS_OPERATING_REVENUE", "period")):
            trace = self.get("trace", book, report=kind, item=item, column=column, state_digest=digest)
            self.assertEqual(trace.status_code, 200)
            data = trace.json()
            self.assertEqual(data["amount"], "2000.00")
            self.assertTrue(data["truncated"])
            self.assertEqual(data["total_vouchers"], 2000)
            self.assertEqual(len({row["id"] for rule in data["rules"] for row in rule["vouchers"]}), 200)
        create_voucher(self.owner, book.pk, uuid4(),
                       {"number": "CAP-EXTRA", "date": "2026-01-10", "memo": "超过上限", "business_id": business_id,
                        "lines": [{"account": "1002", "debit": "1.00"}, {"account": "6001", "credit": "1.00"}]},
                       ready=True)
        for action in ("state", "balance-sheet", "income-statement"):
            failure = self.get(action, book)
            self.assertEqual(failure.status_code, 422)
            self.assertEqual(failure.json()["error"]["code"], "report_capacity_exceeded")
            params = failure.json()["error"]["params"]
            self.assertEqual((params["scope"], params["limit"], params["actual"]), ("vouchers", 2000, 2001))

    def test_safe_source_errors_and_response_ceiling(self):
        book, _ = self.import_book("G01", native_writer=True)
        with patch("teaching.report_views.MAX_GL_RESPONSE_BYTES", 64):
            limited = self.get("balance-sheet", book)
        self.assertEqual(limited.status_code, 422)
        self.assertEqual(limited.json()["error"]["params"]["scope"], "response")

        first = book.vouchers.order_by("number").first()
        first.lines.filter(position=1).update(debit="0.01")
        broken = self.get("income-statement", book)
        self.assertEqual(broken.status_code, 422)
        self.assertEqual(broken.json()["error"]["code"], "report_source_invalid")
        self.assertNotIn("0.01", broken.content.decode())
        CaseContent.objects.filter(book=book).delete()
        missing = self.get("state", book)
        self.assertEqual(missing.status_code, 500)
        self.assertEqual(set(missing.json()["error"]), {"code", "message", "field"})
