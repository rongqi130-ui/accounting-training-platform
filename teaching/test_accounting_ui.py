"""I1 presentation routing, authorized source preview and UI/API integration."""

from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .accounting_books import initialize_book
from .ledger_guards import SNAPSHOT_FIELDS
from .models import AccountingBook, Case, CaseAssessment, CaseContent, CaseResource
from .test_accounting_books import source_case, teacher


class AccountingWorkspaceTests(TestCase):
    def test_whole_book_ledger_pages_use_the_existing_authorized_read_routes(self):
        for page, api, title in [
            ("general-ledger", "general", "动态总账"),
            ("trial-balance", "trial_balance", "试算平衡表"),
        ]:
            with self.subTest(page=page):
                self.client.force_login(self.owner)
                url = reverse(f"accounting_ui:{page}", args=[self.book.pk])
                endpoint = reverse(f"ledgers:{api}", args=[self.book.pk])
                self.assertContains(self.client.get(reverse("accounting_ui:overview", args=[self.book.pk])),
                                    f'href="{url}"')
                response = self.client.get(url)
                self.assertContains(response, f'aria-current="page">{title}')
                self.assertContains(response, f'data-ledger-query="{endpoint}"')
                self.assertContains(response, 'id="au-book-ledger-result"')
                self.assertEqual(self.client.get(endpoint).status_code, 200)
                self.assertEqual(self.client.post(url).status_code, 405)
                self.client.logout()
                self.assertRedirects(self.client.get(url), f'{reverse("login")}?next={url}')
                self.assertEqual(self.client.get(endpoint).status_code, 401)
                self.client.force_login(self.student)
                self.assertEqual(self.client.get(url).status_code, 403)
                self.client.force_login(self.other)
                self.assertContains(self.client.get(url), 'id="au-book-ledger-result"')
                missing = reverse(f"ledgers:{api}", args=[uuid4()])
                self.assertEqual(self.client.get(endpoint).status_code, 404)
                self.assertEqual(self.client.get(endpoint).content, self.client.get(missing).content)

    def test_account_ledger_shell_reuses_the_authorized_context_and_existing_routes(self):
        url = reverse("accounting_ui:account-ledger", args=[self.book.pk])
        response = self.client.get(url)
        self.assertContains(response, '<tbody id="au-ledger-rows"></tbody>')
        self.assertContains(response, '<fieldset id="au-ledger-filters" disabled>')
        self.assertContains(response, 'aria-current="page">动态明细账')
        self.assertContains(response, f'data-ledger-query="{reverse("ledgers:account", args=[self.book.pk])}"')
        self.assertContains(response, f'data-voucher-context="{reverse("books:context", args=[self.book.pk])}"')
        overview = reverse("accounting_ui:overview", args=[self.book.pk])
        self.assertContains(self.client.get(overview), f'href="{url}"')
        self.assertEqual(self.client.post(url).status_code, 405)

    def test_account_ledger_shell_keeps_teacher_and_book_access_boundaries(self):
        url = reverse("accounting_ui:account-ledger", args=[self.book.pk])
        self.client.logout()
        self.assertRedirects(self.client.get(url), f'{reverse("login")}?next={url}')
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.other)
        self.assertContains(self.client.get(url), '<tbody id="au-ledger-rows"></tbody>')
        context = reverse("books:context", args=[self.book.pk])
        query = reverse("ledgers:account", args=[self.book.pk])
        self.assertEqual(self.client.get(context).status_code, 404)
        self.assertEqual(self.client.get(query, {"account_code": "1002"}).status_code, 404)

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("i1_owner")
        cls.other = teacher("i1_other")
        cls.student = get_user_model().objects.create_user("i1_student")
        cls.resource, source = source_case(cls.owner)
        ledger_source, _ = source_case(cls.owner, "I5-LEDGER")
        cls.book = initialize_book(cls.owner, ledger_source.pk, uuid4(), draft_revision=ledger_source.revision)
        cls.foreign, _ = source_case(cls.other)
        cls.builtin = CaseResource.objects.create(
            code="I1-BUILTIN", title="内置案例", status=CaseResource.Status.BUILTIN, mode=Case.Mode.INDIVIDUAL,
        )
        cls.version = Case.objects.create(resource=cls.resource, code="I1-FROZEN", version=2, title="正式案例",
                                          instructions="", mode=Case.Mode.INDIVIDUAL)
        metadata = {name: getattr(source, name) for name in SNAPSHOT_FIELDS}
        metadata["company"] = {**source.company, "name": "正式版本企业"}
        snapshot = CaseContent.objects.create(version=cls.version, **metadata)
        CaseAssessment.objects.create(content=snapshot, reference_answers=source.assessment.reference_answers)

    def setUp(self):
        self.client.force_login(self.owner)
        self.index = reverse("accounting_ui:index")
        self.init = reverse("accounting_ui:initialize", args=[self.resource.pk])
        self.source = reverse("resources:detail", args=[self.resource.pk])
        self.api = reverse("books:collection")

    def test_navigation_uses_teacher_routes_and_leaves_student_dashboard_intact(self):
        for url in [reverse("dashboard"), reverse("resources:index")]:
            self.assertContains(self.client.get(url), f'href="{self.index}"')
        self.assertContains(self.client.get(self.source), f'href="{self.init}"')
        self.client.force_login(self.student)
        self.assertNotContains(self.client.get(reverse("dashboard")), self.index)
        self.assertEqual(self.client.get(self.index).status_code, 403)
        self.assertEqual(self.client.get(self.init).status_code, 403)
        self.client.logout()
        self.assertRedirects(self.client.get(self.index), f'{reverse("login")}?next={self.index}')

    def test_list_shell_uses_existing_api_and_has_no_future_feature_links(self):
        response = self.client.get(self.index)
        self.assertContains(response, f'data-collection="{self.api}"')
        self.assertContains(response, 'aria-current="page">账套管理')
        self.assertContains(response, "筛选本页案例标题")
        self.assertNotContains(response, 'href="/ledgers/')
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(self.client.post(self.index).status_code, 405)

    def test_initialization_preview_publishes_only_authorized_snapshots(self):
        response = self.client.get(self.init)
        self.assertEqual(response.status_code, 200)
        options = response.context["source_options"]
        self.assertEqual([(row["field"], row["value"], row["company"]) for row in options], [
            ("draft_revision", "4", "模拟企业"),
            ("version_id", str(self.version.pk), "正式版本企业"),
        ])
        self.assertEqual(options[0]["period"], "2026-12-01 至 2026-12-31")
        self.assertNotContains(response, "私有解析")
        for resource in (self.foreign, self.builtin):
            self.assertEqual(self.client.get(reverse("accounting_ui:initialize", args=[resource.pk])).status_code, 404)
        builtin_init = reverse("accounting_ui:initialize", args=[self.builtin.pk])
        self.assertNotContains(self.client.get(reverse("resources:detail", args=[self.builtin.pk])), builtin_init)

    def test_missing_snapshot_and_archived_source_are_not_new_creation_choices(self):
        missing = CaseResource.objects.create(
            creator=self.owner, code="EMPTY", title="空案例", mode=Case.Mode.INDIVIDUAL,
        )
        response = self.client.get(reverse("accounting_ui:initialize", args=[missing.pk]))
        self.assertEqual(response.context["source_options"], [])
        self.resource.status = CaseResource.Status.ARCHIVED
        self.resource.save(update_fields=["status"])
        self.assertNotContains(self.client.get(self.source), self.init)
        # Keep the confirmation page reachable for a pending same-key replay.
        self.assertEqual(self.client.get(self.init).context["source_options"], [])

    def test_invalid_preview_period_and_long_company_are_bounded(self):
        self.resource.draft_content.company = {
            "name": "某" * 180, "period_start": "2026-12-01extra", "period_end": "2026-12-31",
        }
        self.resource.draft_content.save(update_fields=["company"])
        draft = self.client.get(self.init).context["source_options"][0]
        self.assertEqual(len(draft["company"]), 120)
        self.assertEqual(draft["period"], "")

    def test_book_overview_reads_authorized_api_with_existing_version_contract(self):
        body = {"resource_id": self.resource.pk, "version_id": self.version.pk, "request_key": str(uuid4())}
        creation = self.client.post(self.api, body, content_type="application/json")
        self.assertEqual(creation.status_code, 201, creation.content)
        book_id = creation.json()["book"]["id"]
        replay = self.client.post(self.api, body, content_type="application/json")
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json()["book"]["id"], book_id)
        self.assertEqual(AccountingBook.objects.filter(resource=self.resource).count(), 1)
        overview = reverse("accounting_ui:overview", args=[book_id])
        api_detail = reverse("books:detail", args=[book_id])
        self.assertContains(self.client.get(overview), f'data-detail="{api_detail}"')
        self.assertEqual(self.client.get(api_detail).json()["company"]["name"], "正式版本企业")
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get(overview), "正式版本企业")
        self.assertEqual(self.client.get(api_detail).status_code, 404)
        self.assertEqual(self.client.get(self.api).json()["items"], [])
