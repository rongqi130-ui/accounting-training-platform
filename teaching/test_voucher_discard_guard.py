"""3B-1C-R1 草稿生命周期安全专项测试。

针对独立验收报告的两项遗留缺口：

- D1 已放弃的创建请求可以复活：放弃后请求键随凭证消失，旧创建请求再次到达会
  重建一份等价草稿。
- D2 `update_voucher(ready=False)` 默认允许把已校验凭证退回草稿；兼容参数已在
  3B-2A-P0 移除，普通更新始终拒绝降级。

覆盖：同键同内容/不同内容重放、编号复用、重复放弃、墓碑写入失败回滚、放弃与旧
请求并发、多线程与独立进程重放、进程重启后重放、跨账套与跨用户隔离、降级拒绝、
显式退回、陈旧退回、越权退回、退回后编辑与再次提交、单语句读取一致性以及分录完整性。
"""

import json
import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from inspect import signature
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import close_old_connections, connection
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext

from .dynamic_vouchers import (
    VoucherConflict, VoucherDiscarded, VoucherLocked, create_voucher, discard_draft, read_voucher,
    reopen_voucher, save_draft, update_voucher,
)
from .models import DiscardedVoucherRequest, DynamicVoucher, DynamicVoucherLine
from .test_accounting_books import source_case, teacher
from .test_dynamic_vouchers import new_book, payload_for
from .test_voucher_snapshot_reads import is_line_select


def draft_payload(**changes):
    return {
        "number": "", "date": "", "business_id": None, "memo": "", "document_ids": [],
        "lines": [{"account": "1002", "debit": "8.5"}, {}],
        **changes,
    }


