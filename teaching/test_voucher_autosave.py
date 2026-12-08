"""3B-1C 自动保存与数据保护专项测试。

覆盖草稿保存与恢复、不完整与空草稿、陈旧修订号、保存重放、多会话归属、
同修订号并发、写入回滚、正式凭证校验、跨用户跨账套访问、草稿生命周期、
容量限制以及保存期间的读取一致性。
"""

import json
import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch
from uuid import UUID, uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import close_old_connections, connection, connections
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext

from .dynamic_vouchers import (
    VoucherConflict, VoucherLocked, create_voucher, discard_draft, read_voucher, reopen_voucher,
    save_draft, update_voucher,
)
from .models import DynamicVoucher, DynamicVoucherLine
from .test_accounting_books import source_case, teacher
from .test_dynamic_vouchers import new_book, payload_for
from .test_voucher_snapshot_reads import is_line_select


def blank_draft(**changes):
    """一份典型的未完成草稿：无表头、缺行、暂时不平衡。"""
    return {
        "number": "", "date": "", "business_id": None, "memo": "", "document_ids": [],
        "lines": [{"account": "1002", "debit": "12.5"}, {}, {"account": "", "credit": ""}],
        **changes,
    }


class VoucherAutosaveTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher = teacher("autosave_teacher")
        cls.other = teacher("autosave_other_teacher")
        cls.student = get_user_model().objects.create_user("autosave_student", is_staff=True)
        cls.resource, cls.source = source_case(cls.teacher, "AS-01")
        cls.book = new_book(cls.teacher, cls.resource)
        cls.other_resource, cls.other_source = source_case(cls.teacher, "AS-02")
        cls.second_book = new_book(cls.teacher, cls.other_resource)
        cls.session_a = uuid4()
        cls.session_b = uuid4()

    def save(self, payload=None, **options):
        if options.get("voucher_id") is None:
            options.setdefault("request_key", uuid4())
        return save_draft(self.teacher, self.book.pk,
                          blank_draft() if payload is None else payload, **options)

    def test_incomplete_draft_is_stored_and_restored_exactly(self):
        result = self.save(session_id=self.session_a)
        self.assertEqual(result["status"], DynamicVoucher.Status.DRAFT)
        self.assertEqual(result["revision"], 0)
        self.assertEqual(result["session_id"], self.session_a)
        self.assertEqual(result["lines"], [
            {"account": "1002", "debit": "12.50", "credit": None},
            {"account": "", "debit": None, "credit": None},
            {"account": "", "debit": None, "credit": None},
        ])
        self.assertEqual((result["number"], result["date"], result["business_id"], result["memo"]),
                         ("", None, None, ""))
        self.assertEqual(result["document_ids"], [])
        self.assertEqual(read_voucher(self.teacher, self.book.pk, result["id"]), result)
        stored = DynamicVoucher.objects.get(pk=result["id"])
        self.assertEqual(stored.status, "draft")
        self.assertEqual(stored.lines.count(), 3)

    def test_empty_draft_round_trips_without_phantom_lines(self):
        result = self.save({})
        self.assertEqual((result["status"], result["revision"], result["lines"]), ("draft", 0, []))
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(read_voucher(self.teacher, self.book.pk, result["id"]), result)
        statements = [item["sql"] for item in queries if is_line_select(item["sql"])]
        self.assertEqual(len(statements), 1)
        self.assertIn("LEFT OUTER JOIN", statements[0])
        self.assertEqual(DynamicVoucherLine.objects.count(), 0)

    def test_stale_revision_conflicts_and_returns_the_server_version(self):
        draft = self.save(session_id=self.session_a)
        current = self.save(blank_draft(memo="会话甲的新版本"), voucher_id=draft["id"],
                            expected_revision=0, session_id=self.session_a)
        self.assertEqual((current["revision"], current["memo"]), (1, "会话甲的新版本"))
        with self.assertRaises(VoucherConflict) as error:
            self.save(blank_draft(memo="过期内容"), voucher_id=draft["id"],
                      expected_revision=0, session_id=self.session_b)
        self.assertEqual(error.exception.error_dict["revision"][0].code, "voucher_conflict")
        self.assertEqual(error.exception.current, current)
        self.assertEqual(read_voucher(self.teacher, self.book.pk, draft["id"]), current)

    def test_replayed_save_confirms_the_accepted_revision_only(self):
        payload = blank_draft(memo="防抖重复提交")
        created = self.save(payload, session_id=self.session_a)
        accepted = self.save(payload, voucher_id=created["id"], expected_revision=0,
                             session_id=self.session_a)
        self.assertEqual(accepted["revision"], 1)
        replayed = self.save(payload, voucher_id=created["id"], expected_revision=0,
                             session_id=self.session_a, replay=True)
        self.assertEqual(replayed, accepted)
        self.assertEqual(DynamicVoucher.objects.get(pk=created["id"]).revision, 1)
        with self.assertRaises(VoucherConflict):
            self.save(blank_draft(memo="内容不同"), voucher_id=created["id"], expected_revision=0,
                      session_id=self.session_a, replay=True)
        later = self.save(blank_draft(memo="后续自动保存"), voucher_id=created["id"],
                          expected_revision=1, session_id=self.session_a)
        self.assertEqual(later["revision"], 2)
        with self.assertRaises(VoucherConflict) as error:
            self.save(payload, voucher_id=created["id"], expected_revision=0,
                      session_id=self.session_a, replay=True)
        self.assertEqual(error.exception.current, later)

    def test_consecutive_autosaves_advance_one_revision_each(self):
        draft = self.save(session_id=self.session_a)
        revisions = []
        for index, memo in enumerate(("第一次", "第二次", "第三次"), start=1):
            draft = self.save(blank_draft(memo=memo), voucher_id=draft["id"],
                              expected_revision=index - 1, session_id=self.session_a)
            revisions.append((draft["revision"], draft["memo"]))
        self.assertEqual(revisions, [(1, "第一次"), (2, "第二次"), (3, "第三次")])
        self.assertEqual(read_voucher(self.teacher, self.book.pk, draft["id"]), draft)

    def test_autosave_never_downgrades_a_validated_voucher(self):
        voucher = create_voucher(self.teacher, self.book.pk, uuid4(), payload_for(self.source),
                                 ready=True, session_id=self.session_a)
        with self.assertRaises(VoucherLocked) as error:
            self.save(blank_draft(), voucher_id=voucher["id"], expected_revision=0,
                      session_id=self.session_b)
        self.assertEqual(error.exception.error_dict["status"][0].code, "voucher_locked")
        self.assertEqual(error.exception.current, voucher)
        self.assertEqual(read_voucher(self.teacher, self.book.pk, voucher["id"]), voucher)
        reopened = reopen_voucher(self.teacher, self.book.pk, voucher["id"], 0, session_id=self.session_b)
        self.assertEqual((reopened["status"], reopened["revision"], reopened["session_id"]),
                         ("draft", 1, self.session_b))
        self.assertEqual(reopened["lines"], voucher["lines"])
        self.assertEqual(reopen_voucher(self.teacher, self.book.pk, voucher["id"], 1), reopened)
        saved = self.save(blank_draft(memo="退回后继续编辑"), voucher_id=voucher["id"],
                          expected_revision=1, session_id=self.session_b)
        self.assertEqual((saved["status"], saved["revision"]), ("draft", 2))

    def test_autosave_cannot_produce_a_validated_voucher_or_skip_balance_checks(self):
        draft = self.save(payload_for(self.source), session_id=self.session_a)
        self.assertEqual(draft["status"], DynamicVoucher.Status.DRAFT)
        unbalanced = payload_for(self.source, lines=[
            {"account": "1002", "debit": "1.00"}, {"account": "4001", "credit": "0.99"},
        ])
        with self.assertRaises(ValidationError) as error:
            update_voucher(self.teacher, self.book.pk, draft["id"], 0, unbalanced, ready=True)
        self.assertIn("借贷不平衡", error.exception.message_dict["lines"][0])
        self.assertEqual(read_voucher(self.teacher, self.book.pk, draft["id"]), draft)
        promoted = update_voucher(self.teacher, self.book.pk, draft["id"], 0,
                                  payload_for(self.source), ready=True, session_id=self.session_a)
        self.assertEqual((promoted["status"], promoted["revision"]), ("ready", 1))

    def test_discard_only_removes_drafts_at_the_expected_revision(self):
        draft = self.save(session_id=self.session_a)
        with self.assertRaises(VoucherConflict):
            discard_draft(self.teacher, self.book.pk, draft["id"], 5, session_id=self.session_a)
        self.assertTrue(DynamicVoucher.objects.filter(pk=draft["id"]).exists())
        self.assertEqual(discard_draft(self.teacher, self.book.pk, draft["id"], 0,
                                       session_id=self.session_a), {"id": draft["id"], "deleted": True})
        self.assertFalse(DynamicVoucher.objects.filter(pk=draft["id"]).exists())
        self.assertEqual(DynamicVoucherLine.objects.count(), 0)
        self.assertEqual(discard_draft(self.teacher, self.book.pk, draft["id"], 0),
                         {"id": draft["id"], "deleted": False})
        voucher = create_voucher(self.teacher, self.book.pk, uuid4(), payload_for(self.source), ready=True)
        with self.assertRaises(VoucherLocked):
            discard_draft(self.teacher, self.book.pk, voucher["id"], 0)
        self.assertTrue(DynamicVoucher.objects.filter(pk=voucher["id"]).exists())

    def test_editing_sessions_keep_their_own_content_and_conflicts_are_attributed(self):
        draft = self.save(blank_draft(memo="会话甲的初稿"), session_id=self.session_a)
        self.assertEqual(draft["session_id"], self.session_a)
        from_b = self.save(blank_draft(memo="会话乙的初稿"), voucher_id=draft["id"],
                           expected_revision=0, session_id=self.session_b)
        self.assertEqual((from_b["revision"], from_b["session_id"], from_b["memo"]),
                         (1, self.session_b, "会话乙的初稿"))
        with self.assertRaises(VoucherConflict) as error:
            self.save(blank_draft(memo="会话甲的旧版本"), voucher_id=draft["id"],
                      expected_revision=0, session_id=self.session_a)
        self.assertEqual(error.exception.current["session_id"], self.session_b)
        self.assertEqual(error.exception.current["memo"], "会话乙的初稿")
        recovered = self.save(blank_draft(memo="会话甲恢复后的内容"), voucher_id=draft["id"],
                              expected_revision=1, session_id=self.session_a)
        self.assertEqual((recovered["revision"], recovered["session_id"], recovered["memo"]),
                         (2, self.session_a, "会话甲恢复后的内容"))
        for invalid in ("not-a-uuid", 12, []):
            with self.subTest(session=invalid), self.assertRaises(ValidationError) as error:
                self.save(blank_draft(), session_id=invalid)
            self.assertIn("session_id", error.exception.message_dict)

    def test_failed_line_write_rolls_back_header_revision_and_session(self):
        draft = self.save(blank_draft(memo="原始草稿"), session_id=self.session_a)
        with patch.object(DynamicVoucherLine.objects, "bulk_create",
                          side_effect=RuntimeError("line write failed")):
            with self.assertRaisesMessage(RuntimeError, "line write failed"):
                self.save(blank_draft(memo="不应落库"), voucher_id=draft["id"],
                          expected_revision=0, session_id=self.session_b)
        stored = read_voucher(self.teacher, self.book.pk, draft["id"])
        self.assertEqual(stored, draft)
        self.assertEqual((stored["revision"], stored["memo"], stored["session_id"]),
                         (0, "原始草稿", self.session_a))
        self.assertEqual(DynamicVoucherLine.objects.filter(voucher_id=draft["id"]).count(), 3)

    def test_cross_user_cross_book_and_foreign_voucher_are_denied(self):
        draft = self.save(session_id=self.session_a)
        payload = blank_draft()
        for actor in (self.other, self.student, AnonymousUser()):
            operations = (
                lambda: save_draft(actor, self.book.pk, payload, request_key=uuid4()),
                lambda: save_draft(actor, self.book.pk, payload, voucher_id=draft["id"],
                                   expected_revision=0),
                lambda: reopen_voucher(actor, self.book.pk, draft["id"], 0),
                lambda: discard_draft(actor, self.book.pk, draft["id"], 0),
            )
            for operation in operations:
                with self.subTest(actor=actor), self.assertRaises(PermissionDenied):
                    operation()
        for operation in (
            lambda: save_draft(self.teacher, self.second_book.pk, payload, voucher_id=draft["id"],
                               expected_revision=0, session_id=self.session_a),
            lambda: reopen_voucher(self.teacher, self.second_book.pk, draft["id"], 0),
        ):
            with self.assertRaises(PermissionDenied):
                operation()
        # 放弃操作按“没有删除任何内容”处理，跨账套时不得真的删除其他账套的草稿。
        self.assertEqual(discard_draft(self.teacher, self.second_book.pk, draft["id"], 0),
                         {"id": draft["id"], "deleted": False})
        self.assertTrue(DynamicVoucher.objects.filter(pk=draft["id"]).exists())

    def test_payload_limits_reject_oversized_and_oversized_line_content(self):
        with self.assertRaises(ValidationError) as error:
            self.save({"lines": [{"account": "1002"}] * 31})
        self.assertIn("lines", error.exception.message_dict)
        documents = [str(uuid4()) for _ in range(20000)]
        with self.assertRaises(ValidationError) as error:
            self.save({"document_ids": documents})
        self.assertIn("payload", error.exception.message_dict)
        self.assertEqual(DynamicVoucher.objects.count(), 0)

    def test_save_and_read_keep_one_statement_consistency(self):
        draft = self.save(session_id=self.session_a)
        with CaptureQueriesContext(connection) as queries:
            saved = self.save(blank_draft(memo="一致性检查"), voucher_id=draft["id"],
                              expected_revision=0, session_id=self.session_a)
        statements = [item["sql"] for item in queries if is_line_select(item["sql"])]
        self.assertTrue(statements)
        self.assertTrue(all("LEFT OUTER JOIN" in sql for sql in statements))
        self.assertEqual(read_voucher(self.teacher, self.book.pk, draft["id"]), saved)


