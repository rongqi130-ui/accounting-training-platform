"""3B-1C 草稿生命周期收口测试。

补充 `test_voucher_autosave.py` 未覆盖的闭环：放弃草稿后的可读性与编号释放、
自动保存入口的必填标识、保存不改创建时间，以及「保存」与「放弃」在同一修订号上
竞争时的唯一结果。
"""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import close_old_connections, connection
from django.test import TestCase, TransactionTestCase

from .dynamic_vouchers import (
    VoucherConflict, discard_draft, read_voucher, reopen_voucher, save_draft, update_voucher,
)
from .models import DynamicVoucher, DynamicVoucherLine
from .test_accounting_books import source_case, teacher
from .test_dynamic_vouchers import new_book, payload_for


def partial_draft(**changes):
    return {
        "number": "", "date": "", "business_id": None, "memo": "", "document_ids": [],
        "lines": [{"account": "1002", "debit": "8.5"}, {}],
        **changes,
    }


class VoucherLifecycleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher = teacher("lifecycle_teacher")
        cls.resource, cls.source = source_case(cls.teacher, "LC-01")
        cls.book = new_book(cls.teacher, cls.resource)

    def test_discarded_draft_is_gone_from_every_entry_point(self):
        draft = save_draft(self.teacher, self.book.pk, partial_draft(), request_key=uuid4())
        self.assertEqual(discard_draft(self.teacher, self.book.pk, draft["id"], 0)["deleted"], True)
        for operation in (
            lambda: read_voucher(self.teacher, self.book.pk, draft["id"]),
            lambda: update_voucher(self.teacher, self.book.pk, draft["id"], 1, partial_draft()),
            lambda: reopen_voucher(self.teacher, self.book.pk, draft["id"], 1),
        ):
            with self.assertRaises(PermissionDenied):
                operation()
        self.assertEqual(DynamicVoucherLine.objects.count(), 0)

    def test_discarded_number_becomes_available_again(self):
        draft = save_draft(self.teacher, self.book.pk, partial_draft(number="DZ-FREE"),
                           request_key=uuid4())
        self.assertEqual(draft["number"], "DZ-FREE")
        with self.assertRaises(ValidationError) as error:
            save_draft(self.teacher, self.book.pk, partial_draft(number="dz-free"), request_key=uuid4())
        self.assertIn("number", error.exception.message_dict)
        discard_draft(self.teacher, self.book.pk, draft["id"], 0)
        reused = save_draft(self.teacher, self.book.pk, partial_draft(number="DZ-FREE"),
                            request_key=uuid4())
        self.assertEqual((reused["number"], reused["revision"]), ("DZ-FREE", 0))

    def test_autosave_entry_requires_its_identifiers(self):
        with self.assertRaises(ValidationError) as error:
            save_draft(self.teacher, self.book.pk, partial_draft())
        self.assertIn("request_key", error.exception.message_dict)
        draft = save_draft(self.teacher, self.book.pk, partial_draft(), request_key=uuid4())
        with self.assertRaises(ValidationError) as error:
            save_draft(self.teacher, self.book.pk, partial_draft(), voucher_id=draft["id"])
        self.assertIn("revision", error.exception.message_dict)
        self.assertEqual(read_voucher(self.teacher, self.book.pk, draft["id"]), draft)

    def test_autosave_keeps_creation_time_and_only_moves_revision(self):
        draft = save_draft(self.teacher, self.book.pk, partial_draft(), request_key=uuid4(),
                           session_id=uuid4())
        saved = save_draft(self.teacher, self.book.pk, partial_draft(memo="第三次自动保存"),
                           voucher_id=draft["id"], expected_revision=0, session_id=uuid4())
        self.assertEqual(saved["created_at"], draft["created_at"])
        self.assertGreaterEqual(saved["updated_at"], draft["updated_at"])
        self.assertEqual((saved["revision"], saved["status"]), (1, "draft"))
        self.assertEqual(DynamicVoucher.objects.get(pk=draft["id"]).lines.count(), 2)

    def test_promoted_voucher_keeps_its_draft_history_and_can_return(self):
        draft = save_draft(self.teacher, self.book.pk, payload_for(self.source), request_key=uuid4(),
                           session_id=uuid4())
        self.assertEqual(draft["status"], "draft")
        ready = update_voucher(self.teacher, self.book.pk, draft["id"], 0,
                               payload_for(self.source, memo="正式凭证"), ready=True)
        self.assertEqual((ready["status"], ready["revision"], ready["memo"]), ("ready", 1, "正式凭证"))
        self.assertEqual(ready["created_at"], draft["created_at"])
        back = reopen_voucher(self.teacher, self.book.pk, draft["id"], 1)
        self.assertEqual((back["status"], back["revision"]), ("draft", 2))
        self.assertEqual(back["lines"], ready["lines"])


class VoucherSaveDiscardRaceTests(TransactionTestCase):
    def test_save_and_discard_on_the_same_revision_have_one_winner(self):
        owner = teacher("race_owner")
        resource, _source = source_case(owner, "RACE-02")
        book = new_book(owner, resource)
        draft = save_draft(owner, book.pk, partial_draft(), request_key=uuid4())
        barrier = Barrier(2)

        def save():
            close_old_connections()
            try:
                actor = get_user_model().objects.get(pk=owner.pk)
                barrier.wait(timeout=10)
                return "saved", save_draft(actor, book.pk, partial_draft(memo="竞争保存"),
                                           voucher_id=draft["id"], expected_revision=0,
                                           session_id=uuid4())
            except (VoucherConflict, PermissionDenied) as error:
                return "lost", error
            finally:
                connection.close()

        def discard():
            close_old_connections()
            try:
                actor = get_user_model().objects.get(pk=owner.pk)
                barrier.wait(timeout=10)
                return "discarded", discard_draft(actor, book.pk, draft["id"], 0)
            except (VoucherConflict, PermissionDenied) as error:
                return "lost", error
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = [future.result(timeout=30) for future in (pool.submit(save), pool.submit(discard))]
        kinds = [kind for kind, _ in outcomes]
        self.assertEqual(kinds.count("lost"), 1, kinds)
        winner = next(kind for kind in kinds if kind != "lost")
        self.assertIn(winner, ("saved", "discarded"), kinds)
        # 无论谁先提交，库内只能留下与胜方一致的一种结果。
        if winner == "saved":
            stored = DynamicVoucher.objects.get(pk=draft["id"])
            self.assertEqual((stored.revision, stored.memo), (1, "竞争保存"))
            self.assertEqual(DynamicVoucherLine.objects.filter(voucher_id=draft["id"]).count(), 2)
        else:
            self.assertFalse(DynamicVoucher.objects.filter(pk=draft["id"]).exists())
            self.assertEqual(DynamicVoucherLine.objects.filter(voucher_id=draft["id"]).count(), 0)
