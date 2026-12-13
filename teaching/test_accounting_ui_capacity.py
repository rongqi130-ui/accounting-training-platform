"""UI-06-I7: shared capacity banner, G-10 wording and attachment status copy."""

import re
from pathlib import Path
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .accounting_books import initialize_book
from .test_accounting_books import source_case, teacher


class CapacityTemplateTests(TestCase):
    """Every page shows the banner, and no page fabricates a used figure."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("i7_owner")
        cls.student = get_user_model().objects.create_user("i7_student")
        resource, source = source_case(cls.owner, "I7-LEDGER")
        cls.book = initialize_book(cls.owner, resource.pk, uuid4(), draft_revision=resource.revision)

    def setUp(self):
        self.client.force_login(self.owner)

    def page(self, name):
        if name == "index":
            return self.client.get(reverse("accounting_ui:index"))
        return self.client.get(reverse(f"accounting_ui:{name}", args=[self.book.pk]))

    def test_every_workspace_page_carries_the_shared_capacity_banner(self):
        with self.subTest(page="index"):
            self.assertContains(self.page("index"), "data-capacity-banner")
        for name in ("overview", "account-ledger", "general-ledger", "trial-balance",
                     "voucher-list", "voucher-new"):
            with self.subTest(page=name):
                response = self.page(name)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'data-capacity-banner')
                self.assertContains(response, "容量状态")
                self.assertContains(response, 'data-capacity-service=')

    def test_banner_never_ships_a_placeholder_count(self):
        for name in ("overview", "account-ledger", "general-ledger", "voucher-list", "voucher-new"):
            with self.subTest(page=name):
                # Server markup leaves the data rows empty; JS fills them from a
                # validated receipt only.
                html = self.page(name).content.decode()
                banner = html.split('data-capacity-banner', 1)[1].split("</section>", 1)[0]
                for field in ("used", "limit", "remaining"):
                    self.assertRegex(banner, r'data-capacity-field="%s"></dd>' % field)
                self.assertNotIn(">0<", banner)
                self.assertIn("未取得可靠统计", banner + self.page(name).content.decode())

    def test_pages_declare_the_dimensions_they_can_really_report(self):
        expectations = {
            "index": '"vouchers":"list"',
            "overview": '"vouchers":"detail"',
            "account-ledger": '"vouchers":"none"',
            "general-ledger": '"vouchers":"query"',
            "voucher-list": '"vouchers":"none"',
            "voucher-new": '"vouchers":"detail"',
        }
        for name, marker in expectations.items():
            with self.subTest(page=name):
                html = self.page(name).content.decode()
                service = re.search(r'data-capacity-service=\'(.*?)\'', html)
                self.assertIsNotNone(service)
                self.assertIn(marker, service.group(1))

    def test_capacity_module_is_served_before_the_page_script(self):
        html = self.page("account-ledger").content.decode()
        self.assertLess(html.index("window.AccountingCapacity"),
                        html.index("window.AccountingLedgerPage ="))

    def test_student_still_cannot_reach_the_workspace(self):
        self.client.force_login(self.student)
        self.assertEqual(self.page("index").status_code, 403)


class AttachmentStatusCopyTests(SimpleTestCase):
    def source(self):
        path = Path(__file__).resolve().parent / "templates/teaching/accounting_ui/voucher_documents.js"
        return path.read_text(encoding="utf-8")

    def test_pdf_states_are_reported_separately_from_rendering(self):
        source = self.source()
        # Request finished, handed to the viewer and actually painted must not
        # share one message, and the generic claim may only follow an image
        # decode (a real paint signal).
        self.assertIn("received: \"附件已取得", source)
        self.assertIn("handed:", source)
        self.assertIn("painted: \"附件已加载。\"", source)
        self.assertEqual(source.count('setStatus("painted")'), 1)
        painted = source.split('setStatus("painted")')[0]
        self.assertIn('type !== "application/pdf"', painted.rsplit("if (", 1)[-1])
        self.assertIn("navigator.pdfViewerEnabled === false", source)
        self.assertIn("重试", source)
        self.assertIn("download", source)