class VoucherAutosaveConcurrencyTests(TransactionTestCase):
    def test_same_revision_race_has_exactly_one_winner(self):
        owner = teacher("autosave_race")
        resource, _source = source_case(owner, "RACE-01")
        book = new_book(owner, resource)
        draft = save_draft(owner, book.pk, blank_draft(), request_key=uuid4(), session_id=uuid4())
        barrier = Barrier(2)

        def submit(memo, session):
            close_old_connections()
            try:
                actor = get_user_model().objects.get(pk=owner.pk)
                barrier.wait(timeout=10)
                return ("saved", save_draft(actor, book.pk, blank_draft(memo=memo),
                                            voucher_id=draft["id"], expected_revision=0,
                                            session_id=session))
            except VoucherConflict as error:
                return ("conflict", error.current)
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = [future.result(timeout=30) for future in (
                pool.submit(submit, "并发甲", uuid4()), pool.submit(submit, "并发乙", uuid4()),
            )]
        self.assertEqual(sorted(kind for kind, _ in outcomes), ["conflict", "saved"])
        winner = next(value for kind, value in outcomes if kind == "saved")
        loser = next(value for kind, value in outcomes if kind == "conflict")
        self.assertEqual(winner["revision"], 1)
        self.assertEqual(loser["revision"], 1)
        self.assertEqual(loser["memo"], winner["memo"])
        stored = DynamicVoucher.objects.get(pk=draft["id"])
        self.assertEqual(stored.revision, 1)
        self.assertEqual(stored.memo, winner["memo"])
        self.assertEqual(DynamicVoucherLine.objects.filter(voucher_id=draft["id"]).count(), 3)