class DiscardedRequestGuardTests(TestCase):
    """F01：已放弃的创建请求不得复活。"""

    @classmethod
    def setUpTestData(cls):
        cls.teacher = teacher("r1_guard_teacher")
        cls.other = teacher("r1_guard_other")
        cls.student = get_user_model().objects.create_user("r1_guard_student", is_staff=True)
        cls.resource, cls.source = source_case(cls.teacher, "R1-GUARD")
        cls.book = new_book(cls.teacher, cls.resource)
        cls.second_resource, _ = source_case(cls.teacher, "R1-GUARD-2")
        cls.second_book = new_book(cls.teacher, cls.second_resource)
        cls.other_resource, _ = source_case(cls.other, "R1-GUARD-OTHER")
        cls.other_book = new_book(cls.other, cls.other_resource)

    def discard(self, key, **changes):
        payload = draft_payload(**changes)
        draft = create_voucher(self.teacher, self.book.pk, key, payload)
        discarded = discard_draft(self.teacher, self.book.pk, draft["id"], 0)
        self.assertEqual(discarded, {"id": draft["id"], "deleted": True})
        return draft, payload

    def test_discarded_creation_request_cannot_recreate_the_draft(self):
        key = uuid4()
        draft, payload = self.discard(key, number="R1-KEEP", memo="将被放弃")
        self.assertEqual(DynamicVoucher.objects.filter(book=self.book).count(), 0)
        self.assertEqual(DiscardedVoucherRequest.objects.filter(book=self.book).count(), 1)

        with self.assertRaises(VoucherDiscarded) as error:
            create_voucher(self.teacher, self.book.pk, key, payload)
        detail = error.exception.error_dict["request_key"][0]
        self.assertEqual(detail.code, "voucher_discarded")
        self.assertTrue(error.exception.same_content)
        self.assertIsNotNone(error.exception.discarded_at)
        self.assertIn("不会重新生成凭证", str(detail.message))

        self.assertEqual(DynamicVoucher.objects.filter(book=self.book).count(), 0)
        self.assertEqual(DynamicVoucherLine.objects.filter(voucher__book=self.book).count(), 0)
        # 重放失败不得改动墓碑，也不得释放该键。
        self.assertEqual(DiscardedVoucherRequest.objects.filter(book=self.book).count(), 1)
        self.assertEqual(str(DiscardedVoucherRequest.objects.get(book=self.book).request_key), str(key))
        self.assertNotEqual(str(draft["id"]), "")

    def test_tombstone_holds_no_accounting_data(self):
        key = uuid4()
        self.discard(key, number="R1-PRIVATE", memo="机密摘要内容")
        names = {field.name for field in DiscardedVoucherRequest._meta.get_fields()}
        self.assertEqual(names, {"id", "book", "request_key", "creation_fingerprint", "discarded_at"})
        # Exclude the discarded_at timestamp: its microsecond digits can contain
        # substrings such as "8.5" by chance and are not accounting data.
        row = json.dumps(
            DiscardedVoucherRequest.objects.values(
                "book_id", "request_key", "creation_fingerprint"
            ).get(book=self.book),
            default=str,
        )
        for leaked in ("R1-PRIVATE", "机密摘要内容", "1002", "8.5"):
            self.assertNotIn(leaked, row)

    def test_same_key_with_different_content_is_refused_too(self):
        key = uuid4()
        self.discard(key, number="R1-ORIGINAL")
        with self.assertRaises(VoucherDiscarded) as error:
            create_voucher(self.teacher, self.book.pk, key, draft_payload(number="R1-DIFFERENT"))
        self.assertFalse(error.exception.same_content)
        self.assertEqual(error.exception.error_dict["request_key"][0].code, "voucher_discarded")
        self.assertIn("不同的凭证内容", str(error.exception.error_dict["request_key"][0].message))
        self.assertEqual(DynamicVoucher.objects.filter(book=self.book).count(), 0)

    def test_discarded_number_is_reusable_with_a_new_request_key(self):
        key = uuid4()
        draft, _ = self.discard(key, number="R1-FREE", memo="先占号后放弃")
        fresh = create_voucher(self.teacher, self.book.pk, uuid4(), draft_payload(number="R1-FREE"))
        self.assertEqual((fresh["number"], fresh["revision"], fresh["status"]), ("R1-FREE", 0, "draft"))
        self.assertNotEqual(fresh["id"], draft["id"])
        # 新键不受旧墓碑影响，旧键依旧被拒。
        with self.assertRaises(VoucherDiscarded):
            create_voucher(self.teacher, self.book.pk, key, draft_payload(number="R1-FREE"))

    def test_repeated_discard_is_idempotent_and_keeps_one_tombstone(self):
        key = uuid4()
        draft, _ = self.discard(key, number="R1-TWICE")
        tombstone = DiscardedVoucherRequest.objects.get(book=self.book, request_key=key)
        again = discard_draft(self.teacher, self.book.pk, draft["id"], 0)
        self.assertEqual(again, {"id": draft["id"], "deleted": False})
        self.assertEqual(DiscardedVoucherRequest.objects.filter(book=self.book, request_key=key).count(), 1)
        self.assertEqual(DiscardedVoucherRequest.objects.get(pk=tombstone.pk).discarded_at,
                         tombstone.discarded_at)
        with self.assertRaises(VoucherDiscarded):
            create_voucher(self.teacher, self.book.pk, key, draft_payload(number="R1-TWICE"))

    def test_failed_tombstone_write_rolls_the_delete_back(self):
        key, payload = uuid4(), draft_payload(number="R1-ROLLBACK", memo="不应被删")
        draft = create_voucher(self.teacher, self.book.pk, key, payload)
        with patch.object(DiscardedVoucherRequest.objects, "get_or_create",
                          side_effect=RuntimeError("tombstone write failed")):
            with self.assertRaisesMessage(RuntimeError, "tombstone write failed"):
                discard_draft(self.teacher, self.book.pk, draft["id"], 0)

        # 表头、修订号、会话与两条分录全部回滚到放弃前。
        self.assertEqual(read_voucher(self.teacher, self.book.pk, draft["id"]), draft)
        stored = DynamicVoucher.objects.get(pk=draft["id"])
        self.assertEqual((stored.revision, stored.memo), (0, "不应被删"))
        self.assertEqual([(row.position, row.account_code, str(row.debit))
                          for row in stored.lines.all()], [(1, "1002", "8.50"), (2, "", "None")])
        self.assertFalse(DiscardedVoucherRequest.objects.exists())
        # 该键仍是活跃凭证的键，重放返回同一凭证而不是「已放弃」。
        self.assertEqual(create_voucher(self.teacher, self.book.pk, key, payload)["id"], draft["id"])

    def test_promoted_then_discarded_request_is_also_blocked(self):
        key = uuid4()
        draft = create_voucher(self.teacher, self.book.pk, key, payload_for(self.source))
        ready = update_voucher(self.teacher, self.book.pk, draft["id"], 0, payload_for(self.source), ready=True)
        self.assertEqual(ready["status"], "ready")
        reopened = reopen_voucher(self.teacher, self.book.pk, draft["id"], 1)
        self.assertEqual(reopened["status"], "draft")
        self.assertEqual(discard_draft(self.teacher, self.book.pk, draft["id"], 2)["deleted"], True)
        with self.assertRaises(VoucherDiscarded):
            create_voucher(self.teacher, self.book.pk, key, payload_for(self.source))

    def test_tombstone_is_scoped_to_the_book_and_the_owner(self):
        key = uuid4()
        draft, _ = self.discard(key, number="R1-SCOPE")
        # 同一请求键在另一个账套是全新的：墓碑按账套隔离，与幂等唯一约束一致。
        other = create_voucher(self.teacher, self.second_book.pk, key, draft_payload(number="R1-SCOPE"))
        self.assertEqual(other["status"], "draft")
        self.assertNotEqual(other["id"], draft["id"])
        # 其他教师不能借用该键探测第一个账套的归属。
        with self.assertRaises(PermissionDenied):
            create_voucher(self.other, self.book.pk, key, draft_payload(number="R1-SCOPE"))
        with self.assertRaises(PermissionDenied):
            create_voucher(self.student, self.book.pk, key, draft_payload(number="R1-SCOPE"))
        # 其他教师在自己账套里用同一键创建不受影响。
        foreign = create_voucher(self.other, self.other_book.pk, key, draft_payload(number="R1-SCOPE"))
        self.assertEqual(foreign["status"], "draft")


