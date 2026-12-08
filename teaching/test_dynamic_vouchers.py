from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import close_old_connections, connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from .accounting_books import initialize_book
from .dynamic_vouchers import (
    create_voucher, read_voucher, read_voucher_attachment, read_voucher_context, update_voucher,
)
from .models import AccountingBook, CaseContent, DynamicVoucher, DynamicVoucherLine
from .test_accounting_books import source_case, teacher


def payload_for(source, **changes):
    return {
        "number": "DZ-001", "date": "2026-12-10", "business_id": source.transactions[0]["id"],
        "memo": "动态业务凭证", "document_ids": [source.source_documents[0]["id"]],
        "lines": [
            {"account": source.accounts[0]["code"], "debit": "0.10"},
            {"account": source.accounts[0]["code"], "debit": "0.20"},
            {"account": source.accounts[1]["code"], "credit": "0.01"},
            {"account": source.accounts[1]["code"], "credit": "0.29"},
        ],
        **changes,
    }


def new_book(owner, resource):
    return initialize_book(owner, resource.pk, uuid4(), draft_revision=resource.revision)


class DynamicVoucherTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher = teacher("voucher_teacher")
        cls.other = teacher("other_voucher_teacher")
        cls.student = get_user_model().objects.create_user("voucher_student", is_staff=True)
        cls.resource, cls.source = source_case(cls.teacher, "DV-CHART", debit_code="BANK.EUR", credit_code="CAPITAL")
        cls.book = new_book(cls.teacher, cls.resource)
        cls.other_resource, cls.other_source = source_case(cls.teacher, "DV-SECOND", debit_code="EXTERNAL")
        cls.second_book = new_book(cls.teacher, cls.other_resource)

    def create(self, *, key=None, ready=True, **changes):
        return create_voucher(self.teacher, self.book.pk, key or uuid4(), payload_for(self.source, **changes), ready=ready)

    def test_ready_voucher_records_custom_business_and_four_exact_ordered_lines(self):
        result = self.create(number=" dz-001 ")
        self.assertEqual(result["number"], "DZ-001")
        self.assertEqual(result["status"], DynamicVoucher.Status.READY)
        self.assertEqual(result["date"], date(2026, 12, 10))
        self.assertEqual(str(result["business_id"]), self.source.transactions[0]["id"])
        self.assertEqual(result["document_ids"], [self.source.source_documents[0]["id"]])
        self.assertEqual(result["lines"][0], {"account": "BANK.EUR", "debit": "0.10", "credit": None})
        self.assertEqual(result["lines"][-1]["credit"], "0.29")
        voucher = DynamicVoucher.objects.get(pk=result["id"])
        self.assertEqual(list(voucher.lines.values_list("position", "debit")), [
            (1, Decimal("0.10")), (2, Decimal("0.20")), (3, None), (4, None),
        ])
        self.assertEqual(read_voucher(self.teacher, self.book.pk, result["id"]), result)

    def test_draft_supports_blank_header_and_unbalanced_partial_lines(self):
        draft = create_voucher(self.teacher, self.book.pk, uuid4(), {
            "lines": [{"account": "BANK.EUR", "debit": "12"}, {}],
        })
        self.assertEqual(draft["status"], DynamicVoucher.Status.DRAFT)
        self.assertFalse(draft["number"])
        self.assertIsNone(draft["business_id"])
        self.assertEqual(draft["lines"], [
            {"account": "BANK.EUR", "debit": "12.00", "credit": None},
            {"account": "", "debit": None, "credit": None},
        ])
        with self.assertRaises(ValidationError) as error:
            create_voucher(self.teacher, self.book.pk, uuid4(), {}, ready=True)
        self.assertEqual(set(error.exception.message_dict), {"number", "date", "business_id", "memo", "lines"})
        self.assertEqual(self.book.vouchers.count(), 1)

    def test_edit_replaces_lines_and_stale_revision_cannot_write_again(self):
        original = self.create()
        payload = payload_for(self.source, memo="改写摘要", lines=[
            {"account": "BANK.EUR", "credit": "22.20"}, {"account": "CAPITAL", "debit": "22.20"},
        ])
        updated = update_voucher(self.teacher, self.book.pk, original["id"], 0, payload, ready=True)
        self.assertEqual(updated["revision"], 1)
        self.assertEqual(updated["created_at"], original["created_at"])
        self.assertGreaterEqual(updated["updated_at"], original["updated_at"])
        self.assertEqual(updated["memo"], "改写摘要")
        self.assertEqual(updated["lines"][0]["credit"], "22.20")
        self.assertEqual(DynamicVoucherLine.objects.filter(voucher_id=original["id"]).count(), 2)
        with self.assertRaises(ValidationError) as error:
            update_voucher(self.teacher, self.book.pk, original["id"], 0, payload, ready=True)
        self.assertEqual(error.exception.error_dict["revision"][0].code, "voucher_conflict")
        self.assertEqual(read_voucher(self.teacher, self.book.pk, original["id"]), updated)

    def test_unbalanced_and_dual_direction_errors_preserve_input_and_database(self):
        result = self.create()
        payload = payload_for(self.source, lines=[
            {"account": "BANK.EUR", "debit": "1.00"}, {"account": "CAPITAL", "credit": "0.99"},
        ])
        copy = deepcopy(payload)
        with self.assertRaises(ValidationError) as error:
            update_voucher(self.teacher, self.book.pk, result["id"], 0, payload, ready=True)
        self.assertIn("借贷不平衡", error.exception.message_dict["lines"][0])
        self.assertEqual(payload, copy)
        self.assertEqual(read_voucher(self.teacher, self.book.pk, result["id"]), result)
        payload["lines"][0]["credit"] = "1.00"
        with self.assertRaises(ValidationError) as error:
            create_voucher(self.teacher, self.book.pk, uuid4(), payload)
        self.assertIn("只能填写", error.exception.message_dict["lines.0.credit"][0])

    def test_invalid_money_values_and_capacity_have_field_errors(self):
        for value in ("0", "-1", "0.001", "1e2", "ABC", "1000000000000", 0.1, True):
            with self.subTest(amount=value), self.assertRaises(ValidationError) as error:
                self.create(ready=False, lines=[{"account": "BANK.EUR", "debit": value}])
            self.assertIn("lines.0.debit", error.exception.message_dict)
        for count in (30, 31):
            with self.subTest(count=count):
                lines = [{"account": "BANK.EUR"} for _ in range(count)]
                if count == 30:
                    self.assertEqual(len(self.create(ready=False, lines=lines)["lines"]), 30)
                else:
                    with self.assertRaises(ValidationError) as error:
                        self.create(ready=False, lines=lines)
                    self.assertIn("lines", error.exception.message_dict)

    def test_accounting_period_includes_both_bounds_and_rejects_other_dates(self):
        for daily in ("2026-12-01", "2026-12-31"):
            self.assertEqual(self.create(number=daily, date=daily)["date"].isoformat(), daily)
        for daily in ("2026-11-30", "2027-01-01", "2026-12-32"):
            with self.subTest(date=daily), self.assertRaises(ValidationError) as error:
                self.create(date=daily)
            self.assertIn("date", error.exception.message_dict)

    def test_cross_book_references_and_cross_business_document_are_rejected(self):
        with self.assertRaises(ValidationError) as error:
            self.create(business_id=self.other_source.transactions[0]["id"],
                        document_ids=[self.other_source.source_documents[0]["id"]],
                        lines=[{"account": "EXTERNAL", "debit": "1"}, {"account": "CAPITAL", "credit": "1"}])
        self.assertTrue({"business_id", "document_ids.0", "lines.0.account"} <= set(error.exception.message_dict))
        old_business = self.source.transactions[0]
        new_business = {**old_business, "id": str(uuid4()), "number": "YW-002"}
        new_document = {**self.source.source_documents[0], "id": str(uuid4()), "business_id": new_business["id"]}
        self.source.transactions.append(new_business)
        self.source.source_documents.append(new_document)
        self.source.save(update_fields=["transactions", "source_documents"])
        assessment = self.source.assessment
        assessment.reference_answers[new_business["id"]] = assessment.reference_answers[old_business["id"]]
        assessment.scoring_rules = {}
        assessment.save(update_fields=["reference_answers", "scoring_rules"])
        book = new_book(self.teacher, self.resource)
        with self.assertRaises(ValidationError) as error:
            create_voucher(self.teacher, book.pk, uuid4(),
                           payload_for(self.source, document_ids=[new_document["id"]]), ready=True)
        self.assertIn("document_ids.0", error.exception.message_dict)

    def test_non_leaf_cannot_be_posted_and_snapshot_parent_is_visible(self):
        self.source.accounts.append({"code": "BANK.SUB", "name": "银行子科目", "kind": "asset",
                                     "normal_side": "debit", "parent_code": "BANK.EUR"})
        self.source.save(update_fields=["accounts"])
        book = new_book(self.teacher, self.resource)
        context = read_voucher_context(self.teacher, book.pk)
        choices = {row["code"]: row["postable"] for row in context["accounts"]}
        self.assertFalse(choices["BANK.EUR"])
        self.assertTrue(choices["BANK.SUB"])
        with self.assertRaises(ValidationError) as error:
            create_voucher(self.teacher, book.pk, uuid4(), payload_for(self.source), ready=True)
        self.assertIn("末级科目", error.exception.message_dict["lines.0.account"][0])
        ready = create_voucher(self.teacher, book.pk, uuid4(), payload_for(self.source, lines=[
            {"account": "BANK.SUB", "debit": "1.00"}, {"account": "CAPITAL", "credit": "1.00"},
        ]), ready=True)
        self.assertEqual(ready["status"], "ready")

    def test_request_replay_and_number_uniqueness_are_book_scoped(self):
        key = uuid4()
        original = self.create(key=key)
        self.assertEqual(self.create(key=key, number="dz-001")["id"], original["id"])
        with self.assertRaises(ValidationError) as error:
            self.create(key=key, memo="另一个请求内容")
        self.assertIn("request_key", error.exception.message_dict)
        with self.assertRaises(ValidationError) as error:
            self.create(number="Dz-001")
        self.assertIn("number", error.exception.message_dict)
        second = create_voucher(self.teacher, self.second_book.pk, key, payload_for(self.other_source), ready=True)
        self.assertNotEqual(second["id"], original["id"])
        self.assertEqual(DynamicVoucher.objects.count(), 2)

    def test_header_and_existing_lines_roll_back_if_line_insert_fails(self):
        key = uuid4()
        with patch.object(DynamicVoucherLine.objects, "bulk_create", side_effect=RuntimeError("line write failed")):
            with self.assertRaisesMessage(RuntimeError, "line write failed"):
                self.create(key=key)
        self.assertFalse(DynamicVoucher.objects.exists())
        self.assertFalse(DynamicVoucherLine.objects.exists())
        original = self.create(key=key)
        with patch.object(DynamicVoucherLine.objects, "bulk_create", side_effect=RuntimeError("line write failed")):
            with self.assertRaisesMessage(RuntimeError, "line write failed"):
                update_voucher(self.teacher, self.book.pk, original["id"], 0,
                               payload_for(self.source, memo="不应落库"), ready=True)
        self.assertEqual(read_voucher(self.teacher, self.book.pk, original["id"]), original)

    def test_snapshot_with_source_edits_and_attachment_access_remains_isolated(self):
        baseline = read_voucher_context(self.teacher, self.book.pk)
        self.assertEqual(set(baseline), {"book_id", "period_start", "period_end", "accounts", "businesses", "documents"})
        self.assertNotIn("私有解析", str(baseline))
        self.assertNotIn("scoring_rules", str(baseline))
        metadata = baseline["documents"][0]["attachment"]
        self.assertNotIn("data", metadata)
        saved = read_voucher_attachment(self.teacher, self.book.pk, metadata["id"])
        self.source.company["period_end"] = "2026-12-02"
        self.source.transactions[0]["description"] = "源业务发生修改"
        self.source.accounts[0]["name"] = "源科目发生修改"
        self.source.save()
        self.source.document_attachments.update(data=b"source mutated")
        self.assertEqual(read_voucher_context(self.teacher, self.book.pk), baseline)
        self.assertEqual(read_voucher_attachment(self.teacher, self.book.pk, metadata["id"]), saved)
        self.assertEqual(self.create()["status"], "ready")
        other_metadata = read_voucher_context(self.teacher, self.second_book.pk)["documents"][0]["attachment"]
        with self.assertRaises(PermissionDenied):
            read_voucher_attachment(self.teacher, self.book.pk, other_metadata["id"])

    def test_permissions_cover_all_entry_points_and_even_the_owners_other_book(self):
        voucher = self.create()
        attachment = read_voucher_context(self.teacher, self.book.pk)["documents"][0]["attachment"]
        payload = payload_for(self.source)
        for actor in (self.other, self.student, AnonymousUser()):
            operations = (
                lambda: read_voucher_context(actor, self.book.pk),
                lambda: read_voucher_attachment(actor, self.book.pk, attachment["id"]),
                lambda: read_voucher(actor, self.book.pk, voucher["id"]),
                lambda: create_voucher(actor, self.book.pk, uuid4(), payload, ready=True),
                lambda: update_voucher(actor, self.book.pk, voucher["id"], 0, payload, ready=True),
            )
            for operation in operations:
                with self.subTest(actor=actor), self.assertRaises(PermissionDenied):
                    operation()
        with self.assertRaises(PermissionDenied):
            read_voucher(self.teacher, self.second_book.pk, voucher["id"])
        with self.assertRaises(PermissionDenied):
            update_voucher(self.teacher, self.second_book.pk, voucher["id"], 0, payload)

    def test_orphan_book_without_snapshot_cannot_be_used(self):
        orphan = AccountingBook.objects.create(resource=self.resource, created_by=self.teacher,
                                               request_key=uuid4(), source_revision=4)
        with self.assertRaises(ValidationError) as error:
            create_voucher(self.teacher, orphan.pk, uuid4(), payload_for(self.source), ready=True)
        self.assertIn("book", error.exception.message_dict)


