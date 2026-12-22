"""Exercise the W2 product routes and their real SQLite and MySQL storage predicates."""
from concurrent.futures import ThreadPoolExecutor
import json
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import OperationalError, connection, connections, transaction
from django.test import Client, TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from . import accounting_books as books
from . import book_views
from .attachment_test_data import PDF
from .ledger_api import LOAD_SQL, PROBE_SQL, _snapshot_sql
from .ledger_guards import MAX_ACCOUNTS_STORAGE_BYTES, MAX_SNAPSHOT_STORAGE_BYTES, SNAPSHOT_FIELDS
from .models import AccountingBook, Case, CaseAssessment, CaseContent, CaseDocumentAttachment, CaseResource, DynamicVoucher
from .services import TEACHER_GROUP
from .test_accounting_books import source_case, teacher
from .test_dynamic_vouchers import payload_for
from .dynamic_vouchers import create_voucher


def post(client, payload):
    return client.post(reverse("books:collection"), payload, content_type="application/json")


def update_storage(snapshot_id, *, company=None, accounts=None):
    for field, value in (("company", company), ("accounts", accounts)):
        if value is not None:
            with connection.cursor() as cursor:
                cursor.execute(f"UPDATE teaching_casecontent SET {field}=%s WHERE id=%s",
                               [value, snapshot_id])


def stored_lengths(pk):
    # Independent byte check before exercising the HTTP guards.
    expressions = [f"OCTET_LENGTH({field})" if connection.vendor == "mysql"
                   else f"length(CAST({field} AS BLOB))" for field in SNAPSHOT_FIELDS]
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {', '.join(expressions)} FROM teaching_casecontent WHERE id=%s", [pk])
        return dict(zip(SNAPSHOT_FIELDS, cursor.fetchone()))


def set_storage_size(snapshot, field, target):
    # JSON columns strip trailing whitespace. Keep the filler inside a string
    # in an unprojected metadata field, measuring the backend's own formatting.
    value = json.loads(json.dumps(getattr(snapshot, field)))
    row = value[0] if field == "accounts" else value
    row["storage_probe"] = ""
    update_storage(snapshot.pk, **{field: json.dumps(value)})
    missing = target - stored_lengths(snapshot.pk)[field]
    if missing < 0:
        raise AssertionError("Fixture already exceeds requested size")
    row["storage_probe"] = "x" * missing
    update_storage(snapshot.pk, **{field: json.dumps(value)})
    actual = stored_lengths(snapshot.pk)[field]
    if actual != target:
        raise AssertionError(f"{field}: expected {target} stored bytes, got {actual}")


def set_total_size(snapshot, target):
    sizes = stored_lengths(snapshot.pk)
    set_storage_size(snapshot, "company", target - sum(sizes.values()) + sizes["company"])


class TeacherBookHTTPTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("owner")
        cls.other = teacher("other")
        cls.student = get_user_model().objects.create_user("student", is_staff=True)
        cls.resource, cls.source = source_case(cls.owner, "HTTP-BOOK")
        cls.foreign, _ = source_case(cls.other, "FOREIGN")

    def setUp(self):
        self.client.force_login(self.owner)
        self.collection = reverse("books:collection")
        self.payload = {"resource_id": self.resource.pk, "draft_revision": 4,
                        "request_key": str(uuid4())}

    def create(self):
        response = post(self.client, self.payload)
        self.assertEqual(response.status_code, 201, response.content)
        return AccountingBook.objects.get(pk=response.json()["book"]["id"])

    def detail(self, book):
        return self.client.get(reverse("books:detail", args=[book.pk]))

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.content)
        self.assertEqual(response.json()["error"]["code"], code)
        self.assertEqual(response["Content-Type"], "application/json; charset=utf-8")
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertIn("Cookie", response["Vary"])

    def assert_mysql_rejects_json(self, snapshot, field, raw):
        with self.assertRaises(OperationalError) as rejected, transaction.atomic():
            with connection.cursor() as cursor:
                column = connection.ops.quote_name(field)
                cursor.execute(f"UPDATE teaching_casecontent SET {column}=%s WHERE id=%s", [raw, snapshot.pk])
        self.assertEqual(rejected.exception.args[0], 3140)
        self.assertEqual(getattr(CaseContent.objects.get(pk=snapshot.pk), field), getattr(snapshot, field))
        self.assertEqual(self.detail(snapshot.book).status_code, 200)
        replay = post(self.client, self.payload)
        self.assertEqual(replay.status_code, 200)
        self.assertTrue(replay.json()["replayed"])

    def test_lifecycle_and_copy_integrity(self):
        book = self.create()
        replay = post(self.client, self.payload)
        self.assertEqual(replay.status_code, 200)
        self.assertTrue(replay.json()["replayed"])
        self.assertEqual(replay.json()["book"]["id"], str(book.pk))
        self.assertEqual(replay.json()["book"]["period"], {"start": "2026-12-01", "end": "2026-12-31"})
        snapshot = book.content_snapshot
        self.assertEqual(snapshot.draft_id, None)
        self.assertEqual(snapshot.accounts, self.source.accounts)
        self.assertEqual(snapshot.transactions, self.source.transactions)
        self.assertEqual(snapshot.assessment.reference_answers, self.source.assessment.reference_answers)
        self.assertEqual(snapshot.assessment.scoring_rules["scope"], {"book": str(book.pk)})
        self.assertEqual(bytes(snapshot.document_attachments.get().data), PDF)
        self.assertEqual(self.source.assessment.scoring_rules["scope"], {"draft": self.resource.pk})
        DynamicVoucher.objects.create(book=book, request_key=uuid4())
        create_voucher(self.owner, book.pk, uuid4(), payload_for(self.source), ready=True)
        detail = self.detail(book).json()
        self.assertEqual(set(detail), {"id", "resource_id", "title", "status", "period",
                                       "company", "accounts", "opening_balances", "counts", "created_at"})
        self.assertEqual(detail["counts"], {"accounts": 2, "businesses": 1, "documents": 1,
                                            "vouchers": {"draft": 1, "ready": 1}})
        self.assertEqual(detail["opening_balances"][0]["debit"], "5000.00")
        self.assertEqual(self.client.get(self.collection).json()["items"][0]["voucher_counts"],
                         {"draft": 1, "ready": 1})
        self.assertNotIn("request_key", detail)
        second = post(self.client, {**self.payload, "request_key": str(uuid4())})
        self.assertEqual(second.status_code, 201)
        self.assertFalse(second.json()["replayed"])

    def test_draft_zero_and_concrete_version(self):
        CaseResource.objects.filter(pk=self.resource.pk).update(revision=0)
        self.assertEqual(post(self.client, {**self.payload, "draft_revision": 0}).status_code, 201)
        case = Case.objects.create(resource=self.resource, code="W2-VERSION", title="Fixed",
                                   instructions="", mode=Case.Mode.INDIVIDUAL)
        content = CaseContent.objects.create(**{field: getattr(self.source, field) for field in SNAPSHOT_FIELDS},
                                             version=case)
        CaseAssessment.objects.create(content=content, reference_answers=self.source.assessment.reference_answers)
        version_request = {"resource_id": self.resource.pk, "version_id": case.pk,
                           "request_key": str(uuid4())}
        response = post(self.client, version_request)
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(AccountingBook.objects.get(pk=response.json()["book"]["id"]).source_version, case)
        CaseResource.objects.filter(pk=self.resource.pk).update(status=CaseResource.Status.ARCHIVED)
        self.assertEqual(post(self.client, version_request).status_code, 200)
        self.assert_error(post(self.client, {**version_request, "request_key": str(uuid4())}),
                          409, "book_source_changed")

    def test_request_schema_rejects_types_ranges_and_unknown_keys(self):
        for field, value in (("resource_id", True), ("resource_id", 2**64), ("resource_id", 0),
                             ("draft_revision", -1), ("draft_revision", None),
                             ("draft_revision", "4"), ("draft_revision", 4.0),
                             ("draft_revision", 2**64), ("request_key", "not uuid"), ("teacher_id", 1)):
            with self.subTest(field=field, value=value):
                self.assert_error(post(self.client, {**self.payload, field: value}), 400, "field_invalid")
        for payload in ({**self.payload, "version_id": 1},
                        {k: v for k, v in self.payload.items() if k != "draft_revision"},
                        {"resource_id": self.resource.pk, "request_key": self.payload["request_key"],
                         "version_id": 2**64}):
            self.assert_error(post(self.client, payload), 400, "field_invalid")
        self.assertFalse(AccountingBook.objects.exists())

    def test_source_conflicts_and_archived_draft_replay(self):
        book = self.create()
        other, _ = source_case(self.owner, "SECOND-SOURCE")
        self.assert_error(post(self.client, {**self.payload, "resource_id": other.pk}),
                          409, "book_request_conflict")
        CaseResource.objects.filter(pk=self.resource.pk).update(status="archived")
        self.assert_error(post(self.client, {**self.payload, "request_key": str(uuid4())}),
                          409, "book_source_changed")
        replay = post(self.client, self.payload)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json()["book"]["id"], str(book.pk))

    def test_unknown_and_unauthorized_source_are_identical(self):
        unknown = post(self.client, {**self.payload, "resource_id": 999999})
        with CaptureQueriesContext(connection) as queries:
            forbidden = post(self.client, {**self.payload, "resource_id": self.foreign.pk})
        self.assert_error(unknown, 404, "resource_not_found")
        self.assertEqual(unknown.content, forbidden.content)
        self.assertEqual(dict(unknown.headers), dict(forbidden.headers))
        self.assertFalse(any("teaching_casecontent" in row["sql"] for row in queries))
        self.assertFalse(AccountingBook.objects.exists())

    def test_detail_never_reads_other_nonready_or_inconsistent_ownership(self):
        book = self.create()
        urls = [reverse("books:detail", args=[uuid4()])]
        foreign = books.initialize_book(self.other, self.foreign.pk, uuid4(), draft_revision=4)
        urls.append(reverse("books:detail", args=[foreign.pk]))
        foreign.content_snapshot.accounts = ["x" * MAX_ACCOUNTS_STORAGE_BYTES]
        foreign.content_snapshot.save(update_fields=["accounts"])
        mismatch = AccountingBook.objects.create(resource=self.foreign, source_revision=4,
                                                 created_by=self.owner, request_key=uuid4())
        urls.append(reverse("books:detail", args=[mismatch.pk]))
        AccountingBook.objects.filter(pk=book.pk).update(status="unready")
        urls.append(reverse("books:detail", args=[book.pk]))
        with CaptureQueriesContext(connection) as queries:
            results = [self.client.get(url) for url in urls]
        self.assertFalse(any("teaching_casecontent" in row["sql"] for row in queries))
        for response in results:
            self.assert_error(response, 404, "book_not_found")
            self.assertEqual(response.content, results[0].content)
            self.assertEqual(dict(response.headers), dict(results[0].headers))
        self.assertEqual(self.client.get(self.collection).json()["items"], [])
        self.client.force_login(self.other)
        self.assert_error(self.client.get(urls[2]), 404, "book_not_found")
        self.assertNotIn(str(mismatch.pk),
                         [item["id"] for item in self.client.get(self.collection).json()["items"]])

    def test_identity_method_csrf_and_stale_session(self):
        book = self.create()
        urls = (self.collection, reverse("books:detail", args=[book.pk]))
        for url, allow in zip(urls, ("GET, POST", "GET")):
            for method in ("head", "options"):
                response = getattr(self.client, method)(url)
                self.assertEqual((response.status_code, response["Allow"]), (405, allow))
                if method == "head":
                    self.assertEqual(response.content, b"")
            self.assert_error(Client().get(url), 401, "not_authenticated")
        self.assert_error(post(Client(), self.payload), 401, "not_authenticated")
        for user in (self.student, self.other):
            self.client.force_login(user)
            self.assert_error(post(self.client, {**self.payload, "request_key": str(uuid4())}),
                              403 if user == self.student else 404,
                              "not_teacher" if user == self.student else "resource_not_found")
        self.client.force_login(self.owner)
        self.owner.groups.filter(name=TEACHER_GROUP).first().user_set.remove(self.owner)
        self.assert_error(self.client.get(self.collection), 403, "not_teacher")
        self.owner.is_active = False
        self.owner.save(update_fields=["is_active"])
        self.assert_error(self.client.get(self.collection), 401, "not_authenticated")
        self.assertEqual(Client(enforce_csrf_checks=True).post(self.collection, "{}", content_type="application/json").status_code, 403)
        self.assertEqual(AccountingBook.objects.count(), 1)

    def test_pagination_and_query_byte_boundaries(self):
        empty = self.client.get(self.collection).json()
        self.assertEqual(empty["pagination"], {"page": 1, "page_size": 20, "total": 0, "pages": 0})
        for size in (4095, 4096, 4097):
            response = self.client.get(self.collection + "?x=" + "x" * (size - 2))
            self.assertEqual(response.status_code, 200 if size <= 4096 else 400)
        for query in ("page=1&page=2", "page=1&%70age=2", "page=" + "1" * 257,
                      "page=2147483648", "page_size=101", "page_size=0"):
            self.assert_error(self.client.get(self.collection + "?" + query), 400, "invalid_parameters")
        self.assertEqual(self.client.get(self.collection + "?page=2147483647").json()["items"], [])

    def test_pagination_query_count_and_stable_sort(self):
        rows = [AccountingBook(resource=self.resource, source_revision=4, created_by=self.owner,
                               request_key=uuid4()) for _ in range(100)]
        AccountingBook.objects.bulk_create(rows)
        AccountingBook.objects.update(created_at=rows[0].created_at)
        expected = sorted(str(row.pk) for row in rows)
        totals = []
        for size in (1, 20, 100):
            with CaptureQueriesContext(connection) as captured:
                response = self.client.get(self.collection, {"page_size": size})
            self.assertEqual(response.status_code, 200)
            self.assertEqual([row["id"] for row in response.json()["items"]], expected[:size])
            totals.append(len(captured))
        self.assertEqual(totals, [totals[0]] * 3)
        response = self.client.get(self.collection, {"page": 6, "page_size": 20})
        self.assertEqual(response.json()["items"], [])
        last = self.client.get(self.collection, {"page": 5, "page_size": 20}).json()
        self.assertEqual(last["pagination"], {"page": 5, "page_size": 20, "total": 100, "pages": 5})
        self.assertEqual([item["id"] for item in last["items"]], expected[-20:])

    def test_oversized_snapshot_is_listed_but_detail_refuses_and_replay_succeeds(self):
        book = self.create()
        snapshot = book.content_snapshot
        set_storage_size(snapshot, "accounts", MAX_ACCOUNTS_STORAGE_BYTES + 1)
        self.assert_error(self.detail(book), 422, "snapshot_capacity_exceeded")
        self.assertIsNone(self.client.get(self.collection).json()["items"][0]["period"])
        replay = post(self.client, self.payload)
        self.assertEqual(replay.status_code, 200)
        self.assertTrue(replay.json()["replayed"])
        self.assertIsNone(replay.json()["book"]["period"])
        self.assertEqual(replay.json()["book"]["id"], str(book.pk))

    def test_replay_uses_detail_validation_for_damaged_snapshots(self):
        book = self.create()
        snapshot = book.content_snapshot
        cases = {
            "period": ("company", {**snapshot.company, "period_start": "2026-02-30"}),
            "chart": ("accounts", {"unexpected": "shape"}),
            "company_field": ("company", {**snapshot.company, "name": ["unexpected"]}),
            "businesses": ("transactions", ["unexpected"]),
            "documents": ("source_documents", {"unexpected": True}),
        }
        for name, (field, damage) in cases.items():
            with self.subTest(name=name):
                CaseContent.objects.filter(pk=snapshot.pk).update(**{field: damage})
                self.assert_error(self.detail(book), 500, "internal_error")
                with CaptureQueriesContext(connection) as captured:
                    response = post(self.client, self.payload)
                self.assert_error(response, 500, "internal_error")
                self.assertEqual(sum(q["sql"].startswith("SELECT") and 'teaching_casecontent' in q["sql"]
                                     for q in captured), 2)
                writes = [q["sql"] for q in captured if q["sql"].startswith(("INSERT ", "DELETE ", "UPDATE "))]
                self.assertEqual(len(writes), 1)
                quote = connection.ops.quote_name
                self.assertTrue(writes[0].startswith(f'UPDATE {quote("teaching_caseresource")} SET {quote("revision")} ='))
                self.assertEqual(getattr(CaseContent.objects.get(pk=snapshot.pk), field), damage)
                CaseContent.objects.filter(pk=snapshot.pk).update(**{field: getattr(snapshot, field)})

    def test_replay_rejects_missing_snapshot_without_recreating_it(self):
        book = self.create()
        snapshot = book.content_snapshot
        snapshot.document_attachments.all().delete()
        CaseAssessment.objects.filter(content=snapshot).delete()
        snapshot.delete()
        self.assert_error(self.detail(book), 500, "internal_error")
        self.assert_error(post(self.client, self.payload), 500, "internal_error")
        self.assertEqual(AccountingBook.objects.get().pk, book.pk)
        self.assertFalse(CaseContent.objects.filter(book=book).exists())

    def test_replay_storage_exceptions_do_not_load_oversized_body(self):
        book = self.create()
        snapshot = book.content_snapshot
        for field in ("accounts", "company"):
            with self.subTest(field=field):
                if field == "accounts":
                    set_storage_size(snapshot, field, MAX_ACCOUNTS_STORAGE_BYTES + 1)
                else:
                    set_total_size(snapshot, MAX_SNAPSHOT_STORAGE_BYTES + 1)
                with CaptureQueriesContext(connection) as captured:
                    response = post(self.client, self.payload)
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(response.json()["book"]["id"], str(book.pk))
                self.assertIsNone(response.json()["book"]["period"])
                self.assertTrue(response.json()["replayed"])
                reads = [q["sql"] for q in captured if "teaching_casecontent" in q["sql"]]
                self.assertEqual(len(reads), 1)
                self.assertIn("OCTET_LENGTH(" if connection.vendor == "mysql" else "length(CAST", reads[0])
                update_storage(snapshot.pk, **{field: json.dumps(getattr(snapshot, field))})

    def test_replay_does_not_read_damaged_snapshot_for_unowned_source(self):
        book = self.create()
        CaseContent.objects.filter(book=book).update(accounts={"damaged": True})
        foreign_client = Client()
        foreign_client.force_login(self.other)
        with CaptureQueriesContext(connection) as captured:
            response = post(foreign_client, self.payload)
        self.assert_error(response, 404, "resource_not_found")
        self.assertFalse(any("teaching_casecontent" in q["sql"] for q in captured))
        CaseResource.objects.filter(pk=self.resource.pk).update(creator=self.other)
        with CaptureQueriesContext(connection) as captured:
            response = post(self.client, self.payload)
        self.assert_error(response, 404, "resource_not_found")
        self.assertFalse(any("teaching_casecontent" in q["sql"] for q in captured))

    def test_replay_db_error_is_safe_failure(self):
        self.create()
        with patch("teaching.ledger_api.read_snapshot_guarded", side_effect=OperationalError("private SQL")):
            response = post(self.client, self.payload)
        self.assert_error(response, 500, "internal_error")
        self.assertNotIn(b"private SQL", response.content)

    def test_book_reads_distinguish_serialization_budget_from_actual_storage(self):
        book = self.create()
        snapshot = book.content_snapshot
        multibyte = "汉" * 800_000
        valid_accounts = [{**snapshot.accounts[0], "legacy_note": multibyte}, *snapshot.accounts[1:]]
        cases = (
            ("valid chart", "accounts", valid_accounts, "snapshot_accounts", 422),
            ("invalid chart", "accounts", {"legacy_note": multibyte}, "snapshot_accounts", 500),
            ("invalid account code", "accounts", [{**valid_accounts[0], "code": "invalid code"}],
             "snapshot_accounts", 500),
            ("valid company", "company", {**snapshot.company, "background": "汉" * 1_500_000},
             "snapshot_total", 422),
            ("invalid company", "company", {**snapshot.company, "industry": ["汉" * 1_500_000]},
             "snapshot_total", 500),
            ("invalid nested encoding", "accounts",
             [{**valid_accounts[0], "legacy_metadata": {chr(0xD800): "private"}}, *valid_accounts[1:]],
             "snapshot_accounts", 500),
        )
        for name, field, value, scope, detail_status in cases:
            with self.subTest(name=name):
                raw = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
                raw = raw.encode("utf-8", errors="backslashreplace").decode("utf-8")
                actual = len(raw.encode("utf-8"))
                other_bytes = sum(len(json.dumps(getattr(snapshot, f)).encode("utf-8"))
                                  for f in SNAPSHOT_FIELDS if f != field)
                limit = MAX_ACCOUNTS_STORAGE_BYTES if field == "accounts" else MAX_SNAPSHOT_STORAGE_BYTES
                self.assertLess(actual + (other_bytes if field == "company" else 0), limit)
                self.assertGreater(len(json.dumps(value).encode("utf-8")), limit)
                if name == "invalid nested encoding" and connection.vendor == "mysql":
                    self.assert_mysql_rejects_json(snapshot, field, raw)
                    continue
                update_storage(snapshot.pk, **{field: raw})
                sizes = stored_lengths(snapshot.pk)
                self.assertLess(sizes["accounts"], MAX_ACCOUNTS_STORAGE_BYTES)
                self.assertLess(sum(sizes.values()), MAX_SNAPSHOT_STORAGE_BYTES)
                with CaptureQueriesContext(connection) as captured:
                    response = post(self.client, self.payload)
                reads = [q["sql"] for q in captured if q["sql"].startswith("SELECT")
                         and "teaching_casecontent" in q["sql"]]
                detail = self.detail(book)
                stored = getattr(CaseContent.objects.get(pk=snapshot.pk), field)
                update_storage(snapshot.pk, **{field: json.dumps(getattr(snapshot, field))})
                self.assert_error(response, 500, "internal_error")
                if detail_status == 422:
                    self.assert_error(detail, 422, "snapshot_capacity_exceeded")
                    self.assertEqual(detail.json()["error"]["params"]["scope"], scope)
                else:
                    self.assert_error(detail, 500, "internal_error")
                    self.assertEqual(response.content, detail.content)
                self.assertEqual(len(reads), 2)
                self.assertTrue(reads[0].startswith(_snapshot_sql("SELECT id, length(CAST(company AS BLOB))")))
                self.assertIn("WHERE id =", reads[1])
                self.assertIn(_snapshot_sql('AND length(CAST(accounts AS BLOB)) <= 4194304'), reads[1])
                self.assertTrue(reads[1].endswith("<= 8388608"))
                self.assertEqual(stored, value)

    def test_both_book_reads_reject_unpaired_surrogates_in_decoded_keys_and_values(self):
        book = self.create()
        snapshot = book.content_snapshot
        high, low = chr(0xD800), chr(0xDC00)
        cases = (
            ("company", {**snapshot.company, "name": high}),
            ("company", {**snapshot.company, "period_start": low}),
            ("company", {**snapshot.company, "legacy": {low: ["valid"]}}),
            ("accounts", [{**snapshot.accounts[0], "name": low}, *snapshot.accounts[1:]]),
            ("opening_balances", [{**snapshot.opening_balances[0], "legacy": low},
                                  *snapshot.opening_balances[1:]]),
            ("transactions", [{**snapshot.transactions[0], "legacy": {"tags": [{"name": high}]}}]),
            ("source_documents", [{**snapshot.source_documents[0], "legacy": [{low: "private"}]}]),
        )
        for field, value in cases:
            with self.subTest(field=field, value=value):
                if connection.vendor == "mysql" and r"\ud800" in json.dumps(value):
                    self.assert_mysql_rejects_json(snapshot, field, json.dumps(value))
                    continue
                CaseContent.objects.filter(pk=snapshot.pk).update(**{field: value})
                response, detail = post(self.client, self.payload), self.detail(book)
                self.assert_error(detail, 500, "internal_error")
                self.assert_error(response, 500, "internal_error")
                self.assertEqual(response.content, detail.content)
                self.assertIsNone(response.json()["error"]["params"])
                if connection.vendor == "mysql":
                    # The server accepts an orphan low surrogate but emits invalid UTF-8.
                    with connection.cursor() as cursor:
                        column = connection.ops.quote_name(field)
                        cursor.execute(f"SELECT CAST({column} AS BINARY) FROM teaching_casecontent WHERE id=%s",
                                       [snapshot.pk])
                        self.assertEqual(json.loads(cursor.fetchone()[0].decode("utf-8", "surrogatepass")), value)
                else:
                    self.assertEqual(getattr(CaseContent.objects.get(pk=snapshot.pk), field), value)
                CaseContent.objects.filter(pk=snapshot.pk).update(**{field: getattr(snapshot, field)})
                self.assertEqual(self.detail(book).status_code, 200)

    def test_both_book_reads_accept_multibyte_text_and_decoded_surrogate_pairs(self):
        book = self.create()
        snapshot = book.content_snapshot
        company = {**snapshot.company, "name": "会計・café・😀",
                   "legacy": {"🧾": ["valid 😃", "合併"]}}
        raw = json.dumps(company, ensure_ascii=False).replace("😀", r"\ud83d\ude00").replace("🧾", r"\ud83e\uddfe")
        update_storage(snapshot.pk, company=raw)
        response, detail = post(self.client, self.payload), self.detail(book)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["replayed"])
        self.assertEqual(response.json()["book"]["id"], str(book.pk))
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["company"]["name"], company["name"])
        self.assertEqual(response.json()["book"]["period"], detail.json()["period"])
        self.assertEqual(CaseContent.objects.get(pk=snapshot.pk).company, company)

    def test_generic_capacity_code_cannot_enable_storage_compatibility(self):
        self.create()
        error = ValidationError({"book": ValidationError(
            "private", code="ledger_capacity_exceeded",
            params={"scope": "snapshot_accounts", "limit": MAX_ACCOUNTS_STORAGE_BYTES,
                    "actual": MAX_ACCOUNTS_STORAGE_BYTES + 1},
        )})
        with patch("teaching.ledger_api.read_snapshot_guarded", side_effect=error):
            self.assert_error(post(self.client, self.payload), 500, "internal_error")

    def test_stored_exact_limits_and_one_byte_over(self):
        book = self.create()
        snapshot = book.content_snapshot
        # ASCII isolates stored-size checks from the separate ensure_ascii
        # serialization budget, which expands non-ASCII text on MySQL.
        values = {field: json.loads(json.dumps(getattr(snapshot, field), ensure_ascii=False)
                                    .encode("ascii", "replace")) for field in SNAPSHOT_FIELDS}
        CaseContent.objects.filter(pk=snapshot.pk).update(**values)
        snapshot.refresh_from_db()
        for delta in (-1, 0, 1):
            with self.subTest(delta=delta, scope="accounts"):
                set_storage_size(snapshot, "accounts", MAX_ACCOUNTS_STORAGE_BYTES + delta)
                response = self.detail(book)
                if delta <= 0:
                    self.assertEqual(response.status_code, 200, response.content)
                else:
                    self.assert_error(response, 422, "snapshot_capacity_exceeded")
                    self.assertEqual(response.json()["error"]["params"]["scope"], "snapshot_accounts")
        set_storage_size(snapshot, "accounts", MAX_ACCOUNTS_STORAGE_BYTES)
        for delta in (-1, 0, 1):
            with self.subTest(delta=delta, scope="total"):
                set_total_size(snapshot, MAX_SNAPSHOT_STORAGE_BYTES + delta)
                self.assertEqual(sum(stored_lengths(snapshot.pk).values()), MAX_SNAPSHOT_STORAGE_BYTES + delta)
                response = self.detail(book)
                if delta <= 0:
                    self.assertEqual(response.status_code, 200, response.content)
                else:
                    self.assert_error(response, 422, "snapshot_capacity_exceeded")
                    self.assertEqual(response.json()["error"]["params"]["scope"], "snapshot_total")

    def test_historical_damage_returns_fixed_500(self):
        book = self.create()
        for attr, value in (("accounts", [{"name": "\ud800"}]), ("company", ["private"]),
                            ("source_documents", {"private": "name"})):
            with self.subTest(attr=attr):
                snapshot = CaseContent.objects.get(book=book)
                if attr == "accounts" and connection.vendor == "mysql":
                    self.assert_mysql_rejects_json(snapshot, attr, json.dumps(value))
                    continue
                original = getattr(snapshot, attr)
                CaseContent.objects.filter(pk=snapshot.pk).update(**{attr: value})
                self.assert_error(self.detail(book), 500, "internal_error")
                CaseContent.objects.filter(pk=snapshot.pk).update(**{attr: original})
        snapshot = book.content_snapshot
        if connection.vendor == "mysql":
            self.assert_mysql_rejects_json(snapshot, "company", "{malformed")
        else:
            with connection.cursor() as cursor:
                cursor.execute("PRAGMA ignore_check_constraints = ON")
                try:
                    update_storage(snapshot.pk, company="{malformed")
                    self.assertIsNone(self.client.get(self.collection).json()["items"][0]["period"])
                    self.assert_error(self.detail(book), 500, "internal_error")
                finally:
                    update_storage(snapshot.pk, company=json.dumps(snapshot.company))
                    cursor.execute("PRAGMA ignore_check_constraints = OFF")
        snapshot.document_attachments.all().delete()
        CaseAssessment.objects.filter(content=snapshot).delete()
        snapshot.delete()
        self.assert_error(self.detail(book), 500, "internal_error")
        self.assertIsNone(self.client.get(self.collection).json()["items"][0]["period"])

    def test_chart_count_name_and_depth_are_separate_from_storage_limits(self):
        book = self.create()
        snapshot = book.content_snapshot
        base = snapshot.accounts
        added = [{"code": f"X{i}", "name": "辅助", "kind": "asset", "normal_side": "debit"}
                 for i in range(1999)]
        chart = [dict(base[0], name="😀" * 120), base[1], *added[:1998]]
        CaseContent.objects.filter(pk=snapshot.pk).update(accounts=chart)
        self.assertEqual(self.detail(book).status_code, 200)
        CaseContent.objects.filter(pk=snapshot.pk).update(accounts=[*chart, added[-1]])
        self.assert_error(self.detail(book), 422, "snapshot_capacity_exceeded")
        self.assert_error(post(self.client, self.payload), 500, "internal_error")
        chart[0]["name"] += "😀"
        CaseContent.objects.filter(pk=snapshot.pk).update(accounts=chart)
        self.assert_error(self.detail(book), 500, "internal_error")
        chain = [dict(row, parent_code=added[i - 1]["code"] if i else None)
                 for i, row in enumerate(added[:66])]
        CaseContent.objects.filter(pk=snapshot.pk).update(accounts=[*base, *chain[:65]])
        response = self.detail(book)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["accounts"][2]["postable"])
        self.assertTrue(response.json()["accounts"][-1]["postable"])
        CaseContent.objects.filter(pk=snapshot.pk).update(accounts=[*base, *chain])
        self.assert_error(self.detail(book), 422, "snapshot_capacity_exceeded")
        self.assert_error(post(self.client, self.payload), 500, "internal_error")

    def test_source_capacity_refused_before_loading_and_key_remains_available(self):
        source = self.source
        normal = json.dumps(source.accounts)
        set_storage_size(source, "accounts", MAX_ACCOUNTS_STORAGE_BYTES + 1)
        with CaptureQueriesContext(connection) as captured:
            response = post(self.client, self.payload)
        self.assert_error(response, 422, "snapshot_capacity_exceeded")
        storage = [row["sql"] for row in captured if "teaching_casecontent" in row["sql"]]
        self.assertEqual(len(storage), 1)
        self.assertIn("LENGTH", storage[0].upper())
        self.assertFalse(AccountingBook.objects.exists())
        update_storage(source.pk, accounts=normal)
        self.assertEqual(post(self.client, self.payload).status_code, 201)

    def test_bad_attachment_rolls_back_all_records_and_same_key_retries(self):
        self.source.document_attachments.update(data=b"bad pdf")
        response = post(self.client, self.payload)
        self.assert_error(response, 400, "field_invalid")
        self.assertFalse(AccountingBook.objects.exists())
        self.assertFalse(CaseContent.objects.filter(book__isnull=False).exists())
        self.assertFalse(CaseAssessment.objects.filter(content__book__isnull=False).exists())
        self.assertFalse(CaseDocumentAttachment.objects.filter(content__book__isnull=False).exists())
        self.source.document_attachments.update(data=PDF)
        self.assertEqual(post(self.client, self.payload).status_code, 201)

    def test_oversized_assessment_and_attachment_do_not_load_payloads(self):
        saved = self.source.assessment.reference_answers
        CaseAssessment.objects.filter(content=self.source).update(reference_answers={"private": "x" * MAX_SNAPSHOT_STORAGE_BYTES})
        self.assert_error(post(self.client, self.payload), 422, "snapshot_capacity_exceeded")
        self.assertFalse(AccountingBook.objects.exists())
        CaseAssessment.objects.filter(content=self.source).update(reference_answers=saved)
        self.source.document_attachments.update(data=b"x" * (2 * 1024 * 1024 + 1))
        self.assert_error(post(self.client, self.payload), 400, "field_invalid")
        self.assertFalse(AccountingBook.objects.exists())
        self.source.document_attachments.update(data=PDF)
        self.assertEqual(post(self.client, self.payload).status_code, 201)

    def test_response_limit_whole_entity_and_sqlite_guard(self):
        encode = book_views.api._encode_json
        for size in (MAX_SNAPSHOT_STORAGE_BYTES, MAX_SNAPSHOT_STORAGE_BYTES + 1):
            def expanded(payload):
                body = encode(payload)
                return body.ljust(size) if "items" in payload else body
            with patch.object(book_views.api, "_encode_json", expanded):
                response = self.client.get(self.collection)
            self.assertEqual(response.status_code, 200 if size == MAX_SNAPSHOT_STORAGE_BYTES else 422)
        with patch.object(connection, "vendor", "unsupported"):
            self.assert_error(self.client.get(self.collection), 500, "internal_error")
            self.assert_error(post(self.client, self.payload), 500, "internal_error")

    def test_body_limit_from_actual_route(self):
        base = json.dumps(self.payload).encode()
        for size in (65535, 65536, 65537):
            response = self.client.post(self.collection, base.ljust(size), content_type="application/json")
            self.assertEqual(response.status_code, {65535: 201, 65536: 200, 65537: 413}[size])


