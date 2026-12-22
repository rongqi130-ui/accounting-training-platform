import json
import sqlite3
from datetime import date
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.http import Http404
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext

from . import dynamic_ledgers as ledgers
from .dynamic_vouchers import create_voucher
from .models import DynamicVoucher, DynamicVoucherLine
from .reports import state as report_state
from .test_accounting_books import source_case, teacher
from .test_dynamic_ledgers import code_of
from .test_dynamic_vouchers import new_book, payload_for


def january_book(owner):
    resource, source = source_case(owner, "REPORT-JAN")
    source.company.update(period_start="2026-01-01", period_end="2026-01-31")
    source.transactions[0]["date"] = "2026-01-05"
    source.source_documents[0]["fields"]["date"] = "2026-01-05"
    source.save(update_fields=["company", "transactions", "source_documents"])
    return new_book(owner, resource), source


def ready_voucher(owner, book, source, **changes):
    values = {"date": "2026-01-10", **changes}
    return create_voucher(owner, book.pk, uuid4(), payload_for(source, **values), ready=True)


class ReportStateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("report_owner")
        cls.other = teacher("report_other")
        cls.book, cls.source = january_book(cls.owner)

    def read(self):
        return ledgers.load_report_state(self.owner, self.book.pk)

    def test_reads_snapshot_and_voucher_join_once_without_loading_assessment(self):
        ready_voucher(self.owner, self.book, self.source)
        with CaptureQueriesContext(connection) as capture:
            state = self.read()
        selects = [query["sql"].lower() for query in capture if query["sql"].lower().startswith("select")]
        snapshot = [sql for sql in selects if "teaching_casecontent" in sql]
        joins = [sql for sql in selects if "teaching_dynamicvoucherline" in sql]
        self.assertEqual(len(snapshot), 2)
        self.assertIn("length", snapshot[0])
        self.assertIn("transactions", snapshot[1])
        self.assertEqual(len(joins), 1)
        self.assertIn("left outer join", joins[0])
        self.assertIn("limit", joins[0])
        self.assertFalse(any("teaching_caseassessment" in sql for sql in selects))
        self.assertEqual(state.counts, {"rows": 4, "vouchers": 1, "lines": 4})
        self.assertEqual(state.direct["1002"]["period_debit"], 30)
        self.assertEqual([line["position"] for line in state.vouchers[0]["lines"]], [1, 2, 3, 4])
        self.assertEqual([line["debit_cents"] for line in state.vouchers[0]["lines"]], [10, 20, 0, 0])

    def test_parent_opening_and_aggregate_match_public_general_ledger(self):
        snapshot = self.book.content_snapshot
        snapshot.accounts[0]["parent_code"] = "1001"
        snapshot.accounts.append({"code": "1001", "name": "现金", "kind": "asset", "normal_side": "debit"})
        snapshot.opening_balances += [{"account": "1001", "debit": "25.00"}]
        snapshot.opening_balances[1]["credit"] = "5025.00"
        snapshot.save(update_fields=["accounts", "opening_balances"])
        ready_voucher(self.owner, self.book, self.source)
        state = self.read()
        general = ledgers.read_general_ledger(self.owner, self.book.pk)
        self.assertEqual(state.direct["1001"]["opening_net"], 2500)
        self.assertEqual(state.aggregate["1001"]["opening_net"], 502500)
        for row in general["accounts"]:
            code = row["code"]
            self.assertEqual(state.accounts[code]["postable"], row["postable"])
            self.assertEqual(ledgers._direct_block(state.direct[code]), row["direct"])
            self.assertEqual(ledgers._aggregate_block(state.aggregate[code]), row["aggregate"])

    def test_all_authorization_failures_are_the_same_not_found(self):
        for actor, book_id in ((self.other, self.book.pk), (AnonymousUser(), self.book.pk),
                               (self.owner, uuid4()), (self.owner, "invalid")):
            with self.subTest(actor=actor, book=book_id):
                with self.assertRaisesMessage(Http404, "无法访问该动态账套。"):
                    ledgers.load_report_state(actor, book_id)

    def test_capacity_errors_use_existing_voucher_account_and_join_semantics(self):
        ready_voucher(self.owner, self.book, self.source)
        for constant, cap, scope in (("MAX_LEDGER_VOUCHERS", 0, "vouchers"),
                                     ("MAX_GL_ACCOUNTS", 1, "accounts"),
                                     ("MAX_JOIN_ROWS", 1, "vouchers")):
            with self.subTest(scope=scope), patch.object(ledgers, constant, cap):
                with self.assertRaises(ValidationError) as caught:
                    self.read()
                self.assertEqual(code_of(caught.exception), "ledger_capacity_exceeded")
                self.assertEqual(caught.exception.error_dict["book"][0].params["scope"], scope)

    def test_real_voucher_limit_refuses_2001_ready_vouchers(self):
        business = self.source.transactions[0]["id"]
        vouchers = [DynamicVoucher(
            book=self.book, number=f"CAP-{index:04}", date=date(2026, 1, 10),
            business_id=business, memo="容量测试", status=DynamicVoucher.Status.READY,
            request_key=uuid4(), creation_fingerprint="0" * 64,
        ) for index in range(ledgers.MAX_LEDGER_VOUCHERS + 1)]
        DynamicVoucher.objects.bulk_create(vouchers)
        DynamicVoucherLine.objects.bulk_create([
            line for voucher in vouchers for line in (
                DynamicVoucherLine(voucher=voucher, position=1, account_code="1002", debit="0.01"),
                DynamicVoucherLine(voucher=voucher, position=2, account_code="4001", credit="0.01"),
            )
        ])
        with self.assertRaises(ValidationError) as caught:
            self.read()
        failure = caught.exception.error_dict["book"][0]
        self.assertEqual(failure.code, "ledger_capacity_exceeded")
        self.assertEqual((failure.params["scope"], failure.params["limit"], failure.params["actual"]),
                         ("vouchers", 2000, 2001))

    def test_unbalanced_voucher_and_failed_closure_abort_without_state(self):
        saved = ready_voucher(self.owner, self.book, self.source)
        DynamicVoucherLine.objects.filter(voucher_id=saved["id"], position=1).update(debit="0.11")
        with self.assertRaises(ValidationError) as caught:
            self.read()
        self.assertEqual(code_of(caught.exception), "ledger_unbalanced_voucher")
        DynamicVoucherLine.objects.filter(voucher_id=saved["id"], position=1).update(debit="0.10")

        for name in ("_verify_direct_closure", "_verify_aggregate_closure"):
            failure = ValidationError("closure failure")
            with self.subTest(check=name), patch.object(ledgers, name, side_effect=failure):
                with self.assertRaises(ValidationError) as caught:
                    self.read()
                self.assertIs(caught.exception, failure)

    def test_full_january_and_incomplete_business_are_distinct(self):
        before = self.read()
        self.assertTrue(before.flags["year_opening_available"])
        self.assertFalse(before.flags["cumulative_available"])
        self.assertEqual(before.flags["cumulative_reason"], "annual_activity_incomplete")
        saved = ready_voucher(self.owner, self.book, self.source)
        complete = self.read()
        self.assertTrue(complete.flags["cumulative_available"])
        self.assertEqual(complete.flags["cumulative_source"], "period")
        self.assertEqual(complete.flags["year_opening_source"], "opening")
        snapshot = self.book.content_snapshot
        snapshot.opening_balances = []
        snapshot.save(update_fields=["opening_balances"])
        sparse = self.read()
        self.assertFalse(sparse.flags["year_opening_available"])
        self.assertIsNone(sparse.flags["year_opening_source"])
        self.assertTrue(sparse.flags["cumulative_available"])
        DynamicVoucher.objects.filter(pk=saved["id"]).update(status=DynamicVoucher.Status.DRAFT)
        self.assertFalse(self.read().flags["cumulative_available"])

    def test_balanced_partial_opening_is_not_proof_of_year_opening(self):
        snapshot = self.book.content_snapshot
        snapshot.accounts.append({"code": "1001", "name": "库存现金", "kind": "asset", "normal_side": "debit"})
        snapshot.save(update_fields=["accounts"])
        self.assertFalse(self.read().flags["year_opening_available"])
        snapshot.opening_balances.append({"account": "1001", "debit": "0.00"})
        snapshot.save(update_fields=["opening_balances"])
        self.assertTrue(self.read().flags["year_opening_available"])

    def test_late_voucher_is_excluded_and_warned_early_ready_is_rejected(self):
        saved = ready_voucher(self.owner, self.book, self.source)
        query = DynamicVoucher.objects.filter(pk=saved["id"])
        query.update(date=date(2026, 2, 1))
        late = self.read()
        self.assertEqual(late.vouchers, ())
        self.assertEqual(late.diagnostics[0]["code"], "C18")
        self.assertEqual(late.direct["1002"]["period_debit"], 0)
        self.assertFalse(late.flags["cumulative_available"])
        query.update(date=date(2025, 12, 31))
        with self.assertRaises(ValidationError) as caught:
            self.read()
        self.assertEqual(code_of(caught.exception), "ledger_damaged_voucher")

    def test_digest_covers_inputs_and_ignores_unordered_snapshot_json_order(self):
        saved = ready_voucher(self.owner, self.book, self.source)
        state = self.read()
        self.assertRegex(state.state_digest, r"^sha256:[0-9a-f]{64}$")
        self.assertEqual(self.read().state_digest, state.state_digest)
        snapshot = self.book.content_snapshot
        snapshot.accounts.reverse()
        snapshot.opening_balances.reverse()
        snapshot.company = dict(reversed(list(snapshot.company.items())))
        snapshot.save()
        self.assertEqual(self.read().state_digest, state.state_digest)

        snapshot.accounts[0]["name"] = "更新后的账户"
        snapshot.save(update_fields=["accounts"])
        changed_chart = self.read()
        self.assertNotEqual(changed_chart.state_digest, state.state_digest)
        snapshot.opening_balances[0]["credit"] = "6000.00"
        snapshot.opening_balances[1]["debit"] = "6000.00"
        snapshot.save(update_fields=["opening_balances"])
        changed_opening = self.read()
        self.assertNotEqual(changed_opening.state_digest, changed_chart.state_digest)
        snapshot.company["period_end"] = "2026-02-28"
        snapshot.save(update_fields=["company"])
        changed_period = self.read()
        self.assertNotEqual(changed_period.state_digest, changed_opening.state_digest)
        snapshot.transactions[0]["date"] = "2026-01-06"
        snapshot.save(update_fields=["transactions"])
        changed_business = self.read()
        self.assertNotEqual(changed_business.state_digest, changed_period.state_digest)
        DynamicVoucher.objects.filter(pk=saved["id"]).update(memo="修改摘要", revision=10)
        changed_header = self.read()
        self.assertNotEqual(changed_header.state_digest, changed_business.state_digest)
        DynamicVoucherLine.objects.filter(voucher_id=saved["id"], position=1).update(debit="0.20")
        DynamicVoucherLine.objects.filter(voucher_id=saved["id"], position=2).update(debit="0.10")
        self.assertNotEqual(self.read().state_digest, changed_header.state_digest)

    def test_stable_same_date_creation_order_is_retained(self):
        first = ready_voucher(self.owner, self.book, self.source, number="Z-010")
        second = ready_voucher(self.owner, self.book, self.source, number="A-001")
        self.assertEqual([row["id"] for row in self.read().vouchers], [str(first["id"]), str(second["id"])])