BOOTSTRAP = """
import django
import json
import sys
from django.conf import settings
settings.DATABASES["default"]["NAME"] = sys.argv[1]
django.setup()
from django.contrib.auth import get_user_model
from teaching.dynamic_vouchers import VoucherConflict, save_draft

task = json.loads(sys.argv[2])
actor = get_user_model().objects.get(pk=task["owner"])
try:
    result = save_draft(actor, task["book"], task["payload"], voucher_id=task["voucher"],
                        expected_revision=task["revision"], session_id=task["session"])
except VoucherConflict as error:
    print(json.dumps({"conflict": True, "current": error.current}, default=str), flush=True)
else:
    print(json.dumps({"conflict": False, "result": result}, default=str), flush=True)
"""


class VoucherAutosaveProcessTests(TransactionTestCase):
    def test_stale_draft_in_another_process_cannot_overwrite_the_newer_version(self):
        if connection.vendor != "sqlite":
            self.skipTest("This two-process proof uses SQLite WAL")
        owner = teacher("autosave_process")
        resource, source = source_case(owner, "PROC-01")
        book = new_book(owner, resource)
        draft = save_draft(owner, book.pk, blank_draft(), request_key=uuid4(), session_id=uuid4())
        latest = save_draft(owner, book.pk, blank_draft(memo="进程内新版本"), voucher_id=draft["id"],
                            expected_revision=0, session_id=uuid4())
        self.assertEqual((latest["revision"], latest["memo"]), (1, "进程内新版本"))

        temporary = TemporaryDirectory(prefix="autosave-wal-")
        self.addCleanup(temporary.cleanup)
        database = Path(temporary.name) / "db.sqlite3"
        connection.ensure_connection()
        with closing(sqlite3.connect(database)) as cloned:
            connection.connection.backup(cloned)
            self.assertEqual(cloned.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))

        task = {"owner": owner.pk, "book": str(book.pk), "voucher": draft["id"],
                "revision": 0, "session": str(uuid4()), "payload": blank_draft(memo="过期进程内容")}
        env = {**os.environ, "DJANGO_SETTINGS_MODULE": "platform_config.settings",
               "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        child = subprocess.Popen(
            [sys.executable, "-c", BOOTSTRAP, str(database), json.dumps(task, default=str)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", env=env,
        )
        out, err = child.communicate(timeout=60)
        self.assertEqual(child.returncode, 0, err + out)
        reported = json.loads(out.strip().splitlines()[-1])
        self.assertTrue(reported["conflict"], out)
        self.assertEqual((reported["current"]["revision"], reported["current"]["memo"]),
                         (1, "进程内新版本"))
        self.assertEqual(reported["current"]["id"], str(draft["id"]))
        self.assertEqual(read_voucher(owner, book.pk, draft["id"]), latest)
        self.assertEqual(DynamicVoucher.objects.get(pk=draft["id"]).revision, 1)
        self.assertNotEqual(UUID(task["session"]), latest["session_id"])
