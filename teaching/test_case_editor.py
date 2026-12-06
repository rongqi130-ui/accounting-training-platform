from base64 import b64decode
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse

from .case_editor_forms import ATTACHMENT_LIMIT
from .case_editor_views import editor_url
from .models import Case, CaseAssessment, CaseContent, CaseDocumentAttachment, CaseResource
from .services import TEACHER_GROUP


PNG = b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a9J0AAAAASUVORK5CYII="
)


class CaseEditorTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher = get_user_model().objects.create_user("case-editor")
        cls.other = get_user_model().objects.create_user("other-editor")
        cls.student = get_user_model().objects.create_user("case-student")
        group = Group.objects.create(name=TEACHER_GROUP)
        cls.teacher.groups.add(group)
        cls.other.groups.add(group)
        cls.draft = CaseResource.objects.create(
            creator=cls.teacher, code="LAB", title="业务编辑测试", mode=Case.Mode.INDIVIDUAL,
        )
        cls.other_draft = CaseResource.objects.create(
            creator=cls.other, code="OTHER", title="其他草稿", mode=Case.Mode.INDIVIDUAL,
        )

    def setUp(self):
        self.client.force_login(self.teacher)

    def url(self, step, *ids, **query):
        return editor_url(self.draft.pk, step, *ids, **query)

    def draft_data(self):
        return CaseContent.objects.get(draft=self.draft)

    def revision(self):
        self.draft.refresh_from_db()
        return self.draft.revision

    def submit(self, url, action="save", *, status=302, **data):
        response = self.client.post(url, {"action": action, "revision": self.revision(), **data})
        self.assertEqual(response.status_code, status, response.content[:400] if status != 302 else url)
        return response

    def company_fields(self, **overrides):
        return {
            "name": "模拟商贸", "industry": "商贸", "scope": "办公用品零售", "background": "校内实训",
            "period_start": "2026-12-01", "period_end": "2026-12-31", **overrides,
        }

    def configure_accounts(self):
        self.submit(self.url("accounts"), preset="1002", debit="10000.01")
        self.submit(self.url("accounts"), preset="4001", credit="10000.01")
        self.submit(self.url("accounts"), preset="6602")
        self.submit(self.url("accounts"), code="Z100", name="教学自定义资产", kind="asset", normal_side="debit")

    def add_business(self, number="YW-001", **values):
        fields = {"number": number, "date": "2026-12-05", "kind": "expense", "description": "采购办公用品",
                  "amount": "100.01", **values}
        response = self.submit(self.url("businesses"), **fields)
        return response.url.rstrip("/").rsplit("/", 1)[-1]

    def add_bank(self, business, number="BK-01", attach=False):
        fields = {"date": "2026-12-05", "number": number, "payer": "教学企业", "payee": "供应商",
                  "purpose": "办公用品", "amount": "100.01"}
        if attach:
            fields["attachment"] = SimpleUploadedFile("教学回单.png", PNG, content_type="image/png")
        response = self.submit(self.url("documents", business, kind="bank"), **fields)
        return response.url.rstrip("/").rsplit("/", 1)[-1]

    def entry_data(self, debit="100.01", credit="100.01", account="6602"):
        return {
            "memo": "支付办公费用", "lines-TOTAL_FORMS": 2, "lines-INITIAL_FORMS": 2,
            "lines-0-account": account, "lines-0-debit": debit, "lines-0-memo": "费用",
            "lines-1-account": "1002", "lines-1-credit": credit,
        }

    def test_empty_check_is_read_only_and_incomplete_company_and_business_are_saved(self):
        response = self.client.get(self.url("check"))
        self.assertContains(response, "会计期间无效")
        self.assertContains(response, "尚未添加任何经济业务")
        self.assertFalse(CaseContent.objects.filter(draft=self.draft).exists())
        self.submit(self.url("company"), name="尚在填写", period_start="2026-12-31", period_end="2026-12-01")
        self.assertContains(self.client.get(self.url("company")), 'value="尚在填写"')
        response = self.submit(self.url("businesses"), number="DRAFT-1")
        self.assertContains(self.client.get(response.url), "DRAFT-1")
        check = self.client.get(self.url("check"))
        for text in ("DRAFT-1 缺少业务日期", "会计期间无效", "尚未录入标准分录", "缺少行业"):
            self.assertContains(check, text)

    def test_complete_case_reopens_three_businesses_multiple_documents_and_entries(self):
        self.submit(self.url("company"), **self.company_fields())
        self.configure_accounts()
        ids = [self.add_business(f"YW-{i:03d}") for i in range(1, 4)]
        for i, key in enumerate(ids, 1):
            self.add_bank(key, f"BK-{i:02d}")
            self.submit(self.url("answers", key), "explanation", explanation="管理费用增加，银行存款减少")
            self.submit(self.url("answers", key, entry="new"), **self.entry_data())
        expense_url = self.submit(self.url("documents", ids[0], kind="expense"), date="2026-12-05",
                                  number="EXP-1", applicant="示例教师", department="办公室", item="文具", amount="100.01").url
        second_entry_url = self.submit(self.url("answers", ids[0], entry="new"),
                                       **self.entry_data(account="Z100")).url
        preview = self.client.get(expense_url)
        self.assertContains(preview, "单据预览")
        self.assertContains(preview, "EXP-1")
        self.assertContains(preview, "BK-01")
        self.assertContains(self.client.get(second_entry_url), "第 2 笔")
        self.assertContains(self.client.get(self.url("accounts")), "10000.01")
        self.assertContains(self.client.get(self.url("check")), "完整性检查通过")
        content = self.draft_data()
        self.assertIsNone(content.version_id)
        self.assertEqual(len(content.transactions), 3)
        self.assertTrue(all(row["amount"] == "100.01" for row in content.transactions))
        answer = content.assessment.reference_answers[ids[0]]
        self.assertEqual(len(answer["entries"]), 2)
        self.assertEqual(answer["entries"][0]["lines"][0]["debit"], "100.01")
        self.assertEqual(content.assessment.scoring_rules, {})

    def test_business_renumber_reorder_copy_and_delete_keep_associations_consistent(self):
        self.configure_accounts()
        first = self.add_business()
        second = self.add_business("YW-002")
        original = self.add_bank(first, attach=True)
        self.submit(self.url("answers", first, entry="new"), **self.entry_data())
        self.submit(self.url("businesses", first), number="RENAMED", date="2026-12-10",
                    kind="expense", description="修改后业务", amount="100.01")
        self.submit(self.url("businesses", second), "up")
        self.assertEqual([row["id"] for row in self.draft_data().transactions], [second, first])
        response = self.submit(self.url("businesses", first), "copy")
        copied = response.url.rstrip("/").rsplit("/", 1)[-1]
        data = self.draft_data()
        self.assertEqual([row["id"] for row in data.transactions], [second, first, copied])
        self.assertEqual(len({row["number"] for row in data.transactions}), 3)
        copied_doc = [row for row in data.source_documents if row["business_id"] == copied][0]
        self.assertNotEqual(copied_doc["id"], original)
        self.assertEqual(bytes(data.document_attachments.get(document_id=copied_doc["id"]).data), PNG)
        source_answer = data.assessment.reference_answers[first]["entries"][0]
        cloned_answer = data.assessment.reference_answers[copied]["entries"][0]
        self.assertNotEqual(source_answer["id"], cloned_answer["id"])
        self.assertEqual(source_answer["lines"], cloned_answer["lines"])
        self.submit(self.url("businesses", first), "delete")
        data = self.draft_data()
        self.assertEqual([row["id"] for row in data.transactions], [second, copied])
        self.assertNotIn(first, data.assessment.reference_answers)
        self.assertFalse(data.document_attachments.filter(document_id=original).exists())
        self.assertEqual(self.client.get(self.url("documents", second, copied_doc["id"])).status_code, 404)

    def test_copy_whole_draft_preserves_independent_attachments(self):
        business = self.add_business()
        document = self.add_bank(business, attach=True)
        self.client.post(reverse("resources:copy", args=[self.draft.pk]))
        duplicate = CaseResource.objects.get(creator=self.teacher, code__startswith="LAB-COPY-")
        attachment = duplicate.draft_content.document_attachments.get(document_id=document)
        self.assertEqual(bytes(attachment.data), PNG)
        self.submit(self.url("documents", business, document), "delete")
        attachment.refresh_from_db()
        self.assertEqual(bytes(attachment.data), PNG)

    def test_duplicate_codes_and_unsafe_account_removal_are_blocked(self):
        self.configure_accounts()
        business = self.add_business()
        entry_url = self.submit(self.url("answers", business, entry="new"), **self.entry_data()).url
        self.assertContains(self.submit(self.url("businesses"), status=200, number="yw-001"), "已使用该业务编号")
        self.assertContains(self.submit(self.url("accounts"), status=200, preset="1002"), "已使用该科目编码")
        self.assertContains(self.submit(self.url("accounts", account="6602"), "delete", status=400), "仍被标准分录引用",
                            status_code=400)
        self.submit(self.url("accounts", account="6602"), code="Z999", name="改名费用", kind="expense", normal_side="debit")
        self.assertContains(self.client.get(entry_url), "Z999 改名费用")
        self.assertEqual(self.draft_data().assessment.reference_answers[business]["entries"][0]["lines"][0]["account"],
                         "Z999")

    def test_integrity_check_links_opening_period_vouchers_and_unbalanced_entries(self):
        self.submit(self.url("company"), **self.company_fields())
        self.submit(self.url("accounts"), preset="1002", debit="10000.01")
        self.submit(self.url("accounts"), preset="6602")
        business = self.add_business(date="2027-01-01")
        empty_doc = self.submit(self.url("documents", business, kind="invoice"), number="F-1").url
        unbalanced = self.submit(self.url("answers", business, entry="new"), **self.entry_data(credit="100.00")).url
        check = self.client.get(self.url("check"))
        for text in ("期初余额不平衡", "业务日期不在有效会计期间内", "YW-001 第 1 张原始凭证",
                     "分录 1 借贷不平衡，借方 100.01 元，贷方 100.00 元"):
            self.assertContains(check, text)
        self.assertContains(check, empty_doc)
        self.assertContains(check, unbalanced)

    def test_entry_validation_blocks_invalid_amounts_references_and_double_direction(self):
        self.configure_accounts()
        business = self.add_business()
        url = self.url("answers", business, entry="new")
        revision = self.revision()
        for extra in (
            {"lines-0-account": "FAKE"}, {"lines-0-debit": "0.001"},
            {"lines-0-debit": "-1"}, {"lines-0-debit": "NaN"}, {"lines-0-credit": "10"},
        ):
            with self.subTest(extra=extra):
                result = self.submit(url, status=200, **{**self.entry_data(), **extra})
                self.assertTrue(any(line.errors for line in result.context["lines"]))
                self.assertEqual(self.revision(), revision)
        self.assertFalse(CaseAssessment.objects.filter(content=self.draft_data()).exists())

    def test_incomplete_entry_can_be_saved_and_invalid_saved_reference_is_located(self):
        self.configure_accounts()
        business = self.add_business()
        entry_url = self.submit(self.url("answers", business, entry="new"),
                                **{"lines-TOTAL_FORMS": 1, "lines-INITIAL_FORMS": 0, "lines-0-debit": "0.01"}).url
        self.assertContains(self.client.get(self.url("check")), "第 1 行缺少有效的会计科目")
        self.assertContains(self.client.get(entry_url), 'value="0.01"')
        assessment = self.draft_data().assessment
        assessment.reference_answers[business]["entries"][0]["lines"][0]["account"] = "OUT-OF-SCOPE"
        assessment.save(update_fields=["reference_answers"])
        self.assertContains(self.client.get(self.url("check")), "第 1 行缺少有效的会计科目")

    def test_all_document_templates_have_their_structured_fields(self):
        business = self.add_business()
        for kind, fields in (
            ("bank", ("付款方", "收款方")), ("expense", ("报销人", "所属部门")),
            ("invoice", ("销售方", "购买方")), ("receipt", ("付款方", "用途")),
            ("stock", ("仓库", "入库数量")),
        ):
            with self.subTest(kind=kind):
                response = self.client.get(self.url("documents", business, kind=kind))
                for label in fields:
                    self.assertContains(response, label)

    def test_attachment_validation_download_replacement_and_removal(self):
        business = self.add_business()
        document = self.add_bank(business, attach=True)
        download = reverse("resources:editor_attachment", args=[self.draft.pk, document])
        response = self.client.get(download)
        self.assertEqual(response.content, PNG)
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertIn("no-store", response["Cache-Control"])
        path = self.url("documents", business, document)
        revision = self.revision()
        invalid = [
            SimpleUploadedFile("not.png", b"invalid", content_type="image/png"),
            SimpleUploadedFile("not.exe", PNG, content_type="image/png"),
            SimpleUploadedFile("too-big.png", b"x" * (ATTACHMENT_LIMIT + 1), content_type="image/png"),
        ]
        for file in invalid:
            response = self.submit(path, status=200, attachment=file)
            self.assertIn("attachment", response.context["form"].errors)
            self.assertEqual(self.revision(), revision)
        self.assertEqual(self.client.get(download).content, PNG)
        self.submit(path, attachment=SimpleUploadedFile("replacement.png", PNG, content_type="image/png"))
        self.assertEqual(self.draft_data().document_attachments.get().name, "replacement.png")
        self.submit(path, remove_attachment="on")
        self.assertEqual(self.client.get(download).status_code, 404)

    def test_permissions_cover_answers_attachment_and_foreign_child_identifiers(self):
        self.configure_accounts()
        business = self.add_business()
        document = self.add_bank(business, attach=True)
        self.submit(self.url("answers", business), "explanation", explanation="仅本人可见的解析")
        download = reverse("resources:editor_attachment", args=[self.draft.pk, document])
        for user, status in [(self.other, 404), (self.student, 403)]:
            self.client.force_login(user)
            self.assertNotContains(self.client.get(self.url("answers", business)), "仅本人可见", status_code=status)
            self.assertEqual(self.client.get(download).status_code, status)
            self.assertEqual(self.client.post(self.url("company"), {"action": "save", "revision": 0}).status_code, status)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(editor_url(self.other_draft.pk, "documents", business, document)).status_code, 404)
        self.assertEqual(self.client.get(reverse("resources:editor_attachment", args=[
            self.other_draft.pk, document,
        ])).status_code, 404)

    def test_stale_form_cannot_overwrite_different_step_or_replace_attachment(self):
        business = self.add_business()
        document = self.add_bank(business, attach=True)
        old = self.revision()
        self.submit(self.url("company"), **self.company_fields())
        response = self.client.post(self.url("documents", business, document), {
            "action": "save", "revision": old, "attachment": SimpleUploadedFile(
                "stale.png", PNG, content_type="image/png",
            ), "number": "STALE",
        })
        self.assertContains(response, "草稿已更新或归档", status_code=409)
        self.assertEqual(self.revision(), old + 1)
        self.assertEqual(self.draft_data().source_documents[0]["fields"]["number"], "BK-01")
        self.assertEqual(self.draft_data().document_attachments.get().name, "教学回单.png")

    def test_archived_builtins_and_used_versions_cannot_be_edited(self):
        self.submit(self.url("company"), name="现有内容")
        first = Case.objects.get(code="A01", version=1)
        self.assertEqual(self.client.get(editor_url(first.resource_id, "company")).status_code, 404)
        version = Case.objects.create(code="HIST", version=1, title="历史案例", instructions="原版本",
                                      mode=Case.Mode.INDIVIDUAL, resource=self.draft)
        snapshot = CaseContent.objects.create(version=version, company={"name": "历史企业"})
        CaseAssessment.objects.create(content=snapshot, reference_answers={"secret": "原答案"})
        self.assertEqual(self.client.get(self.url("company")).status_code, 404)
        self.assertEqual(self.client.post(self.url("company"), {
            "action": "save", "revision": self.revision(), "name": "禁止覆盖",
        }).status_code, 404)
        snapshot.refresh_from_db()
        self.assertEqual(snapshot.company, {"name": "历史企业"})
        self.assertEqual(snapshot.assessment.reference_answers, {"secret": "原答案"})
        self.draft.status = CaseResource.Status.ARCHIVED
        self.draft.save(update_fields=["status"])
        self.assertEqual(self.client.get(self.url("check")).status_code, 404)

    def test_csrf_and_unrecognized_editor_routes_cannot_write(self):
        checked = Client(enforce_csrf_checks=True)
        checked.force_login(self.teacher)
        self.assertEqual(checked.post(self.url("company"), {"action": "save", "revision": 0}).status_code, 403)
        self.assertEqual(self.client.get(self.url("unknown")).status_code, 404)
        self.assertEqual(self.client.get(self.url("answers", uuid4())).status_code, 404)
        self.assertEqual(self.client.post(self.url("check"), {"action": "save", "revision": 0}).status_code, 405)
        self.assertFalse(CaseContent.objects.filter(draft=self.draft).exists())