class VoucherDowngradeGuardTests(TestCase):
    """F02：普通修改不得降级有效凭证，显式退回只走 reopen_voucher。"""

    @classmethod
    def setUpTestData(cls):
        cls.teacher = teacher("r1_downgrade_teacher")
        cls.other = teacher("r1_downgrade_other")
        cls.student = get_user_model().objects.create_user("r1_downgrade_student", is_staff=True)
        cls.resource, cls.source = source_case(cls.teacher, "R1-DOWN")
        cls.book = new_book(cls.teacher, cls.resource)
        cls.session = uuid4()

    def ready_voucher(self):
        return create_voucher(self.teacher, self.book.pk, uuid4(), payload_for(self.source),
                              ready=True, session_id=self.session)

    def test_plain_update_cannot_downgrade_a_validated_voucher(self):
        voucher = self.ready_voucher()
        with self.assertRaises(VoucherLocked) as error:
            update_voucher(self.teacher, self.book.pk, voucher["id"], 0, draft_payload())
        self.assertEqual(error.exception.error_dict["status"][0].code, "voucher_locked")
        self.assertEqual(error.exception.current, voucher)
        self.assertEqual(read_voucher(self.teacher, self.book.pk, voucher["id"]), voucher)
        self.assertEqual(DynamicVoucher.objects.get(pk=voucher["id"]).revision, 0)

    def test_update_voucher_signature_no_longer_accepts_allow_downgrade(self):
        self.assertNotIn("allow_downgrade", signature(update_voucher).parameters)
        voucher = self.ready_voucher()
        with self.assertRaises(TypeError):
            update_voucher(self.teacher, self.book.pk, voucher["id"], 0, draft_payload(),
                           allow_downgrade=True)
        self.assertEqual(read_voucher(self.teacher, self.book.pk, voucher["id"]), voucher)

    def test_draft_promotes_and_rejected_downgrade_preserves_header_revision_and_lines(self):
        draft = save_draft(self.teacher, self.book.pk, payload_for(self.source), request_key=uuid4())
        self.assertEqual((draft["status"], draft["revision"]), ("draft", 0))
        ready = update_voucher(self.teacher, self.book.pk, draft["id"], 0,
                               payload_for(self.source, memo="正式凭证"), ready=True)
        self.assertEqual((ready["status"], ready["revision"]), ("ready", 1))

        before_lines = list(DynamicVoucherLine.objects.filter(voucher_id=draft["id"])
                            .order_by("position").values_list("position", "account_code", "debit", "credit"))
        with self.assertRaises(VoucherLocked):
            update_voucher(self.teacher, self.book.pk, draft["id"], 1, draft_payload(memo="非法降级"))
        self.assertEqual(read_voucher(self.teacher, self.book.pk, draft["id"]), ready)
        stored = DynamicVoucher.objects.get(pk=draft["id"])
        self.assertEqual((stored.status, stored.revision), ("ready", 1))
        after_lines = list(DynamicVoucherLine.objects.filter(voucher_id=draft["id"])
                           .order_by("position").values_list("position", "account_code", "debit", "credit"))
        self.assertEqual(after_lines, before_lines)

    def test_reopen_rejects_other_teachers_and_students(self):
        voucher = self.ready_voucher()
        for actor in (self.other, self.student):
            with self.assertRaises(PermissionDenied):
                reopen_voucher(actor, self.book.pk, voucher["id"], 0)
        self.assertEqual(read_voucher(self.teacher, self.book.pk, voucher["id"]), voucher)

    def test_reopen_then_edit_then_promote_again(self):
        voucher = self.ready_voucher()
        reopened = reopen_voucher(self.teacher, self.book.pk, voucher["id"], 0)
        self.assertEqual((reopened["status"], reopened["revision"]), ("draft", 1))
        saved = save_draft(self.teacher, self.book.pk, draft_payload(memo="退回后编辑"),
                           voucher_id=voucher["id"], expected_revision=1)
        self.assertEqual((saved["status"], saved["revision"], saved["memo"]), ("draft", 2, "退回后编辑"))
        promoted = update_voucher(self.teacher, self.book.pk, voucher["id"], 2,
                                  payload_for(self.source, memo="再次有效"), ready=True)
        self.assertEqual((promoted["status"], promoted["revision"], promoted["memo"]),
                         ("ready", 3, "再次有效"))
        self.assertEqual([(line["account"], line["debit"], line["credit"]) for line in promoted["lines"]],
                         [(self.source.accounts[0]["code"], "0.10", None),
                          (self.source.accounts[0]["code"], "0.20", None),
                          (self.source.accounts[1]["code"], None, "0.01"),
                          (self.source.accounts[1]["code"], None, "0.29")])

    def test_explicit_reopen_keeps_every_field_and_is_idempotent(self):
        voucher = self.ready_voucher()
        reopened = reopen_voucher(self.teacher, self.book.pk, voucher["id"], 0, session_id=uuid4())
        self.assertEqual((reopened["status"], reopened["revision"]), ("draft", 1))
        for field in ("number", "date", "business_id", "memo", "document_ids", "lines"):
            self.assertEqual(reopened[field], voucher[field], field)
        self.assertEqual(reopen_voucher(self.teacher, self.book.pk, voucher["id"], 1), reopened)
        self.assertEqual(DynamicVoucher.objects.get(pk=voucher["id"]).revision, 1)

    def test_stale_reopen_is_refused_and_keeps_the_newer_version(self):
        voucher = self.ready_voucher()
        newer = update_voucher(self.teacher, self.book.pk, voucher["id"], 0,
                               payload_for(self.source, memo="第二次校验"), ready=True)
        self.assertEqual((newer["revision"], newer["memo"]), (1, "第二次校验"))
        with self.assertRaises(VoucherConflict) as error:
            reopen_voucher(self.teacher, self.book.pk, voucher["id"], 0)
        self.assertEqual(error.exception.current, newer)
        self.assertEqual(read_voucher(self.teacher, self.book.pk, voucher["id"]), newer)

    def test_autosave_still_cannot_downgrade_and_reopen_then_save_works(self):
        voucher = self.ready_voucher()
        with self.assertRaises(VoucherLocked):
            save_draft(self.teacher, self.book.pk, draft_payload(), voucher_id=voucher["id"],
                       expected_revision=0, session_id=uuid4())
        reopen_voucher(self.teacher, self.book.pk, voucher["id"], 0)
        saved = save_draft(self.teacher, self.book.pk, draft_payload(memo="退回后编辑"),
                           voucher_id=voucher["id"], expected_revision=1, session_id=uuid4())
        self.assertEqual((saved["status"], saved["revision"], saved["memo"]), ("draft", 2, "退回后编辑"))

    def test_read_and_reopen_still_use_one_join_statement(self):
        draft = save_draft(self.teacher, self.book.pk, draft_payload(), request_key=uuid4())
        with CaptureQueriesContext(connection) as queries:
            read_voucher(self.teacher, self.book.pk, draft["id"])
        reads = [item["sql"] for item in queries if is_line_select(item["sql"])]
        self.assertEqual(len(reads), 1)
        self.assertIn("LEFT OUTER JOIN", reads[0])
        # 墓碑表不进入读取路径。
        self.assertFalse([item["sql"] for item in queries if "discardedvoucherrequest" in item["sql"]])

        update_voucher(self.teacher, self.book.pk, draft["id"], 0, payload_for(self.source), ready=True)
        with CaptureQueriesContext(connection) as queries:
            reopened = reopen_voucher(self.teacher, self.book.pk, draft["id"], 1)
        writes = [item["sql"] for item in queries if is_line_select(item["sql"])]
        self.assertEqual(len(writes), 1)
        self.assertIn("LEFT OUTER JOIN", writes[0])
        self.assertEqual(reopened["status"], "draft")


