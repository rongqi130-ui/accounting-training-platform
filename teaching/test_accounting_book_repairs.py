from uuid import uuid4

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .accounting_books import initialize_book, read_book_content
from .attachment_test_data import AUDIT_TRUNCATED_PNG, JPEG, PDF, PNG, pdf_bytes
from .attachment_validation import ATTACHMENT_LIMIT, validate_attachment
from .case_editor_views import editor_url
from .models import AccountingBook, CaseAssessment, CaseContent, CaseDocumentAttachment
from .test_accounting_books import source_case, teacher


class AttachmentValidationTests(SimpleTestCase):
    def test_valid_png_jpg_jpeg_pdf_use_the_parsed_format(self):
        for name, data, mime in (
            ("receipt.png", PNG, "image/png"), ("receipt.jpg", JPEG, "image/jpeg"),
            ("scan.JPEG", JPEG, "image/jpeg"), ("invoice.pdf", PDF, "application/pdf"),
        ):
            with self.subTest(filename=name):
                self.assertEqual(validate_attachment(name, data, "application/octet-stream"), mime)

    def test_audited_sentinel_only_png_and_bad_crc_are_rejected(self):
        corrupt = bytearray(PNG)
        corrupt[corrupt.index(b"IDAT") + 4] ^= 1
        for data in (AUDIT_TRUNCATED_PNG, bytes(corrupt)):
            with self.subTest(data=data), self.assertRaisesMessage(ValidationError, "PNG 附件损坏或无法解析"):
                validate_attachment("invalid.png", data, "image/png")

    def test_missing_empty_and_over_limit_files_are_rejected(self):
        for data in (None, b""):
            with self.subTest(data=data), self.assertRaisesMessage(ValidationError, "附件为空或文件内容缺失"):
                validate_attachment("empty.png", data)
        with self.assertRaisesMessage(ValidationError, "附件不能超过 2 MiB"):
            validate_attachment("large.png", PNG + b"0" * ATTACHMENT_LIMIT)

    def test_mismatching_type_truncated_jpeg_and_corrupt_pdf_are_rejected(self):
        for name, data, mime, message in (
            ("wrong.jpg", PNG, "image/jpeg", "文件内容与附件类型不符"),
            ("wrong.png", PNG, "application/pdf", "文件内容与附件类型不符"),
            ("truncated.jpg", JPEG[:-2], "image/jpeg", "JPEG 附件不完整或已截断"),
            ("invalid.jpg", b"\xff\xd8\xff\xd9", "image/jpeg", "JPEG 附件损坏或无法解析"),
            ("invalid.pdf", b"%PDF-1.7\n%%EOF", "application/pdf", "PDF 附件损坏或无法解析"),
            ("broken.pdf", PDF.replace(b"startxref", b"bad-xref", 1),
             "application/pdf", "PDF 附件损坏或无法解析"),
            ("bad-page.pdf", pdf_bytes(corrupt_page=True), "application/pdf", "PDF 附件的页面内容结构无效"),
        ):
            with self.subTest(filename=name), self.assertRaisesMessage(ValidationError, message):
                validate_attachment(name, data, mime)


class AccountingBookRepairTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("r1-book-owner")
        cls.resource, cls.source = source_case(cls.owner)

    def initialize(self, key=None):
        self.resource.refresh_from_db()
        return initialize_book(self.owner, self.resource.pk, key or uuid4(), draft_revision=self.resource.revision)

    def set_accounts(self, accounts):
        self.source.accounts = accounts
        self.source.save(update_fields=["accounts"])

    def initialize_without_writes(self, message, key=None):
        tables = (AccountingBook, CaseContent, CaseAssessment, CaseDocumentAttachment)
        before = [model.objects.count() for model in tables]
        with self.assertRaisesMessage(ValidationError, message):
            self.initialize(key)
        self.assertEqual([model.objects.count() for model in tables], before)

    def test_three_levels_are_copied_in_child_first_order_and_frozen(self):
        root, equity = self.source.accounts
        middle = {**root, "code": "funds.jr", "name": "专用资金", "parent_code": root["code"]}
        leaf = {**root, "code": "FUNDS.BANK", "name": "专项存款", "parent_code": "FUNDS.JR"}
        self.set_accounts([leaf, equity, middle, root])
        book = self.initialize()
        snapshot = read_book_content(self.owner, book.pk)["accounts"]
        self.assertEqual(snapshot, [{**leaf, "parent_code": "funds.jr"}, equity, middle, root])
        self.set_accounts([{**leaf, "parent_code": equity["code"]}, equity, middle, root])
        other = self.initialize()
        self.assertNotEqual(other.pk, book.pk)
        self.assertEqual(read_book_content(self.owner, other.pk)["accounts"][0]["parent_code"], equity["code"])
        self.assertEqual(read_book_content(self.owner, book.pk)["accounts"], snapshot)

    def test_legacy_roots_remain_compatible(self):
        first, second = self.source.accounts
        self.set_accounts([{**first, "parent_code": None}, {**second, "parent_code": ""}])
        self.assertEqual(read_book_content(self.owner, self.initialize().pk)["accounts"], [first, second])

    def test_missing_self_and_unmappable_parents_do_not_create_any_rows(self):
        root, child = self.source.accounts
        for value, reason in (
            ("UNDEFINED", "父级科目 UNDEFINED 在本账套不存在"),
            (child["code"], "不能引用自身作为父级"),
            ({"book_id": str(uuid4()), "code": root["code"]}, "父级标识无效"),
            (1002, "父级标识无效"),
        ):
            with self.subTest(parent=value):
                self.set_accounts([root, {**child, "parent_code": value}])
                self.initialize_without_writes(f"科目 {child['code']} ")
                with self.assertRaisesMessage(ValidationError, reason):
                    self.initialize()

    def test_two_and_three_node_cycles_roll_back(self):
        first, second = self.source.accounts
        third = {**first, "code": "THIRD", "parent_code": first["code"]}
        for circle in (
            [{**first, "parent_code": second["code"]}, {**second, "parent_code": first["code"]}],
            [{**first, "parent_code": second["code"]}, {**second, "parent_code": third["code"]}, third],
        ):
            with self.subTest(size=len(circle)):
                self.set_accounts(circle)
                self.initialize_without_writes("形成循环引用")

    def test_code_that_exists_only_in_another_case_or_book_is_rejected(self):
        resource, _ = source_case(self.owner, "EXTERNAL", debit_code="OUTSIDE")
        initialize_book(self.owner, resource.pk, uuid4(), draft_revision=resource.revision)
        root, child = self.source.accounts
        self.set_accounts([root, {**child, "parent_code": "OUTSIDE"}])
        self.initialize_without_writes("父级科目 OUTSIDE 在本账套不存在")

    def test_corrupt_and_zero_byte_snapshots_roll_back_and_report_document(self):
        for name, data, mime in (
            ("truncated.png", AUDIT_TRUNCATED_PNG, "image/png"),
            ("empty.pdf", b"", "application/pdf"),
            ("truncated.jpg", JPEG[:-2], "image/jpeg"),
            ("not-pdf.pdf", b"%PDF-1.7\n%%EOF", "application/pdf"),
            ("wrong.jpg", PNG, "image/jpeg"),
            ("large.png", PNG + b"0" * ATTACHMENT_LIMIT, "image/png"),
        ):
            with self.subTest(filename=name):
                self.source.document_attachments.update(name=name, data=data, content_type=mime)
                self.initialize_without_writes(f"原始凭证 RCPT-1 的附件 {name}")

    def test_optional_attachment_and_declared_missing_attachment_differ(self):
        self.source.document_attachments.all().delete()
        doc, = self.source.source_documents
        doc["has_attachment"] = True
        self.source.save(update_fields=["source_documents"])
        key = uuid4()
        self.initialize_without_writes("原始凭证 RCPT-1 已关联的附件文件缺失", key)
        del doc["has_attachment"]
        self.source.save(update_fields=["source_documents"])
        book = self.initialize(key)
        self.assertFalse(book.content_snapshot.document_attachments.exists())

    def test_invalid_upload_preserves_fields_and_original_attachment_then_valid_replace(self):
        doc, = self.source.source_documents
        path = editor_url(self.resource.pk, "documents", doc["business_id"], doc["id"])
        download = reverse("resources:editor_attachment", args=[self.resource.pk, doc["id"]])
        self.client.force_login(self.owner)
        old_fields = dict(doc["fields"])
        new_fields = {**old_fields, "purpose": "本次输入的凭证用途"}
        for filename, data, kind in (
            ("truncated.png", AUDIT_TRUNCATED_PNG, "image/png"),
            ("empty.png", b"", "image/png"),
            ("corrupt.pdf", b"%PDF-1.7\n%%EOF", "application/pdf"),
        ):
            with self.subTest(filename=filename):
                response = self.client.post(path, {
                    "revision": self.resource.revision, "action": "save", **new_fields,
                    "attachment": SimpleUploadedFile(filename, data, content_type=kind),
                })
                self.assertEqual(response.status_code, 200)
                self.assertIn("attachment", response.context["form"].errors)
                self.assertEqual(response.context["form"]["purpose"].value(), new_fields["purpose"])
                self.source.refresh_from_db()
                self.assertEqual(self.source.source_documents[0]["fields"], old_fields)
                self.assertEqual(self.client.get(download).content, PDF)
        response = self.client.post(path, {"revision": self.resource.revision, "action": "save", **new_fields,
                                          "attachment": SimpleUploadedFile("valid.jpeg", JPEG, "image/jpeg")})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get(download).content, JPEG)
        self.source.refresh_from_db()
        self.assertEqual(self.source.source_documents[0]["fields"], new_fields)
        self.assertTrue(self.source.source_documents[0]["has_attachment"])

    def test_repair_existing_file_in_editor_retries_same_key_and_keeps_historical_book(self):
        historical = self.initialize()
        frozen = historical.content_snapshot.document_attachments.get()
        self.source.document_attachments.update(data=b"")
        key = uuid4()
        self.initialize_without_writes("RCPT-1 的附件 document.pdf：附件为空", key)
        doc, = self.source.source_documents
        self.client.force_login(self.owner)
        path = editor_url(self.resource.pk, "documents", doc["business_id"], doc["id"])
        response = self.client.post(path, {"revision": self.resource.revision, "action": "save", **doc["fields"],
                                          "attachment": SimpleUploadedFile("restored.png", PNG, "image/png")})
        self.assertEqual(response.status_code, 302)
        rebuilt = self.initialize(key)
        self.assertEqual(self.initialize(key).pk, rebuilt.pk)
        self.assertEqual(bytes(rebuilt.content_snapshot.document_attachments.get().data), PNG)
        frozen.refresh_from_db()
        self.assertEqual(bytes(frozen.data), PDF)
