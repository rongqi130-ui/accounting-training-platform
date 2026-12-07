from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Event
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.db import connection, connections
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext

from .dynamic_vouchers import create_voucher, read_voucher, read_voucher_context, update_voucher
from .models import DynamicVoucher
from .test_accounting_books import source_case, teacher
from .test_dynamic_vouchers import new_book, payload_for


def is_line_select(sql):
    return sql.lstrip().upper().startswith("SELECT") and "teaching_dynamicvoucherline" in sql.lower()


class VoucherSnapshotReadTests(TransactionTestCase):
    def setUp(self):
        self.owner = teacher("snapshot_owner")
        resource, self.source = source_case(self.owner)
        self.book = new_book(self.owner, resource)

    def create(self, *, ready=True, key=None, **changes):
        payload = payload_for(self.source, **changes)
        return create_voucher(self.owner, self.book.pk, key or uuid4(), payload, ready=ready)

    def interleave_read(self, initial, revisions):
        reached, resume = Event(), Event()
        queries = []

        def reader():
            def gate(execute, sql, params, many, context):
                if is_line_select(sql):
                    queries.append(sql)
                    if len(queries) == 1:
                        reached.set()
                        if not resume.wait(15):
                            raise TimeoutError("Writer did not complete")
                return execute(sql, params, many, context)

            try:
                actor = get_user_model().objects.get(pk=self.owner.pk)
                with connection.execute_wrapper(gate):
                    result = read_voucher(actor, self.book.pk, initial["id"])
                return result, id(connection.connection)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(reader)
            latest = initial
            try:
                self.assertTrue(reached.wait(15), "No complete-voucher read reached the rendezvous")
                for ready, changes in revisions:
                    latest = update_voucher(
                        self.owner, self.book.pk, initial["id"], latest["revision"],
                        payload_for(self.source, **changes), ready=ready,
                    )
            finally:
                resume.set()
            observed, reader_connection = pending.result(timeout=15)
        self.assertNotEqual(reader_connection, id(connection.connection))
        self.assertEqual(len(queries), 1)
        self.assertIn("LEFT OUTER JOIN", queries[0])
        self.assertEqual(observed, latest)
        self.assertEqual(read_voucher(self.owner, self.book.pk, initial["id"]), latest)
        return observed

    def test_ready_to_unbalanced_draft_does_not_return_old_ready_header(self):
        original = self.create()
        observed = self.interleave_read(original, [(False, {
            "memo": "已退回草稿", "lines": [{"account": "1002", "debit": "9.01"}],
        })])
        self.assertEqual((observed["status"], observed["revision"], observed["memo"]), ("draft", 1, "已退回草稿"))
        self.assertEqual(observed["lines"], [{"account": "1002", "debit": "9.01", "credit": None}])

    def test_draft_to_ready_reports_balanced_lines_and_new_revision(self):
        original = self.create(ready=False, lines=[{"account": "1002", "debit": "9.01"}])
        observed = self.interleave_read(original, [(True, {"memo": "已校验通过"})])
        self.assertEqual((observed["status"], observed["revision"], observed["memo"]), ("ready", 1, "已校验通过"))
        debit, credit = (sum(Decimal(row[side] or "0") for row in observed["lines"]) for side in ("debit", "credit"))
        self.assertEqual((debit, credit), (Decimal("0.30"), Decimal("0.30")))

    def test_ready_to_ready_changes_header_amounts_and_order_as_one_revision(self):
        original = self.create()
        observed = self.interleave_read(original, [(True, {
            "number": "DZ-R1", "date": "2026-12-31", "memo": "年末调整", "document_ids": [],
            "lines": [{"account": "4001", "credit": "12.34"}, {"account": "1002", "debit": "12.34"}],
        })])
        self.assertEqual((observed["number"], observed["date"].isoformat(), observed["memo"]),
                         ("DZ-R1", "2026-12-31", "年末调整"))
        self.assertEqual((observed["status"], observed["revision"], observed["document_ids"]), ("ready", 1, []))
        self.assertEqual([line["credit"] or line["debit"] for line in observed["lines"]], ["12.34", "12.34"])

    def test_repeated_writes_reorder_add_and_remove_lines_before_read(self):
        original = self.create()
        observed = self.interleave_read(original, [
            (False, {"lines": []}),
            (True, {"memo": "再次校验"}),
            (True, {"memo": "最终版本", "lines": [
                {"account": "4001", "credit": "0.55"}, {"account": "1002", "debit": "0.13"},
                {"account": "1002", "debit": "0.42"},
            ]}),
        ])
        self.assertEqual((observed["status"], observed["revision"], observed["memo"]), ("ready", 3, "最终版本"))
        self.assertEqual([line["credit"] or line["debit"] for line in observed["lines"]], ["0.55", "0.13", "0.42"])
        self.assertEqual(self.book.vouchers.get().lines.count(), 3)

    def test_detail_uses_one_join_and_an_empty_draft_has_no_phantom_line(self):
        draft = self.create(ready=False, lines=[])
        with CaptureQueriesContext(connection) as queries:
            actual = read_voucher(self.owner, self.book.pk, draft["id"])
        voucher_reads = [item["sql"] for item in queries if "teaching_dynamicvoucher" in item["sql"]]
        self.assertEqual(len(voucher_reads), 1)
        self.assertIn("LEFT OUTER JOIN", voucher_reads[0])
        self.assertEqual(actual, draft)
        self.assertEqual(actual["lines"], [])

    def test_create_update_and_replay_use_the_same_snapshot_assembler(self):
        key = uuid4()
        payload = payload_for(self.source)
        with CaptureQueriesContext(connection) as queries:
            first = create_voucher(self.owner, self.book.pk, key, payload, ready=True)
            updated = update_voucher(self.owner, self.book.pk, first["id"], 0,
                                     payload_for(self.source, lines=[]), ready=False)
            replayed = create_voucher(self.owner, self.book.pk, key, payload, ready=True)
        snapshots = [item["sql"] for item in queries if is_line_select(item["sql"])]
        self.assertEqual(len(snapshots), 3)
        self.assertTrue(all("LEFT OUTER JOIN" in sql for sql in snapshots))
        self.assertEqual(replayed, updated)
        self.assertEqual(updated, read_voucher(self.owner, self.book.pk, first["id"]))
        self.assertEqual((updated["revision"], updated["status"], updated["lines"]), (1, "draft", []))

    def test_join_remains_book_scoped_and_excludes_private_assessment(self):
        result = self.create()
        another = self.book.resource
        other_book = new_book(self.owner, another)
        for actor, book_id, message in (
            (teacher("unrelated_snapshot_teacher"), self.book.pk, "无法访问该动态账套。"),
            (get_user_model().objects.create_user("snapshot_student"), self.book.pk,
             "仅教师可以初始化及访问自有案例账套。"),
            (AnonymousUser(), self.book.pk, "仅教师可以初始化及访问自有案例账套。"),
            (self.owner, other_book.pk, "无法访问该账套凭证。"),
        ):
            with self.subTest(actor=actor), self.assertRaisesMessage(PermissionDenied, message):
                read_voucher(actor, book_id, result["id"])
        with self.assertRaisesMessage(PermissionDenied, "无法访问该账套凭证。"):
            read_voucher(self.owner, self.book.pk, "not-a-uuid")
        self.source.transactions[0]["description"] = "后来编辑的来源"
        self.source.save(update_fields=["transactions"])
        context = read_voucher_context(self.owner, self.book.pk)
        self.assertNotEqual(context["businesses"][0]["description"], "后来编辑的来源")
        self.assertNotIn("reference_answers", context)
        self.assertNotIn("scoring_rules", context)
        self.assertEqual(read_voucher(self.owner, self.book.pk, result["id"]), result)
        self.assertEqual(DynamicVoucher.objects.get(pk=result["id"]).revision, 0)