class GuardedBookRaceTests(TransactionTestCase):
    def test_conditionally_reloads_in_same_request_after_probe(self):
        owner = teacher("race")
        resource, _ = source_case(owner, "RACE")
        client = Client()
        client.force_login(owner)
        for mode, expected in (("accounts", 500), ("total", 500), ("update", 200), ("replace", 500)):
            book = books.initialize_book(owner, resource.pk, uuid4(), draft_revision=4)
            snapshot = book.content_snapshot
            values = {field: getattr(snapshot, field) for field in SNAPSHOT_FIELDS}
            company = {**values["company"], "name": "changed after probe"}

            def mutate():
                try:
                    if mode == "replace":
                        CaseDocumentAttachment.objects.filter(content_id=snapshot.pk).delete()
                        CaseAssessment.objects.filter(content_id=snapshot.pk).delete()
                        CaseContent.objects.filter(pk=snapshot.pk).delete()
                        replacement = CaseContent.objects.create(book_id=book.pk, **values)
                        return replacement.pk
                    elif mode == "accounts":
                        set_storage_size(snapshot, "accounts", MAX_ACCOUNTS_STORAGE_BYTES + 1)
                    elif mode == "total":
                        set_total_size(snapshot, MAX_SNAPSHOT_STORAGE_BYTES + 1)
                    else:
                        CaseContent.objects.filter(pk=snapshot.pk).update(company=company)
                    return snapshot.pk
                finally:
                    connections.close_all()

            seen = []
            mutations = []

            probe, load = _snapshot_sql(PROBE_SQL), _snapshot_sql(LOAD_SQL)

            def observe(execute, sql, params, many, context):
                if sql == probe:
                    seen.append(sql)
                if sql == load:
                    self.assertEqual(seen, [probe])
                    self.assertEqual(params, [snapshot.pk, book.pk.hex, MAX_ACCOUNTS_STORAGE_BYTES,
                                              MAX_SNAPSHOT_STORAGE_BYTES])
                    seen.append(sql)
                    with ThreadPoolExecutor(1) as pool:
                        mutations.append(pool.submit(mutate).result(timeout=15))
                return execute(sql, params, many, context)

            with self.subTest(mode=mode), connection.execute_wrapper(observe):
                response = client.get(reverse("books:detail", args=[book.pk]))
                self.assertEqual(seen, [probe, load])
                self.assertEqual(len(mutations), 1)
                if mode == "replace":
                    self.assertNotEqual(mutations[0], snapshot.pk)
                    self.assertEqual(CaseContent.objects.get(book=book).pk, mutations[0])
                self.assertEqual(response.status_code, expected, response.content)
                if expected == 200:
                    self.assertEqual(response.json()["company"]["name"], company["name"])
                else:
                    self.assertEqual(response.json()["error"]["code"], "internal_error")