class DynamicVoucherConcurrencyTests(TransactionTestCase):
    def test_same_creation_request_in_two_connections_creates_single_voucher(self):
        owner = teacher("voucher_concurrency")
        resource, source = source_case(owner)
        book = new_book(owner, resource)
        key = uuid4()
        payload = payload_for(source)
        barrier = Barrier(2)

        def submit():
            close_old_connections()
            try:
                actor = get_user_model().objects.get(pk=owner.pk)
                barrier.wait(timeout=10)
                return create_voucher(actor, book.pk, key, payload, ready=True)["id"]
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.submit(submit), pool.submit(submit)
            self.assertEqual(first.result(), second.result())
        self.assertEqual(DynamicVoucher.objects.count(), 1)
        self.assertEqual(DynamicVoucherLine.objects.count(), 4)


class DynamicVoucherMigrationTests(TransactionTestCase):
    def test_upgrade_preserves_prior_accounting_book_snapshot(self):
        old = ("teaching", "0005_accounting_book_snapshot")
        executor = MigrationExecutor(connection)
        executor.migrate([old])
        # 回到当前最新叶子节点，既验证 0005 之后的整条升级链，也让后续用例
        # 拿到完整表结构；用图上的叶子节点而不是写死版本号，新增迁移时无需再改。
        latest = executor.loader.graph.leaf_nodes()
        try:
            apps = executor.loader.project_state([old]).apps
            user = apps.get_model("auth", "User").objects.create(username="existing_book_owner")
            resource = apps.get_model("teaching", "CaseResource").objects.create(
                creator=user, code="OLD", title="旧案例", mode="individual",
            )
            book = apps.get_model("teaching", "AccountingBook").objects.create(
                resource=resource, created_by=user, request_key=uuid4(), source_revision=4,
            )
            accounts = [{"code": "F01", "name": "原快照科目", "kind": "asset", "normal_side": "debit"}]
            snapshot = apps.get_model("teaching", "CaseContent").objects.create(book=book, accounts=accounts)
        finally:
            MigrationExecutor(connection).migrate(latest)
        self.assertEqual(AccountingBook.objects.get(pk=book.pk).source_revision, 4)
        self.assertEqual(CaseContent.objects.get(pk=snapshot.pk).accounts, accounts)
        self.assertFalse(DynamicVoucher.objects.exists())
        self.assertFalse(DynamicVoucherLine.objects.exists())