BOOTSTRAP = """
import django
import json
import sys
from django.conf import settings
settings.DATABASES["default"]["NAME"] = sys.argv[1]
django.setup()
from django.contrib.auth import get_user_model
from teaching.dynamic_vouchers import VoucherDiscarded, create_voucher

task = json.loads(sys.argv[2])
actor = get_user_model().objects.get(pk=task["owner"])
try:
    result = create_voucher(actor, task["book"], task["key"], task["payload"])
except VoucherDiscarded as error:
    print(json.dumps({"ok": False, "type": "VoucherDiscarded",
                      "same_content": error.same_content,
                      "code": error.error_dict["request_key"][0].code}), flush=True)
except Exception as error:
    print(json.dumps({"ok": False, "type": type(error).__name__, "message": str(error)}), flush=True)
else:
    print(json.dumps({"ok": True, "id": str(result["id"])}), flush=True)
"""


class DiscardedRequestProcessTests(TransactionTestCase):
    """服务重启（全新解释器 + 同一数据库）后旧创建请求仍然被拒。"""

    def test_old_creation_request_is_refused_by_a_fresh_process(self):
        if connection.vendor != "sqlite":
            self.skipTest("This cross-process proof uses SQLite WAL")
        owner = teacher("r1_process_owner")
        resource, _source = source_case(owner, "R1-PROC")
        book = new_book(owner, resource)
        key, payload = uuid4(), draft_payload(number="R1-PROC", memo="重启后重放")
        draft = create_voucher(owner, book.pk, key, payload)
        discard_draft(owner, book.pk, draft["id"], 0)

        temporary = TemporaryDirectory(prefix="discard-wal-")
        self.addCleanup(temporary.cleanup)
        database = Path(temporary.name) / "db.sqlite3"
        connection.ensure_connection()
        with closing(sqlite3.connect(database)) as cloned:
            connection.connection.backup(cloned)
            self.assertEqual(cloned.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))

        task = {"owner": owner.pk, "book": str(book.pk), "key": str(key), "payload": payload}
        env = {**os.environ, "DJANGO_SETTINGS_MODULE": "platform_config.settings",
               "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        child = subprocess.Popen(
            [sys.executable, "-c", BOOTSTRAP, str(database), json.dumps(task, default=str)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", env=env,
        )
        out, err = child.communicate(timeout=60)
        self.assertEqual(child.returncode, 0, err + out)
        reported = json.loads(out.strip().splitlines()[-1])
        self.assertFalse(reported["ok"], out)
        self.assertEqual(reported["type"], "VoucherDiscarded")
        self.assertEqual(reported["code"], "voucher_discarded")
        self.assertTrue(reported["same_content"])
        self.assertEqual(DynamicVoucher.objects.filter(book_id=book.pk).count(), 0)
        self.assertEqual(DynamicVoucherLine.objects.filter(voucher__book_id=book.pk).count(), 0)


class DiscardedRequestConcurrencyTests(TransactionTestCase):
    """放弃与旧创建请求、以及多个重放线程之间的竞争。"""

    def setUp(self):
        self.owner = teacher("r1_race_owner")
        resource, _source = source_case(self.owner, "R1-RACE")
        self.book = new_book(self.owner, resource)
        self.key, self.payload = uuid4(), draft_payload(number="R1-RACE", memo="并发")
        self.draft = create_voucher(self.owner, self.book.pk, self.key, self.payload)

    def test_discard_and_the_old_create_request_never_produce_two_vouchers(self):
        barrier = Barrier(2)

        def replay():
            close_old_connections()
            try:
                actor = get_user_model().objects.get(pk=self.owner.pk)
                barrier.wait(timeout=10)
                return "returned", create_voucher(actor, self.book.pk, self.key, self.payload)
            except VoucherDiscarded as error:
                return "refused", error
            finally:
                connection.close()

        def discard():
            close_old_connections()
            try:
                actor = get_user_model().objects.get(pk=self.owner.pk)
                barrier.wait(timeout=10)
                return "discarded", discard_draft(actor, self.book.pk, self.draft["id"], 0)
            except (VoucherConflict, PermissionDenied) as error:  # pragma: no cover - safety net
                return "lost", error
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = [future.result(timeout=30)
                        for future in (pool.submit(replay), pool.submit(discard))]
        kinds = [kind for kind, _ in outcomes]
        self.assertEqual(kinds.count("discarded"), 1, kinds)
        self.assertNotIn("lost", kinds, kinds)
        self.assertEqual(len([kind for kind in kinds if kind in ("returned", "refused")]), 1, kinds)
        self.assertEqual(DynamicVoucher.objects.filter(book_id=self.book.pk).count(), 0)
        self.assertEqual(DynamicVoucherLine.objects.filter(voucher__book_id=self.book.pk).count(), 0)
        self.assertEqual(DiscardedVoucherRequest.objects.filter(book_id=self.book.pk).count(), 1)

    def test_two_threads_replaying_a_discarded_key_are_both_refused(self):
        discard_draft(self.owner, self.book.pk, self.draft["id"], 0)
        barrier = Barrier(2)

        def replay():
            close_old_connections()
            try:
                actor = get_user_model().objects.get(pk=self.owner.pk)
                barrier.wait(timeout=10)
                create_voucher(actor, self.book.pk, self.key, self.payload)
                return "created"
            except VoucherDiscarded:
                return "refused"
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = [future.result(timeout=30) for future in (pool.submit(replay), pool.submit(replay))]
        self.assertEqual(outcomes, ["refused", "refused"])
        self.assertEqual(DynamicVoucher.objects.filter(book_id=self.book.pk).count(), 0)
        self.assertEqual(DiscardedVoucherRequest.objects.filter(book_id=self.book.pk).count(), 1)

    def test_reopen_and_validated_save_on_the_same_revision_have_one_winner(self):
        owner = teacher("r1_reopen_race")
        resource, source = source_case(owner, "R1-REOPEN")
        book = new_book(owner, resource)
        voucher = create_voucher(owner, book.pk, uuid4(), payload_for(source), ready=True)
        barrier = Barrier(2)

        def reopen():
            close_old_connections()
            try:
                actor = get_user_model().objects.get(pk=owner.pk)
                barrier.wait(timeout=10)
                return "reopened", reopen_voucher(actor, book.pk, voucher["id"], 0)
            except (VoucherConflict, VoucherLocked) as error:
                return "lost", error
            finally:
                connection.close()

        def save_ready():
            close_old_connections()
            try:
                actor = get_user_model().objects.get(pk=owner.pk)
                barrier.wait(timeout=10)
                return "saved", update_voucher(actor, book.pk, voucher["id"], 0,
                                               payload_for(source, memo="竞争校验"), ready=True)
            except (VoucherConflict, VoucherLocked) as error:
                return "lost", error
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = [future.result(timeout=30)
                        for future in (pool.submit(reopen), pool.submit(save_ready))]
        kinds = [kind for kind, _ in outcomes]
        self.assertEqual(kinds.count("lost"), 1, kinds)
        winner = next(kind for kind in kinds if kind != "lost")
        stored = DynamicVoucher.objects.get(pk=voucher["id"])
        self.assertEqual(stored.revision, 1)
        if winner == "reopened":
            self.assertEqual(stored.status, "draft")
            self.assertEqual(stored.lines.count(), 4)
        else:
            self.assertEqual((stored.status, stored.memo), ("ready", "竞争校验"))
            self.assertEqual(stored.lines.count(), 4)