@skipUnless(connection.vendor == "sqlite", "SQLite snapshot proof")
class ReportStateConcurrentReadTests(TransactionTestCase):
    def test_reader_does_not_mix_chart_and_vouchers_across_wal_commit(self):
        name = str(connection.settings_dict["NAME"])
        if name == ":memory:" or "mode=memory" in name:
            self.skipTest("requires isolated file-backed SQLite test database for two connections")
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA journal_mode=WAL")
            self.assertEqual(cursor.fetchone()[0].lower(), "wal")

        owner = teacher("report_wal")
        book, source = january_book(owner)
        saved = ready_voucher(owner, book, source)
        baseline = ledgers.load_report_state(owner, book.pk)
        fetch = ledgers.fetch_validated_vouchers

        def commit_then_read(context, resolved):
            updated_chart = book.content_snapshot.accounts
            updated_chart[0]["name"] = "新科目名称"
            connection_write = sqlite3.connect(name, timeout=2)
            try:
                with connection_write:
                    connection_write.execute("UPDATE teaching_casecontent SET accounts = ? WHERE book_id = ?",
                                             (json.dumps(updated_chart, ensure_ascii=False), book.pk.hex))
                    connection_write.execute(
                        "UPDATE teaching_dynamicvoucherline SET debit = 0.20 WHERE voucher_id = ? AND position = 1",
                        (saved["id"].hex,),
                    )
                    connection_write.execute(
                        "UPDATE teaching_dynamicvoucherline SET credit = 0.11 WHERE voucher_id = ? AND position = 3",
                        (saved["id"].hex,),
                    )
            finally:
                connection_write.close()
            return fetch(context, resolved)

        with patch.object(ledgers, "fetch_validated_vouchers", side_effect=commit_then_read):
            concurrent = report_state.read_report_state(owner, book.pk)
        after = ledgers.load_report_state(owner, book.pk)
        self.assertEqual(concurrent.state_digest, baseline.state_digest)
        self.assertEqual(concurrent.accounts["1002"]["name"], baseline.accounts["1002"]["name"])
        self.assertEqual(concurrent.direct["1002"]["period_debit"], 30)
        self.assertEqual(after.accounts["1002"]["name"], "新科目名称")
        self.assertEqual(after.direct["1002"]["period_debit"], 40)
        self.assertNotEqual(after.state_digest, baseline.state_digest)
        self.assertEqual(connection.transaction_mode, "IMMEDIATE")


