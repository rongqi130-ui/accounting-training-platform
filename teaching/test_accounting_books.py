from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import UUID, uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import close_old_connections, connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from .accounting_books import initialize_book, read_book_assessment, read_book_content
from .attachment_test_data import PDF
from .models import AccountingBook, Case, CaseAssessment, CaseContent, CaseDocumentAttachment, CaseResource
from .scoring_rules import default_rules, scoring_issues
from .services import TEACHER_GROUP, classroom_cases


def teacher(username):
    user = get_user_model().objects.create_user(username)
    user.groups.add(Group.objects.get_or_create(name=TEACHER_GROUP)[0])
    return user


def source_case(owner, code="BOOK-01", *, debit_code="1002", credit_code="4001", amount="5000.00"):
    resource = CaseResource.objects.create(creator=owner, code=code, title=code,
                                           mode=Case.Mode.INDIVIDUAL, revision=4)
    business, document, entry = (str(uuid4()) for _ in range(3))
    content = CaseContent.objects.create(
        draft=resource, company={"name": "模拟企业", "industry": "零售", "scope": "商品", "background": "教学案例",
                                 "period_start": "2026-12-01", "period_end": "2026-12-31"},
        accounts=[{"code": debit_code, "name": "借方科目", "kind": "asset", "normal_side": "debit"},
                  {"code": credit_code, "name": "贷方科目", "kind": "equity", "normal_side": "credit"}],
        opening_balances=[{"account": debit_code, "debit": amount}, {"account": credit_code, "credit": amount}],
        transactions=[{"id": business, "number": "YW-001", "date": "2026-12-05", "kind": "receipt",
                       "description": "银行收款", "amount": "100.00"}],
        source_documents=[{"id": document, "business_id": business, "kind": "receipt",
                           "fields": {"date": "2026-12-05", "number": "RCPT-1", "payer": "模拟客户",
                                      "payee": "模拟企业", "purpose": "出资", "amount": "100.00"}}],
    )
    CaseAssessment.objects.create(content=content, reference_answers={business: {
        "explanation": "私有解析",
        "entries": [{"id": entry, "memo": "银行收款", "lines": [
            {"account": debit_code, "debit": "100.00"},
            {"account": credit_code, "credit": "100.00"},
        ]}],
    }}, scoring_rules=default_rules(content))
    CaseDocumentAttachment.objects.create(content=content, document_id=UUID(document), name="document.pdf",
                                          content_type="application/pdf", data=PDF)
    return resource, content


class AccountingBookInitializationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("book_owner")
        cls.other = teacher("other_teacher")
        cls.student = get_user_model().objects.create_user("book_student", is_staff=True)
        cls.resource, cls.source = source_case(cls.owner)

    def initialize(self, key=None, **kwargs):
        return initialize_book(self.owner, self.resource.pk, key or uuid4(), draft_revision=4, **kwargs)

    def test_valid_draft_copies_content_attachments_and_protects_scoring(self):
        self.source.transactions[0]["scoring_rules"] = "do not copy unschematized private data"
        self.source.source_documents[0]["fields"]["reference_answers"] = "do not copy"
        self.source.save(update_fields=["transactions", "source_documents"])
        book = self.initialize()
        self.assertEqual((book.created_by, book.resource, book.source_revision, book.status),
                         (self.owner, self.resource, 4, AccountingBook.Status.READY))
        self.assertIsNone(book.source_version_id)
        self.assertEqual(self.source.draft_id, self.resource.pk)
        data = read_book_content(self.owner, book.pk)
        self.assertEqual(data["company"], self.source.company)
        self.assertEqual(data["accounts"], self.source.accounts)
        self.assertEqual(data["opening_balances"], [
            {"account": "1002", "debit": "5000.00", "credit": "0.00"},
            {"account": "4001", "debit": "0.00", "credit": "5000.00"},
        ])
        self.assertEqual(data["transactions"][0]["amount"], "100.00")
        self.assertNotIn("scoring_rules", data["transactions"][0])
        self.assertNotIn("reference_answers", data["source_documents"][0]["fields"])
        self.assertEqual(bytes(book.content_snapshot.document_attachments.get().data),
                         bytes(self.source.document_attachments.get().data))
        private = read_book_assessment(self.owner, book.pk)
        self.assertEqual(private["reference_answers"], self.source.assessment.reference_answers)
        self.assertEqual(private["scoring_rules"]["scope"], {"book": str(book.pk)})
        self.assertEqual(scoring_issues(book.content_snapshot, private["scoring_rules"]), [])
        self.assertEqual(self.source.assessment.scoring_rules["scope"], {"draft": self.resource.pk})

    def test_concrete_version_uses_its_own_version_content_and_assessment(self):
        version = Case.objects.create(resource=self.resource, version=2, code=self.resource.code,
                                      title="特定版本", instructions="", mode=Case.Mode.INDIVIDUAL)
        snapshot = CaseContent.objects.create(
            version=version, company={**self.source.company, "name": "已固定版本"},
            accounts=self.source.accounts, opening_balances=self.source.opening_balances,
            transactions=self.source.transactions, source_documents=self.source.source_documents,
        )
        CaseAssessment.objects.create(content=snapshot, reference_answers=self.source.assessment.reference_answers)
        book = initialize_book(self.owner, self.resource.pk, uuid4(), version_id=version.pk)
        self.assertEqual(book.source_version_id, version.pk)
        self.assertIsNone(book.source_revision)
        self.assertEqual(read_book_content(self.owner, book.pk)["company"]["name"], "已固定版本")
        self.assertNotIn(version, classroom_cases())

    def test_books_from_different_charts_and_opening_balances_are_isolated(self):
        another, _ = source_case(self.owner, "BOOK-02", debit_code="1122", credit_code="2202", amount="123.45")
        first = self.initialize()
        second = initialize_book(self.owner, another.pk, uuid4(), draft_revision=4)
        third = self.initialize()
        self.assertEqual(len({first.pk, second.pk, third.pk}), 3)
        self.assertEqual(len({first.content_snapshot.pk, second.content_snapshot.pk, third.content_snapshot.pk}), 3)
        for book, code, balance in ((first, "1002", "5000.00"), (second, "1122", "123.45")):
            data = read_book_content(self.owner, book.pk)
            self.assertEqual(data["accounts"][0]["code"], code)
            self.assertEqual(data["opening_balances"][0]["debit"], balance)

    def test_replay_is_idempotent_and_preserves_snapshot_after_editor_changes(self):
        key = uuid4()
        book = self.initialize(key)
        expected = read_book_content(self.owner, book.pk)
        assessment = read_book_assessment(self.owner, book.pk)
        self.resource.revision = 5
        self.resource.save(update_fields=["revision"])
        self.source.company["name"] = "新企业"
        self.source.accounts[0]["name"] = "新科目"
        self.source.opening_balances[0]["debit"] = "1.00"
        self.source.transactions[0]["description"] = "新业务"
        self.source.source_documents[0]["fields"]["purpose"] = "新用途"
        self.source.save()
        self.source.document_attachments.update(data=b"new file")
        self.source.assessment.reference_answers = {}
        self.source.assessment.save(update_fields=["reference_answers"])
        self.assertEqual(self.initialize(key).pk, book.pk)
        self.assertEqual(read_book_content(self.owner, book.pk), expected)
        self.assertEqual(read_book_assessment(self.owner, book.pk), assessment)
        self.assertEqual(bytes(book.content_snapshot.document_attachments.get().data), PDF)
        with self.assertRaisesMessage(ValidationError, "此请求标识已用于其他来源"):
            initialize_book(self.owner, self.resource.pk, key, draft_revision=5)
        with self.assertRaisesMessage(ValidationError, "草稿已更新或归档"):
            self.initialize()
        self.assertEqual(AccountingBook.objects.count(), 1)

    def test_permission_checks_cover_initialization_and_both_readers(self):
        book = self.initialize()
        for actor in (self.student, self.other, AnonymousUser()):
            with self.subTest(actor=actor), self.assertRaises(PermissionDenied):
                initialize_book(actor, self.resource.pk, book.request_key, draft_revision=4)
            for read in (read_book_content, read_book_assessment):
                with self.subTest(actor=actor, reader=read), self.assertRaises(PermissionDenied):
                    read(actor, book.pk)
        other_resource, _ = source_case(self.other, "BOOK-OTHER")
        owned_by_other = initialize_book(self.other, other_resource.pk, book.request_key, draft_revision=4)
        self.assertNotEqual(owned_by_other.pk, book.pk)
        with self.assertRaises(PermissionDenied):
            read_book_assessment(self.owner, owned_by_other.pk)

    def test_missing_and_incomplete_sources_fail_without_creating_a_book(self):
        blank = CaseResource.objects.create(creator=self.owner, code="BLANK", title="空白",
                                            mode=Case.Mode.INDIVIDUAL)
        with self.assertRaisesMessage(ValidationError, "没有可用的内容快照"):
            initialize_book(self.owner, blank.pk, uuid4(), draft_revision=0)
        CaseContent.objects.create(draft=blank)
        with self.assertRaisesMessage(ValidationError, "会计期间无效"):
            initialize_book(self.owner, blank.pk, uuid4(), draft_revision=0)
        with self.assertRaisesMessage(ValidationError, "请明确选择"):
            initialize_book(self.owner, blank.pk, uuid4())
        self.assertFalse(AccountingBook.objects.exists())

    def test_archived_draft_and_version_from_another_resource_are_rejected(self):
        self.resource.status = CaseResource.Status.ARCHIVED
        self.resource.save(update_fields=["status"])
        with self.assertRaisesMessage(ValidationError, "草稿已更新或归档"):
            self.initialize()
        other_resource, _ = source_case(self.other, "OTHER")
        version = Case.objects.create(resource=other_resource, code="OTHER-V", title="其他老师版本",
                                      instructions="", mode=Case.Mode.INDIVIDUAL)
        CaseContent.objects.create(version=version)
        with self.assertRaisesMessage(ValidationError, "没有可用的内容快照"):
            initialize_book(self.owner, self.resource.pk, uuid4(), version_id=version.pk)
        self.assertFalse(AccountingBook.objects.exists())

    def test_bad_account_codes_duplicate_openings_and_orphaned_balances_are_rejected(self):
        for field, data, message in (
            ("accounts", [{"code": "bad code"}], "科目编码无效"),
            ("accounts", [{"code": "1002"}, {"code": "1002"}], "科目编码重复"),
            ("opening_balances", [{"account": "X99", "debit": "1"}], "期初余额引用了不存在的科目 X99"),
            ("opening_balances", self.source.opening_balances * 2, "期初余额科目重复"),
        ):
            with self.subTest(message=message):
                CaseContent.objects.filter(pk=self.source.pk).update(**{field: data})
                with self.assertRaisesMessage(ValidationError, message):
                    self.initialize()
                CaseContent.objects.filter(pk=self.source.pk).update(**{field: getattr(self.source, field)})
        self.assertFalse(AccountingBook.objects.exists())

    def test_invalid_amounts_and_out_of_balance_are_reported(self):
        for balances, message in (
            ([{"account": "1002", "debit": "100.001"}], "期初金额格式无效"),
            ([{"account": "1002", "debit": "1", "credit": "1"}], "期初余额须只填一方"),
            ([{"account": "1002", "debit": "5000.00"}, {"account": "4001", "credit": "4999.99"}], "期初余额不平衡"),
        ):
            with self.subTest(message=message):
                CaseContent.objects.filter(pk=self.source.pk).update(opening_balances=balances)
                with self.assertRaisesMessage(ValidationError, message):
                    self.initialize()
        self.assertFalse(AccountingBook.objects.exists())

    def test_document_relationship_and_scoring_validation(self):
        [document] = self.source.source_documents
        CaseContent.objects.filter(pk=self.source.pk).update(source_documents=[{**document, "business_id": str(uuid4())}])
        with self.assertRaisesMessage(ValidationError, "未关联来源版本中的经济业务"):
            self.initialize()
        CaseContent.objects.filter(pk=self.source.pk).update(source_documents=[document])
        CaseAssessment.objects.filter(content=self.source).update(scoring_rules={"scope": {"draft": -1}})
        with self.assertRaisesMessage(ValidationError, "评分配置与当前案例草稿或版本不一致"):
            self.initialize()
        self.assertFalse(AccountingBook.objects.exists())

    def test_rollback_after_attachment_write_failure_allows_retry(self):
        key = uuid4()
        before = CaseContent.objects.count(), CaseAssessment.objects.count(), CaseDocumentAttachment.objects.count()
        with patch.object(CaseDocumentAttachment.objects, "bulk_create", side_effect=RuntimeError("simulated failure")):
            with self.assertRaisesMessage(RuntimeError, "simulated failure"):
                self.initialize(key)
        self.assertFalse(AccountingBook.objects.exists())
        self.assertEqual((CaseContent.objects.count(), CaseAssessment.objects.count(),
                          CaseDocumentAttachment.objects.count()), before)
        self.assertEqual(self.initialize(key).content_snapshot.document_attachments.count(), 1)


class AccountingBookConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.owner = teacher("concurrent_owner")
        self.resource, _ = source_case(self.owner)

    def simultaneous(self, keys):
        barrier = Barrier(len(keys))

        def create(request_key):
            close_old_connections()
            try:
                actor = get_user_model().objects.get(pk=self.owner.pk)
                barrier.wait(timeout=10)
                return initialize_book(actor, self.resource.pk, request_key, draft_revision=4).pk
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=len(keys)) as workers:
            return list(workers.map(create, keys))

    def test_same_request_concurrently_creates_one_complete_book(self):
        key = uuid4()
        ids = self.simultaneous([key, key])
        self.assertEqual(ids[0], ids[1])
        self.assertEqual(AccountingBook.objects.count(), 1)
        snapshot = CaseContent.objects.get(book_id=ids[0])
        self.assertEqual(snapshot.document_attachments.count(), 1)
        self.assertEqual(snapshot.assessment.scoring_rules["scope"], {"book": str(ids[0])})

    def test_distinct_requests_concurrently_create_independent_books(self):
        ids = self.simultaneous([uuid4(), uuid4()])
        self.assertNotEqual(ids[0], ids[1])
        self.assertEqual(CaseContent.objects.filter(book_id__in=ids).count(), 2)


class AccountingBookMigrationTests(TransactionTestCase):
    def test_upgrade_keeps_existing_draft_version_attachment_and_practice_score(self):
        old = ("teaching", "0004_case_document_attachment")
        new = ("teaching", "0005_accounting_book_snapshot")
        executor = MigrationExecutor(connection)
        executor.migrate([old])
        try:
            apps = executor.loader.project_state([old, ("practice", "0001_initial")]).apps
            user = apps.get_model("auth", "User").objects.create(username="pre_migration")
            resource = apps.get_model("teaching", "CaseResource").objects.create(
                creator=user, code="PRE-MIGRATION", title="旧案例", mode="individual",
            )
            version = apps.get_model("teaching", "Case").objects.create(
                resource=resource, code="PRE-MIGRATION", title="旧版本", mode="individual", instructions="",
            )
            content_model = apps.get_model("teaching", "CaseContent")
            draft = content_model.objects.create(draft=resource, company={"name": "旧草稿"})
            snapshot = content_model.objects.create(version=version, company={"name": "历史版本"})
            apps.get_model("teaching", "CaseAssessment").objects.create(content=draft, reference_answers={"legacy": True})
            attachment = apps.get_model("teaching", "CaseDocumentAttachment").objects.create(
                content=snapshot, document_id=uuid4(), name="history.pdf", content_type="application/pdf", data=b"legacy",
            )
            attempt = apps.get_model("practice", "PracticeAttempt").objects.create(
                student=user, case=version, opening_balances={}, completed_at=timezone.now(), score=88,
                grading={"historical": True},
            )
        finally:
            MigrationExecutor(connection).migrate([new])
            latest = MigrationExecutor(connection)
            latest.migrate(latest.loader.graph.leaf_nodes())
        self.assertEqual(CaseContent.objects.get(pk=draft.pk).company, {"name": "旧草稿"})
        self.assertEqual(CaseContent.objects.get(pk=snapshot.pk).version_id, version.pk)
        self.assertEqual(CaseAssessment.objects.get(content_id=draft.pk).reference_answers, {"legacy": True})
        self.assertEqual(bytes(CaseDocumentAttachment.objects.get(pk=attachment.pk).data), b"legacy")
        from practice.models import PracticeAttempt
        self.assertEqual((PracticeAttempt.objects.get(pk=attempt.pk).score,
                          PracticeAttempt.objects.get(pk=attempt.pk).grading), (88, {"historical": True}))
        self.assertFalse(AccountingBook.objects.exists())
