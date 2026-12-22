"""I2 presentation tests: dynamic voucher list (P04) and draft editor (P03).

Both pages are shells. Every figure comes from the authorized voucher API, so
these tests pin the routes, the API contract each page declares, the
progressive-enhancement defaults, and the F06 pending-state copy. Interactive
behaviour (dirty tracking, conflict handling, retry) is covered by the Chrome
acceptance run in `UI-06-evidence/I2/`.
"""

from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .accounting_books import initialize_book
from .dynamic_vouchers import create_voucher
from .test_accounting_books import source_case, teacher
from .test_dynamic_vouchers import payload_for

ZERO_UUID = "00000000-0000-0000-0000-000000000000"


class VoucherWorkspaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("i2_owner")
        cls.other = teacher("i2_other")
        cls.student = get_user_model().objects.create_user("i2_student")
        cls.resource, cls.source = source_case(cls.owner, "I2-CHART")
        cls.book = initialize_book(cls.owner, cls.resource.pk, uuid4(),
                                   draft_revision=cls.resource.revision)
        cls.ready = create_voucher(
            cls.owner, cls.book.pk, uuid4(), payload_for(cls.source, number="JZ-001"), ready=True,
        )
        cls.draft = create_voucher(cls.owner, cls.book.pk, uuid4(), {
            "memo": "未完成草稿",
            "lines": [{"account": cls.source.accounts[0]["code"], "debit": "1"}],
        })

    def setUp(self):
        self.client.force_login(self.owner)
        self.list_page = reverse("accounting_ui:voucher-list", args=[self.book.pk])
        self.new_page = reverse("accounting_ui:voucher-new", args=[self.book.pk])
        self.edit_page = reverse("accounting_ui:voucher-edit", args=[self.book.pk, self.ready["id"]])
        self.overview = reverse("accounting_ui:overview", args=[self.book.pk])
        self.collection = reverse("books:vouchers", args=[self.book.pk])
        self.context_api = reverse("books:context", args=[self.book.pk])
        self.ready_api = reverse("books:voucher-detail", args=[self.book.pk, self.ready["id"]])
        self.draft_api = reverse("books:voucher-detail", args=[self.book.pk, self.draft["id"]])

    # ---------------------------------------------------------------- routing

    def test_voucher_pages_are_teacher_get_only(self):
        for url in (self.list_page, self.new_page, self.edit_page):
            self.assertEqual(self.client.get(url).status_code, 200)
            self.assertEqual(self.client.post(url).status_code, 405)
        self.client.force_login(self.student)
        for url in (self.list_page, self.new_page, self.edit_page):
            self.assertEqual(self.client.get(url).status_code, 403)
        self.client.logout()
        for url in (self.list_page, self.new_page):
            self.assertRedirects(self.client.get(url), f'{reverse("login")}?next={url}')

    def test_shell_renders_for_a_foreign_teacher_but_the_api_stays_authoritative(self):
        self.client.force_login(self.other)
        page = self.client.get(self.list_page)
        # The shell carries no data of its own, so it can render; the API decides.
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, '<tbody id="au-vrows"></tbody>')
        self.assertNotContains(page, "未完成草稿")
        self.assertEqual(self.client.get(self.collection).status_code, 404)
        self.assertEqual(self.client.get(self.ready_api).status_code, 404)
        self.assertEqual(self.client.get(self.context_api).status_code, 404)

    def test_voucher_pages_are_absent_from_book_management_and_initialization(self):
        self.assertNotContains(self.client.get(reverse("accounting_ui:index")), "凭证列表")
        init = reverse("accounting_ui:initialize", args=[self.resource.pk])
        self.assertNotContains(self.client.get(init), "凭证录入工作台")

    def test_navigation_links_voucher_pages_with_the_current_book(self):
        overview = self.client.get(self.overview)
        self.assertContains(overview, f'href="{self.list_page}"')
        self.assertContains(overview, f'href="{self.new_page}"')
        listing = self.client.get(self.list_page)
        self.assertContains(listing, 'aria-current="page">凭证列表')
        self.assertContains(listing, f'href="{self.overview}"')
        self.assertContains(listing, f'href="{self.new_page}"')
        editor = self.client.get(self.new_page)
        self.assertContains(editor, 'aria-current="page">凭证录入工作台')
        self.assertContains(editor, f'href="{self.list_page}"')

    # ---------------------------------------------------------------- list (P04)

    def test_list_shell_declares_the_existing_api_and_renders_no_rows(self):
        page = self.client.get(self.list_page)
        self.assertContains(page, f'data-book-id="{self.book.pk}"')
        self.assertContains(page, f'data-voucher-collection="{self.collection}"')
        self.assertContains(page, f'data-voucher-context="{self.context_api}"')
        self.assertContains(page, f'data-voucher-pattern="{reverse("books:voucher-detail", args=[self.book.pk, ZERO_UUID])}"')
        self.assertContains(page, f'data-editor-new="{self.new_page}"')
        self.assertContains(page, f'data-editor-pattern="{reverse("accounting_ui:voucher-edit", args=[self.book.pk, ZERO_UUID])}"')
        self.assertContains(page, '<tbody id="au-vrows"></tbody>')
        # No fabricated rows: every figure arrives from the API after boot.
        self.assertNotContains(page, "未完成草稿")
        self.assertIn("no-store", page["Cache-Control"])

    def test_list_filters_are_limited_to_status_and_exact_number(self):
        page = self.client.get(self.list_page)
        for status in ("", "draft", "ready"):
            self.assertContains(page, f'data-status="{status}"')
        self.assertContains(page, 'id="au-number" type="search" maxlength="30"')
        self.assertContains(page, "按创建时间倒序 · 仅支持状态与精确编号筛选")
        # No unsupported batch operations or premature ledger entry points.
        self.assertNotContains(page, "批量")
        self.assertNotContains(page, "/ledgers/")

    def test_list_api_supplies_every_displayed_column(self):
        payload = self.client.get(self.collection).json()
        # Ordering is the API's own: newest first, never re-sorted in the browser.
        self.assertEqual([item["number"] for item in payload["items"]], ["", "JZ-001"])
        newest, ready = payload["items"]
        self.assertEqual(newest["status"], "draft")
        self.assertEqual(newest["line_count"], 1)
        self.assertEqual((newest["debit_total"], newest["credit_total"]), ("1.00", "0.00"))
        self.assertEqual(ready["status"], "ready")
        self.assertEqual(ready["line_count"], 4)
        self.assertEqual((ready["debit_total"], ready["credit_total"]), ("0.30", "0.30"))
        self.assertEqual(ready["business_id"], self.source.transactions[0]["id"])
        self.assertEqual(ready["date"], "2026-12-10")
        for item in payload["items"]:
            self.assertIsInstance(item["revision"], int)
            self.assertIn("updated_at", item)
            self.assertIn("created_at", item)

    def test_only_the_two_supported_filters_reach_the_api(self):
        def numbers(suffix):
            return [item["number"] for item in self.client.get(self.collection + suffix).json()["items"]]

        self.assertEqual(numbers("?status=ready"), ["JZ-001"])
        self.assertEqual(numbers("?status=draft"), [""])
        self.assertEqual(numbers("?number=JZ-001"), ["JZ-001"])
        # The API compares the stored number exactly, so the page uppercases input.
        self.assertEqual(numbers("?number=jz-001"), [])
        self.assertEqual(numbers("?number=JZ-002"), [])
        self.assertEqual(self.client.get(self.collection + "?status=posted").status_code, 400)

    def test_pagination_is_server_side_and_matches_the_declared_page_size(self):
        page = self.client.get(self.list_page)
        self.assertContains(page, "const PAGE_SIZE = 20;")
        self.assertEqual(self.client.get(self.collection).json()["pagination"],
                         {"page": 1, "page_size": 20, "total": 2, "pages": 1})
        first = self.client.get(self.collection + "?page=1&page_size=1").json()
        self.assertEqual(first["pagination"], {"page": 1, "page_size": 1, "total": 2, "pages": 2})
        self.assertEqual([item["number"] for item in first["items"]], [""])
        beyond = self.client.get(self.collection + "?page=3&page_size=1").json()
        self.assertEqual(beyond["items"], [])
        self.assertEqual(self.client.get(self.collection + "?page_size=201").status_code, 400)

    # ---------------------------------------------------------------- editor (P03)

    def test_new_editor_shell_is_inert_until_real_context_arrives(self):
        page = self.client.get(self.new_page)
        self.assertContains(page, 'data-voucher-id=""')
        self.assertContains(page, f'data-voucher-context="{self.context_api}"')
        self.assertContains(page, '<tbody id="au-lines"></tbody>')
        self.assertContains(page, 'name="csrfmiddlewaretoken"')
        # Controls stay disabled until the API supplies a book period and accounts.
        self.assertContains(page, 'id="au-add" class="wb-button" type="button" disabled')
        self.assertContains(page, 'id="au-save" class="wb-button wb-button--primary" type="button" disabled')
        self.assertContains(page, '<option value="">未选择</option>')
        self.assertEqual(page.content.decode().count("<option"), 1)
        # No account, business or amount is baked into the shell.
        for account in self.source.accounts[:2]:
            self.assertNotContains(page, account["code"])
        self.assertNotContains(page, self.source.transactions[0]["id"])
        # The editor reuses the UI-05 integer-cent math for its hint only.
        self.assertContains(page, "window.VoucherMath")

    def test_editor_reuses_the_ui05_math_module_before_the_voucher_script(self):
        page = self.client.get(self.new_page).content.decode()
        self.assertIn("function summarize(rows, options = {})", page)
        self.assertEqual(page.count("window.VoucherMath = api;"), 1)
        # The shared module must be published before the page script reads it.
        self.assertLess(page.index("window.VoucherMath = api;"),
                        page.index("const math = window.VoucherMath;"))

    def test_editor_context_is_the_only_source_of_accounts_businesses_and_period(self):
        context = self.client.get(self.context_api).json()
        self.assertEqual(context["period_start"], "2026-12-01")
        self.assertEqual(context["period_end"], "2026-12-31")
        codes = [row["code"] for row in context["accounts"]]
        self.assertIn(self.source.accounts[0]["code"], codes)
        self.assertIn(self.source.accounts[1]["code"], codes)
        self.assertEqual([row["id"] for row in context["businesses"]], [self.source.transactions[0]["id"]])
        self.assertEqual([row["id"] for row in context["documents"]],
                         [self.source.source_documents[0]["id"]])

    def test_existing_voucher_editor_publishes_identity_and_readonly_status(self):
        page = self.client.get(self.edit_page)
        self.assertContains(page, f'data-voucher-id="{self.ready["id"]}"')
        detail = self.client.get(self.ready_api).json()
        self.assertEqual(detail["status"], "ready")
        self.assertEqual(detail["revision"], self.ready["revision"])
        self.assertEqual([line["position"] for line in detail["lines"]], [1, 2, 3, 4])
        self.assertEqual([line["account"] for line in detail["lines"]], [
            self.source.accounts[0]["code"], self.source.accounts[0]["code"],
            self.source.accounts[1]["code"], self.source.accounts[1]["code"],
        ])
        self.assertEqual([(line["debit"], line["credit"]) for line in detail["lines"]], [
            ("0.10", None), ("0.20", None), (None, "0.01"), (None, "0.29"),
        ])
        self.assertEqual(detail["document_ids"], [self.source.source_documents[0]["id"]])
        # A ready voucher is presented read-only: no add/remove affordances.
        self.assertContains(page, '[data-readonly="true"]')
        self.assertContains(page, 'readonly = source.status === "ready";')

    def test_draft_editor_reads_back_an_incomplete_voucher_unchanged(self):
        detail = self.client.get(self.draft_api).json()
        self.assertEqual(detail["status"], "draft")
        self.assertFalse(detail["number"])
        self.assertIsNone(detail["business_id"])
        self.assertEqual(detail["lines"], [{
            "position": 1, "account": self.source.accounts[0]["code"], "debit": "1.00", "credit": None,
        }])
        page = self.client.get(reverse("accounting_ui:voucher-edit", args=[self.book.pk, self.draft["id"]]))
        self.assertContains(page, f'data-voucher-id="{self.draft["id"]}"')
        self.assertNotContains(page, "未完成草稿")

    def test_draft_amount_without_account_is_normalized_but_cannot_become_ready(self):
        data = payload_for(self.source, number="R1-INCOMPLETE")
        data["lines"][0].update(account="", debit=".25")
        response = self.client.post(
            self.collection,
            {**data, "ready": False, "request_key": str(uuid4())},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201)
        draft = response.json()["voucher"]
        detail_url = reverse("books:voucher-detail", args=[self.book.pk, draft["id"]])
        self.assertEqual(self.client.get(detail_url).json()["lines"][0], {
            "position": 1, "account": "", "debit": "0.25", "credit": None,
        })

        response = self.client.patch(
            detail_url, {**data, "ready": True, "expected_revision": draft["revision"]},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("lines.0.account", response.json()["error"]["fields"])
        self.assertEqual(self.client.get(detail_url).json(), draft)

    # ---------------------------------------------------------------- F06 copy

    def test_initialize_pending_state_explains_the_cost_of_closing_the_tab(self):
        page = self.client.get(reverse("accounting_ui:initialize", args=[self.resource.pk]))
        self.assertContains(
            page,
            "关闭本标签页后将无法继续确认原初始化请求。请先到账套管理核对是否已经创建账套，避免重复创建。",
        )
        self.assertContains(page, 'id="au-pending-note" hidden')
        self.assertContains(page, 'byId("pending-note").hidden = !pending;')
        # The note appears only while a request is pending, on the initialize page.
        self.assertNotContains(self.client.get(reverse("accounting_ui:index")),
                               "关闭本标签页后将无法继续确认原初始化请求")

    def test_existing_book_match_notice_still_covers_the_first_page_only(self):
        page = self.client.get(reverse("accounting_ui:initialize", args=[self.resource.pk]))
        self.assertContains(page, "账套列表首页有与所选快照匹配的账套，可继续使用：")
        self.assertContains(page, "在账套列表首页未找到与所选快照匹配的账套。")
        self.assertContains(page, "初始化结果待确认")