# MySQL is the second supported backend. These tests need a real MySQL server
# (they open a second connection to commit concurrently and read MySQL session
# state), so the class only exists when the suite runs on MySQL; the default
# SQLite suite neither skips nor fakes them.
if connection.vendor == "mysql":
    class MySQLReportStateConsistencyTests(TransactionTestCase):
        def _peer(self):
            import pymysql

            settings = connection.settings_dict
            return pymysql.connect(
                host=settings["HOST"] or "127.0.0.1",
                port=int(settings["PORT"] or 3306),
                user=settings["USER"],
                password=settings["PASSWORD"],
                database=settings["NAME"],
                charset="utf8mb4",
                autocommit=True,
            )

        def _session_isolation(self):
            with connection.cursor() as cursor:
                cursor.execute("SELECT @@session.transaction_isolation")
                return cursor.fetchone()[0]

        def test_reader_does_not_mix_chart_and_vouchers_across_commit(self):
            owner = teacher("report_mysql_peer")
            book, source = january_book(owner)
            saved = ready_voucher(owner, book, source)
            baseline = ledgers.load_report_state(owner, book.pk)
            fetch = ledgers.fetch_validated_vouchers

            def commit_then_read(context, resolved):
                updated_chart = book.content_snapshot.accounts
                updated_chart[0]["name"] = "新科目名称"
                peer = self._peer()
                try:
                    with peer.cursor() as cursor:
                        cursor.execute(
                            "UPDATE teaching_casecontent SET accounts = %s WHERE book_id = %s",
                            (json.dumps(updated_chart, ensure_ascii=False), book.pk.hex))
                        cursor.execute(
                            "UPDATE teaching_dynamicvoucherline SET debit = 0.20 "
                            "WHERE voucher_id = %s AND position = 1", (saved["id"].hex,))
                        cursor.execute(
                            "UPDATE teaching_dynamicvoucherline SET credit = 0.11 "
                            "WHERE voucher_id = %s AND position = 3", (saved["id"].hex,))
                finally:
                    peer.close()
                return fetch(context, resolved)

            with patch.object(ledgers, "fetch_validated_vouchers", side_effect=commit_then_read):
                concurrent = report_state.read_report_state(owner, book.pk)
            after = ledgers.load_report_state(owner, book.pk)
            self.assertEqual(concurrent.state_digest, baseline.state_digest)
            self.assertEqual(concurrent.accounts["1002"]["name"], baseline.accounts["1002"]["name"])
            self.assertEqual(concurrent.direct["1002"]["period_debit"], 30)
            self.assertEqual(after.accounts["1002"]["name"], "新科目名称")
            self.assertEqual(after.direct["1002"]["period_debit"], 40)
            self.assertNotEqual(after.state_digest, baseline.state_digest)
            # The snapshot is transaction-scoped: the session keeps its
            # configured READ COMMITTED isolation and autocommit is restored.
            self.assertTrue(connection.get_autocommit())
            self.assertFalse(connection.in_atomic_block)
            self.assertEqual(self._session_isolation(), "READ-COMMITTED")

        def test_exception_inside_consistent_read_restores_connection_state(self):
            owner = teacher("report_mysql_exc")
            book, source = january_book(owner)
            ready_voucher(owner, book, source)
            with self.assertRaises(RuntimeError):
                with report_state._consistent_read():
                    with connection.cursor() as cursor:
                        cursor.execute("SELECT 1")
                    raise RuntimeError("boom")
            self.assertTrue(connection.get_autocommit())
            self.assertFalse(connection.in_atomic_block)
            self.assertEqual(self._session_isolation(), "READ-COMMITTED")
            state = ledgers.load_report_state(owner, book.pk)
            self.assertEqual(state.direct["1002"]["period_debit"], 30)

        def test_nested_consistent_read_keeps_outer_transaction_usable(self):
            owner = teacher("report_mysql_nested")
            book, source = january_book(owner)
            ready_voucher(owner, book, source)
            baseline = ledgers.load_report_state(owner, book.pk)
            with transaction.atomic():
                inner = report_state.read_report_state(owner, book.pk)
                self.assertEqual(inner.state_digest, baseline.state_digest)
                with self.assertRaises(RuntimeError):
                    with report_state._consistent_read():
                        with connection.cursor() as cursor:
                            cursor.execute("SELECT 1")
                        raise RuntimeError("boom")
                self.assertFalse(connection.get_autocommit())
                self.assertEqual(report_state.read_report_state(owner, book.pk).state_digest,
                                 baseline.state_digest)
            self.assertTrue(connection.get_autocommit())
            self.assertEqual(self._session_isolation(), "READ-COMMITTED")
