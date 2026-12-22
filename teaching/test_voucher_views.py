"""3B-2W-W3: Django Client coverage of the four teacher book read routes.

Every assertion goes through the production URLConf and the shared safety
layer. Where a claim is about SQL, the test captures the statements the view
actually issued instead of trusting the ORM's intent.
"""
import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import DataError, IntegrityError, OperationalError, connection, connections
from django.test import Client, TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .attachment_validation import ATTACHMENT_LIMIT
from .dynamic_vouchers import create_voucher
from .ledger_api import LOAD_SQL, PROBE_SQL
from .models import (
    AccountingBook, CaseContent, CaseDocumentAttachment, DynamicVoucher, DynamicVoucherLine,
)
from .test_accounting_books import source_case, teacher
from .test_dynamic_vouchers import payload_for
from .voucher_views import _safe_filename


def _sql_text(sql):
    """Normalize backend identifier quoting for SQL-text assertions."""
    return sql.replace("`", '"')


def _is_snapshot_probe(sql):
    """`PROBE_SQL` is parameterised; match its shape on the rendered statement."""
    return (sql.startswith("SELECT id, ") and "FROM teaching_casecontent" in sql
            and "WHERE book_id =" in sql
            and ("length(CAST(company AS BLOB))" in sql or "OCTET_LENGTH(company)" in sql))


def _is_snapshot_load(sql):
    fields = ("company", "accounts", "opening_balances", "transactions", "source_documents")
    if connection.vendor == "mysql":
        columns = ", ".join(f"CAST({field} AS BINARY)" for field in fields)
        size = "OCTET_LENGTH(accounts)"
    else:
        columns = ", ".join(fields)
        size = "length(CAST(accounts AS BLOB))"
    return (sql.startswith(f"SELECT {columns} FROM teaching_casecontent ")
            and "WHERE id =" in sql and "AND book_id =" in sql and f"AND {size} <=" in sql)


def attachment_of(book):
    return CaseDocumentAttachment.objects.get(content_id=book.content_snapshot.pk)


def set_snapshot(content_pk, field, value):
    raw = value if isinstance(value, str) else json.dumps(value)
    with connection.cursor() as cursor:
        cursor.execute(f"UPDATE teaching_casecontent SET {field}=%s WHERE id=%s", [raw, int(content_pk)])


def insert_lines(voucher_pk, positions, *, account="", debit=None):
    with connection.cursor() as cursor:
        for position in positions:
            cursor.execute(
                "INSERT INTO teaching_dynamicvoucherline"
                " (voucher_id, position, account_code, debit, credit) VALUES (%s, %s, %s, %s, NULL)",
                [voucher_pk.hex, position, account, debit],
            )


class VoucherReadTests(TestCase):
    """Shared fixture: one ready book owned by `owner`, with a competing teacher."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("w3_owner")
        cls.other = teacher("w3_other")
        cls.student = get_user_model().objects.create_user("w3_student", is_staff=True)

    def setUp(self):
        self.client = Client()
        self.client.force_login(self.owner)

    def make_book(self, tag="W3", owner=None):
        owner = owner or self.owner
        resource, source = source_case(owner, tag)
        response = Client().post if owner is not self.owner else self.client.post
        if owner is not self.owner:
            rival = Client()
            rival.force_login(owner)
            response = rival.post
        result = response(reverse("books:collection"),
                          {"resource_id": resource.pk, "draft_revision": 4, "request_key": str(uuid4())},
                          content_type="application/json")
        self.assertEqual(result.status_code, 201, result.content)
        return AccountingBook.objects.get(pk=result.json()["book"]["id"]), source

    def make_voucher(self, book, source, *, number="DZ-001", ready=True, lines=None, key=None):
        payload = payload_for(source, number=number, **({"lines": lines} if lines else {}))
        return create_voucher(self.owner, book.pk, key or uuid4(), payload, ready=ready)

    def url(self, book, suffix="context"):
        return f"/api/books/{book.pk}/{suffix}/"

    def assert_safe_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.content)
        body = response.json()
        self.assertEqual(body["error"]["code"], code)
        self.assertEqual(response["Content-Type"], "application/json; charset=utf-8")
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertIn("Cookie", response["Vary"])
        self.assertLessEqual(len(response.content), 16384)


class RouteShapeTests(VoucherReadTests):
    """A01: the four documented shapes, and what must never appear in them."""

    def test_context_carries_period_accounts_businesses_documents_and_attachment_metadata(self):
        book, source = self.make_book("W3-CTX")
        response = self.client.get(self.url(book))
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body["book_id"], str(book.pk))
        self.assertEqual(body["period_start"], "2026-12-01")
        self.assertEqual(body["period_end"], "2026-12-31")
        self.assertEqual([row["code"] for row in body["accounts"]], ["1002", "4001"])
        self.assertTrue(all(row["postable"] is True for row in body["accounts"]))
        self.assertEqual([row["id"] for row in body["businesses"]], [source.transactions[0]["id"]])
        document = body["documents"][0]
        self.assertEqual(document["kind"], "receipt")
        self.assertEqual(set(document["fields"]), {"date", "number", "payer", "payee", "purpose", "amount"})
        self.assertEqual(document["attachment"]["document_id"], document["id"])
        self.assertEqual(document["attachment"]["name"], "document.pdf")
        self.assertEqual(document["attachment"]["content_type"], "application/pdf")

    def test_context_does_not_expose_storage_internals(self):
        book, _ = self.make_book("W3-CTX2")
        body = self.client.get(self.url(book)).json()
        text = json.dumps(body, ensure_ascii=False)
        for leaked in ("draft_id", "version_id", "request_key", "source_revision", "content_id"):
            self.assertNotIn(leaked, text)

    def test_list_omits_lines_and_session_id(self):
        book, source = self.make_book("W3-LST")
        self.make_voucher(book, source)
        body = self.client.get(self.url(book, "vouchers")).json()
        item = body["items"][0]
        self.assertEqual(set(item), {
            "id", "number", "date", "business_id", "memo", "status", "revision",
            "created_at", "updated_at", "line_count", "debit_total", "credit_total",
        })
        self.assertNotIn("lines", item)
        self.assertNotIn("session_id", item)
        self.assertNotIn("request_key", json.dumps(body))

    def test_detail_returns_lines_revision_session_and_keeps_draft_nulls(self):
        book, source = self.make_book("W3-DET")
        ready = self.make_voucher(book, source, number="DZ-900")
        draft = create_voucher(self.owner, book.pk, uuid4(),
                               {"lines": [{"account": source.accounts[0]["code"], "debit": "5"}]})
        ready_body = self.client.get(self.url(book, f"vouchers/{ready['id']}")).json()
        self.assertEqual([line["position"] for line in ready_body["lines"]], [1, 2, 3, 4])
        self.assertEqual(ready_body["lines"][0], {"position": 1, "account": "1002", "debit": "0.10", "credit": None})
        for field in ("book_id", "session_id", "revision", "created_at", "updated_at", "document_ids"):
            self.assertIn(field, ready_body)
        draft_body = self.client.get(self.url(book, f"vouchers/{draft['id']}")).json()
        self.assertEqual(draft_body["status"], "draft")
        self.assertEqual(draft_body["number"], "")
        self.assertIsNone(draft_body["date"])
        self.assertIsNone(draft_body["business_id"])
        self.assertEqual(draft_body["document_ids"], [])
        self.assertIsNone(draft_body["session_id"])

    def test_detail_never_returns_request_key_or_fingerprint(self):
        book, source = self.make_book("W3-DET2")
        voucher = self.make_voucher(book, source)
        text = json.dumps(self.client.get(self.url(book, f"vouchers/{voucher['id']}")).json())
        self.assertNotIn("request_key", text)
        self.assertNotIn("creation_fingerprint", text)
        self.assertEqual(DynamicVoucher.objects.get(pk=voucher["id"]).request_key is not None, True)


class AuthorizationTests(VoucherReadTests):
    """A02: identity, role, two-way ownership and ready state on every route."""

    ROUTES = ("context", "vouchers", "")

    def paths(self, book, voucher=None, attachment=None):
        return {
            "context": self.url(book),
            "vouchers": self.url(book, "vouchers"),
            "": self.url(book, f"vouchers/{voucher}"),
            "attachment": self.url(book, f"attachments/{attachment}"),
        }

    def test_anonymous_gets_401_everywhere(self):
        book, source = self.make_book("W3-AUTH")
        voucher = self.make_voucher(book, source)
        attachment = attachment_of(book)
        anonymous = Client()
        for name, path in self.paths(book, voucher["id"], attachment.pk).items():
            with self.subTest(path=name):
                self.assert_safe_error(anonymous.get(path), 401, "not_authenticated")

    def test_student_gets_403_everywhere(self):
        book, source = self.make_book("W3-AUTH2")
        voucher = self.make_voucher(book, source)
        attachment = attachment_of(book)
        self.client.force_login(self.student)
        for name, path in self.paths(book, voucher["id"], attachment.pk).items():
            with self.subTest(path=name):
                self.assert_safe_error(self.client.get(path), 403, "not_teacher")

    def test_inactive_teacher_is_treated_as_no_identity(self):
        book, _ = self.make_book("W3-AUTH3")
        self.owner.is_active = False
        self.owner.save(update_fields=["is_active"])
        self.assert_safe_error(self.client.get(self.url(book)), 401, "not_authenticated")

    def test_other_teacher_cannot_read_any_route(self):
        book, source = self.make_book("W3-AUTH4")
        voucher = self.make_voucher(book, source)
        attachment = attachment_of(book)
        rival = Client()
        rival.force_login(self.other)
        expected = {"context": (404, "book_not_found"), "vouchers": (404, "book_not_found"),
                    "": (404, "voucher_not_found"), "attachment": (404, "attachment_not_found")}
        for name, path in self.paths(book, voucher["id"], attachment.pk).items():
            with self.subTest(path=name):
                self.assert_safe_error(rival.get(path), *expected[name])

    def test_two_way_ownership_is_required_not_just_book_creator(self):
        # `ready_books` is `created_by AND resource__creator`. Move the *creator*
        # of a resource the owner owns to another teacher, so the book row still
        # names the owner but the resource no longer belongs to them.
        book, source = self.make_book("W3-AUTH5")
        CaseResource = type(book.resource)
        CaseResource.objects.filter(pk=book.resource_id).update(creator=self.other)
        self.assertEqual(AccountingBook.objects.get(pk=book.pk).created_by_id, self.owner.pk)
        self.assert_safe_error(self.client.get(self.url(book)), 404, "book_not_found")
        self.assert_safe_error(self.client.get(self.url(book, "vouchers")), 404, "book_not_found")

    def test_unknown_book_uuid_is_404(self):
        for path in (f"/api/books/{uuid4()}/context/", f"/api/books/{uuid4()}/vouchers/"):
            self.assert_safe_error(self.client.get(path), 404, "book_not_found")

    def test_voucher_from_another_book_is_404_not_leaked(self):
        book, source = self.make_book("W3-AUTH6")
        second_book, second_source = self.make_book("W3-AUTH7")
        foreign = self.make_voucher(second_book, second_source, number="OTHER-1")
        response = self.client.get(self.url(book, f"vouchers/{foreign['id']}"))
        self.assert_safe_error(response, 404, "voucher_not_found")

    def test_attachment_from_another_book_is_404(self):
        book, _ = self.make_book("W3-AUTH8")
        second_book, _ = self.make_book("W3-AUTH9")
        foreign = attachment_of(second_book)
        self.assert_safe_error(self.client.get(self.url(book, f"attachments/{foreign.pk}")),
                               404, "attachment_not_found")

    def test_non_ready_book_is_404(self):
        book, _ = self.make_book("W3-AUTH10")
        AccountingBook.objects.filter(pk=book.pk).update(status="draft")
        self.assert_safe_error(self.client.get(self.url(book)), 404, "book_not_found")

    def test_unauthorized_requests_read_no_snapshot_body(self):
        book, source = self.make_book("W3-AUTH11")
        voucher = self.make_voucher(book, source)
        attachment = attachment_of(book)
        rival = Client()
        rival.force_login(self.other)
        with CaptureQueriesContext(connection) as captured:
            for path in (self.url(book), self.url(book, "vouchers"),
                         self.url(book, f"vouchers/{voucher['id']}"),
                         self.url(book, f"attachments/{attachment.pk}")):
                self.assertIn(rival.get(path).status_code, (404,))
        statements = [query["sql"] for query in captured.captured_queries]
        self.assertFalse([sql for sql in statements if _is_snapshot_probe(sql)])
        self.assertFalse([sql for sql in statements if _is_snapshot_load(sql)])
        self.assertFalse([sql for sql in statements
                          if "teaching_dynamicvoucherline" in sql and "account_code" in sql])
        self.assertFalse([sql for sql in statements
                          if "teaching_casedocumentattachment" in sql and '"data"' in _sql_text(sql)])


class MethodAndQueryTests(VoucherReadTests):
    """A03: method whitelist, Allow header and query-parameter guards."""

    def test_allow_header_matches_the_route_whitelist(self):
        book, _ = self.make_book("W3-MTH")
        for path, allow in ((self.url(book), "GET"), (self.url(book, "vouchers"), "GET, POST"),
                            (self.url(book, f"vouchers/{uuid4()}"), "GET, PATCH"),
                            (self.url(book, "attachments/1"), "GET")):
            response = self.client.put(path, {}, content_type="application/json")
            self.assertEqual(response.status_code, 405, path)
            self.assertEqual(response["Allow"], allow)
            self.assert_safe_error(response, 405, "method_not_allowed")

    def test_head_and_options_are_not_derived(self):
        book, _ = self.make_book("W3-MTH2")
        for verb in (self.client.head, self.client.options, self.client.put, self.client.delete):
            with self.subTest(verb=verb.__name__):
                response = verb(self.url(book, "vouchers"))
                self.assertEqual(response.status_code, 405)
                self.assertEqual(response["Allow"], "GET, POST")

    def test_pagination_defaults_and_limits(self):
        book, _ = self.make_book("W3-PAGE")
        response = self.client.get(self.url(book, "vouchers"))
        self.assertEqual(response.json()["pagination"], {"page": 1, "page_size": 20, "total": 0, "pages": 0})
        accepted = {"page": "2147483647", "page_size": "200"}
        self.assertEqual(self.client.get(self.url(book, "vouchers"), accepted).status_code, 200)
        for parameters in ({"page": "2147483648"}, {"page": "0"}, {"page": "-1"},
                           {"page_size": "201"}, {"page_size": "0"}, {"page": "1.0"},
                           {"page": " 1"}, {"page": "+1"}, {"page": "１"}):
            with self.subTest(parameters=parameters):
                response = self.client.get(self.url(book, "vouchers"), parameters)
                self.assert_safe_error(response, 400, "invalid_parameters")

    def test_duplicate_and_oversized_query_parameters_are_rejected(self):
        book, _ = self.make_book("W3-PAGE2")
        path = self.url(book, "vouchers")
        for raw in ("page=1&page=2", "page=1&%70age=2", "page_size=1&page_size=2"):
            with self.subTest(raw=raw):
                self.assert_safe_error(self.client.get(path + "?" + raw), 400, "invalid_parameters")
        self.assert_safe_error(self.client.get(path + "?page=" + "1" * 257), 400, "invalid_parameters")
        self.assert_safe_error(self.client.get(path + "?unknown=" + "a" * 5000), 400, "invalid_parameters")

    def test_page_beyond_last_returns_empty_list_not_404(self):
        book, source = self.make_book("W3-PAGE3")
        self.make_voucher(book, source)
        body = self.client.get(self.url(book, "vouchers"), {"page": "9"}).json()
        self.assertEqual(body["items"], [])
        self.assertEqual(body["pagination"], {"page": 9, "page_size": 20, "total": 1, "pages": 1})

    def test_status_and_number_filters(self):
        book, source = self.make_book("W3-FILTER")
        self.make_voucher(book, source, number="PZ-1")
        self.make_voucher(book, source, number="PZ-10")
        create_voucher(self.owner, book.pk, uuid4(), {"lines": []})
        numbers = lambda query: [item["number"] for item in  # noqa: E731
                                 self.client.get(self.url(book, "vouchers"), query).json()["items"]]
        self.assertEqual(sorted(numbers({"status": "ready"})), ["PZ-1", "PZ-10"])
        self.assertEqual(numbers({"status": "draft"}), [""])
        self.assertEqual(numbers({"number": "PZ-1"}), ["PZ-1"])
        self.assertEqual(numbers({"number": "PZ-10"}), ["PZ-10"])
        self.assertEqual(numbers({"number": "pz-1"}), [])
        self.assertEqual(numbers({"number": "PZ"}), [])
        self.assertEqual(numbers({"number": ""}), [""])
        self.assert_safe_error(self.client.get(self.url(book, "vouchers"), {"status": "submitted"}),
                               400, "invalid_parameters")


class OrderingAndAmountTests(VoucherReadTests):
    """A04: stable ordering, Decimal-exact totals and no N+1."""

    def test_order_is_created_at_desc_then_id(self):
        book, source = self.make_book("W3-ORD")
        created = [self.make_voucher(book, source, number=f"O-{index}") for index in range(5)]
        body = self.client.get(self.url(book, "vouchers")).json()
        returned = [item["id"] for item in body["items"]]
        expected = [str(row.pk) for row in DynamicVoucher.objects.filter(book=book).order_by("-created_at", "pk")]
        self.assertEqual(returned, expected)
        self.assertEqual(set(returned), {str(row["id"]) for row in created})

    def test_totals_are_exact_decimals(self):
        book, source = self.make_book("W3-DEC")
        lines = [
            {"account": source.accounts[0]["code"], "debit": "999999999999.99"},
            {"account": source.accounts[0]["code"], "debit": "0.01"},
            {"account": source.accounts[1]["code"], "credit": "0.01"},
            {"account": source.accounts[1]["code"], "credit": "999999999999.99"},
        ]
        self.make_voucher(book, source, number="BIG-1", lines=lines)
        item = self.client.get(self.url(book, "vouchers")).json()["items"][0]
        self.assertEqual(item["line_count"], 4)
        self.assertEqual(item["debit_total"], "1000000000000.00")
        self.assertEqual(item["credit_total"], "1000000000000.00")
        self.assertIsInstance(item["debit_total"], str)
        stored = sum((row.debit or Decimal("0")) for row in
                     DynamicVoucherLine.objects.filter(voucher__book=book))
        self.assertEqual(stored, Decimal("1000000000000.00"))
        detail = self.client.get(self.url(book, f"vouchers/{item['id']}")).json()
        self.assertEqual([line["debit"] for line in detail["lines"]][:2], ["999999999999.99", "0.01"])

    def test_zero_line_draft_reports_empty_totals(self):
        book, _ = self.make_book("W3-ZERO")
        create_voucher(self.owner, book.pk, uuid4(), {"lines": []})
        item = self.client.get(self.url(book, "vouchers")).json()["items"][0]
        self.assertEqual(item["line_count"], 0)
        self.assertEqual(item["debit_total"], "0.00")
        self.assertEqual(item["credit_total"], "0.00")

    def test_query_count_does_not_grow_with_page_size(self):
        book, source = self.make_book("W3-N1")
        for index in range(1, 41):
            self.make_voucher(book, source, number=f"N-{index:03d}", ready=index % 2 == 0)
        counts = {}
        for size in (5, 40):
            with CaptureQueriesContext(connection) as captured:
                body = self.client.get(self.url(book, "vouchers"), {"page_size": str(size)}).json()
            counts[size] = len(captured.captured_queries)
            self.assertEqual(len(body["items"]), size)
        self.assertEqual(counts[5], counts[40])
        with CaptureQueriesContext(connection) as captured:
            self.client.get(self.url(book))
        self.assertLessEqual(len(captured.captured_queries), 10)


class BoundedLineReadTests(VoucherReadTests):
    """A05: line reads stay bounded and corruption is never silently trimmed."""

    def test_list_never_materializes_out_of_range_lines(self):
        book, source = self.make_book("W3-BND")
        voucher = self.make_voucher(book, source, number="BND-1")
        insert_lines(voucher["id"], range(31, 81), account="1002", debit=Decimal("1.00"))
        with CaptureQueriesContext(connection) as captured:
            response = self.client.get(self.url(book, "vouchers"))
        self.assert_safe_error(response, 500, "internal_error")
        line_reads = [query["sql"] for query in captured.captured_queries
                      if "teaching_dynamicvoucherline" in query["sql"] and "page_lines" in query["sql"]]
        self.assertTrue(line_reads, "the list must join lines in one statement")
        for sql in line_reads:
            self.assertIn('"position" BETWEEN 1 AND 30', _sql_text(sql).replace("page_lines.", ""))

    def test_a_31st_line_is_corruption_not_a_truncated_statistic(self):
        book, source = self.make_book("W3-BND2")
        voucher = self.make_voucher(book, source, number="BND-2")
        insert_lines(voucher["id"], [31], account="1002", debit=Decimal("1.00"))
        self.assert_safe_error(self.client.get(self.url(book, "vouchers")), 500, "internal_error")
        self.assert_safe_error(self.client.get(self.url(book, f"vouchers/{voucher['id']}")),
                               500, "internal_error")

    def test_detail_read_is_limited_by_a_sentinel(self):
        book, source = self.make_book("W3-BND3")
        voucher = self.make_voucher(book, source, number="BND-3")
        insert_lines(voucher["id"], range(31, 41), account="1002", debit=Decimal("1.00"))
        with CaptureQueriesContext(connection) as captured:
            response = self.client.get(self.url(book, f"vouchers/{voucher['id']}"))
        self.assertEqual(response.status_code, 500)
        joined = [query["sql"] for query in captured.captured_queries
                  if "teaching_dynamicvoucherline" in query["sql"]]
        self.assertTrue(any(sql.rstrip().endswith("LIMIT 31") for sql in joined))

    def test_impossible_stored_amount_degrades_instead_of_rounding(self):
        book, source = self.make_book("W3-BND4")
        voucher = self.make_voucher(book, source, number="BND-4")
        if connection.vendor == "mysql":
            # MySQL DECIMAL + CHECK constraints reject the impossible amount at
            # the storage layer; it can never reach the read path.
            with self.assertRaises(IntegrityError):
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE teaching_dynamicvoucherline SET debit=0.001 WHERE voucher_id=%s AND position=1",
                        [voucher["id"].hex])
            response = self.client.get(self.url(book, "vouchers"))
            self.assertEqual(response.status_code, 200, response.content)
            item = response.json()["items"][0]
            self.assertEqual(item["line_count"], 4)
            self.assertEqual(item["debit_total"], "0.30")
            return
        with connection.cursor() as cursor:
            cursor.execute("UPDATE teaching_dynamicvoucherline SET debit=0.001 WHERE voucher_id=%s AND position=1",
                           [voucher["id"].hex])
        self.assert_safe_error(self.client.get(self.url(book, "vouchers")), 500, "internal_error")

    def test_three_decimal_storage_is_rejected_not_rescaled(self):
        book, source = self.make_book("W3-BND5")
        voucher = self.make_voucher(book, source, number="BND-5")
        if connection.vendor == "mysql":
            # MySQL stores DECIMAL(14,2): the column itself enforces two
            # decimals, so 100.005 is persisted as 100.01 (never a third
            # decimal) and the read routes return the exact stored value.
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE teaching_dynamicvoucherline SET debit=100.005 WHERE voucher_id=%s AND position=1",
                    [voucher["id"].hex])
                cursor.execute(
                    "SELECT debit FROM teaching_dynamicvoucherline WHERE voucher_id=%s AND position=1",
                    [voucher["id"].hex])
                stored = cursor.fetchone()[0]
            self.assertEqual(Decimal(str(stored)), Decimal("100.01"))
            response = self.client.get(self.url(book, "vouchers"))
            self.assertEqual(response.status_code, 200, response.content)
            item = response.json()["items"][0]
            self.assertEqual(item["debit_total"], "100.21")
            detail = self.client.get(self.url(book, f"vouchers/{voucher['id']}"))
            self.assertEqual(detail.status_code, 200, detail.content)
            self.assertEqual(detail.json()["lines"][0]["debit"], "100.01")
            # Values outside the DECIMAL range are rejected by MySQL itself.
            with self.assertRaises((IntegrityError, DataError)):
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE teaching_dynamicvoucherline SET debit=1000000000000.00 "
                        "WHERE voucher_id=%s AND position=1", [voucher["id"].hex])
            return
        with connection.cursor() as cursor:
            cursor.execute("UPDATE teaching_dynamicvoucherline SET debit=100.005 WHERE voucher_id=%s AND position=1",
                           [voucher["id"].hex])
        self.assert_safe_error(self.client.get(self.url(book, "vouchers")), 500, "internal_error")


class SnapshotGuardTests(VoucherReadTests):
    """A06: storage capacity, structure and encoding on the context/attachment path."""

    def oversized_accounts(self, book, count=130000):
        row = ('{"code":"A%d","name":"n","kind":"asset","normal_side":"debit",'
               '"parent_code":null,"opening_debit":"0.00","opening_credit":"0.00"}')
        set_snapshot(book.content_snapshot.pk, "accounts",
                     "[" + ",".join(row % index for index in range(count)) + "]")

    def test_oversized_accounts_return_422_with_public_scope(self):
        book, _ = self.make_book("W3-CAP")
        self.oversized_accounts(book)
        for path in (self.url(book), self.url(book, "attachments/1")):
            response = self.client.get(path)
            self.assert_safe_error(response, 422, "snapshot_capacity_exceeded")
            params = response.json()["error"]["params"]
            self.assertEqual(params["scope"], "snapshot_accounts")
            self.assertEqual(params["limit"], 4 * 1024 * 1024)
            self.assertGreater(params["actual"], params["limit"])
            self.assertNotIn("path", params)

    def test_oversized_context_issues_no_payload_query(self):
        book, _ = self.make_book("W3-CAP2")
        self.oversized_accounts(book)
        with CaptureQueriesContext(connection) as captured:
            self.client.get(self.url(book))
        statements = [query["sql"] for query in captured.captured_queries]
        self.assertFalse([sql for sql in statements if _is_snapshot_load(sql)])
        self.assertTrue(any(_is_snapshot_probe(sql) for sql in statements))

    def test_structurally_broken_snapshots_degrade_to_500(self):
        book, _ = self.make_book("W3-STR")
        content = book.content_snapshot.pk
        original = {}
        for field in ("transactions", "source_documents", "accounts", "company"):
            value = CaseContent.objects.get(pk=content)
            stored = getattr(value, field)
            original[field] = stored if isinstance(stored, str) else json.dumps(stored)
        for field, payload in (("transactions", {"a": 1}), ("source_documents", {"a": 1}),
                               ("accounts", {"a": 1}), ("company", [1, 2])):
            with self.subTest(field=field):
                set_snapshot(content, field, payload)
                response = self.client.get(self.url(book))
                self.assert_safe_error(response, 500, "internal_error")
                self.assertNotIn(b"a\":1", response.content)
                set_snapshot(content, field, original[field])

    def test_lone_surrogate_in_company_is_not_accepted(self):
        book, _ = self.make_book("W3-ENC")
        content = book.content_snapshot.pk
        company = json.dumps({"name": "\ud800", "industry": "x", "scope": "y", "background": "z"})
        if connection.vendor == "mysql":
            # MySQL validates JSON columns at storage time and rejects the lone
            # surrogate before it can be read.
            with self.assertRaises(OperationalError):
                set_snapshot(content, "company", company)
            self.assertEqual(self.client.get(self.url(book)).status_code, 200)
            return
        set_snapshot(content, "company", company)
        self.assert_safe_error(self.client.get(self.url(book)), 500, "internal_error")

    def test_invalid_business_row_is_not_published(self):
        book, source = self.make_book("W3-ROW")
        content = book.content_snapshot.pk
        broken = [dict(source.transactions[0], number="")]
        set_snapshot(content, "transactions", broken)
        self.assert_safe_error(self.client.get(self.url(book)), 500, "internal_error")

    def test_document_pointing_at_unknown_business_is_not_published(self):
        book, source = self.make_book("W3-ROW2")
        content = book.content_snapshot.pk
        broken = [dict(source.source_documents[0], business_id=str(uuid4()))]
        set_snapshot(content, "source_documents", broken)
        self.assert_safe_error(self.client.get(self.url(book)), 500, "internal_error")

    def test_context_reads_the_snapshot_under_the_storage_predicates(self):
        book, _ = self.make_book("W3-GUARD")
        with CaptureQueriesContext(connection) as captured:
            self.assertEqual(self.client.get(self.url(book)).status_code, 200)
        statements = [query["sql"] for query in captured.captured_queries]
        probe = [index for index, sql in enumerate(statements) if _is_snapshot_probe(sql)]
        load = [index for index, sql in enumerate(statements) if _is_snapshot_load(sql)]
        self.assertEqual(len(probe), 1)
        self.assertEqual(len(load), 1)
        self.assertGreater(load[0], probe[0])


class AttachmentReadTests(VoucherReadTests):
    """A07: type, ownership, 2 MiB boundary and response headers."""

    def store(self, attachment, data):
        with connection.cursor() as cursor:
            cursor.execute("UPDATE teaching_casedocumentattachment SET data=%s WHERE id=%s",
                           [data, attachment.pk])

    def payload(self, size):
        head, tail = b"%PDF-1.4\n", b"\n%%EOF\n"
        body = head + b"0" * (size - len(head) - len(tail)) + tail
        self.assertEqual(len(body), size)
        return body

    def test_exactly_two_mib_is_served(self):
        book, _ = self.make_book("W3-ATT1")
        attachment = attachment_of(book)
        data = self.payload(ATTACHMENT_LIMIT)
        self.assertEqual(len(data), 2 * 1024 * 1024)
        self.store(attachment, data)
        response = self.client.get(self.url(book, f"attachments/{attachment.pk}"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.content), ATTACHMENT_LIMIT)
        self.assertEqual(response["Content-Length"], str(ATTACHMENT_LIMIT))

    def test_one_byte_over_two_mib_is_refused(self):
        book, _ = self.make_book("W3-ATT2")
        attachment = attachment_of(book)
        self.store(attachment, self.payload(ATTACHMENT_LIMIT + 1))
        self.assert_safe_error(self.client.get(self.url(book, f"attachments/{attachment.pk}")),
                               404, "attachment_not_found")

    def test_disallowed_content_type_is_404_not_415(self):
        book, _ = self.make_book("W3-ATT3")
        attachment = attachment_of(book)
        for content_type in ("text/html", "image/gif", "application/octet-stream"):
            with self.subTest(content_type=content_type):
                CaseDocumentAttachment.objects.filter(pk=attachment.pk).update(content_type=content_type)
                self.assert_safe_error(self.client.get(self.url(book, f"attachments/{attachment.pk}")),
                                       404, "attachment_not_found")

    def test_empty_attachment_is_refused(self):
        book, _ = self.make_book("W3-ATT4")
        attachment = attachment_of(book)
        self.store(attachment, b"")
        self.assert_safe_error(self.client.get(self.url(book, f"attachments/{attachment.pk}")),
                               404, "attachment_not_found")

    def test_document_no_longer_in_snapshot_hides_the_attachment(self):
        book, _ = self.make_book("W3-ATT5")
        attachment = attachment_of(book)
        set_snapshot(book.content_snapshot.pk, "source_documents", [])
        self.assert_safe_error(self.client.get(self.url(book, f"attachments/{attachment.pk}")),
                               404, "attachment_not_found")

    def test_response_headers_and_no_server_path(self):
        book, _ = self.make_book("W3-ATT6")
        attachment = attachment_of(book)
        response = self.client.get(self.url(book, f"attachments/{attachment.pk}"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertIn("Cookie", response["Vary"])
        self.assertTrue(response["Content-Disposition"].startswith("inline; filename*=UTF-8''"))
        self.assertEqual(response["Content-Length"], str(len(response.content)))
        text = response["Content-Disposition"] + response.get("Content-Location", "")
        for leak in ("\\", "/", "C:", "teaching/", "media"):
            self.assertNotIn(leak, text.replace("UTF-8''", ""))

    def test_all_binding_predicates_share_one_statement(self):
        book, _ = self.make_book("W3-ATT7")
        attachment = attachment_of(book)
        with CaptureQueriesContext(connection) as captured:
            self.client.get(self.url(book, f"attachments/{attachment.pk}"))
        reads = [query["sql"] for query in captured.captured_queries
                 if "teaching_casedocumentattachment" in query["sql"] and '"data"' in _sql_text(query["sql"])]
        self.assertEqual(len(reads), 1, reads)
        sql = _sql_text(reads[0]).replace('"teaching_casedocumentattachment".', "")
        predicates = ['"content_type" IN', '"book_id" IN', '"content_id" =', '"document_id" IN',
                      "BETWEEN 1 AND 2097152"]
        if connection.vendor == "mysql":
            predicates += ['CHAR_LENGTH("data")',
                           'CAST("teaching_casecontent"."source_documents" AS char) = ']
        else:
            predicates += ['typeof("data") = \'blob\'', 'LENGTH("data")',
                           'CAST("teaching_casecontent"."source_documents" AS text) = ']
        for predicate in predicates:
            self.assertIn(predicate, sql)
        self.assertIn("BETWEEN 1 AND 2097152", sql)

    def test_no_attachment_bytes_are_read_before_authorization(self):
        book, _ = self.make_book("W3-ATT8")
        attachment = attachment_of(book)
        rival = Client()
        rival.force_login(self.other)
        with CaptureQueriesContext(connection) as captured:
            rival.get(self.url(book, f"attachments/{attachment.pk}"))
        self.assertFalse([query["sql"] for query in captured.captured_queries
                          if "teaching_casedocumentattachment" in query["sql"]])


class SafeFilenameTests(TestCase):
    def test_paths_controls_and_empty_names_are_removed(self):
        self.assertEqual(_safe_filename("../../etc/passwd"), "passwd")
        self.assertEqual(_safe_filename("a\\b.pdf"), "b.pdf")
        self.assertEqual(_safe_filename("x\x00y.pdf"), "xy.pdf")
        self.assertEqual(_safe_filename("line\r\nbreak.pdf"), "linebreak.pdf")
        self.assertEqual(_safe_filename("\x01ctrl.pdf"), "ctrl.pdf")
        for degenerate in ("..", ".", "", "/", "\\", None, 3, b"x.pdf"):
            self.assertEqual(_safe_filename(degenerate), "attachment")
        self.assertEqual(_safe_filename("报告 2026.pdf"), "报告 2026.pdf")
        self.assertEqual(_safe_filename("café.pdf"), "café.pdf")
        self.assertEqual(_safe_filename("a" * 200 + ".pdf"), "attachment")
        for value in ("../../etc/passwd", "a\x00b.pdf", "x\ty.pdf"):
            self.assertFalse([char for char in _safe_filename(value) if ord(char) < 32])


class AttachmentRaceTests(TransactionTestCase):
    """A08: a concurrent growth between check and read must not escape."""

    def test_growth_after_the_scope_is_built_never_returns_oversized_bytes(self):
        owner = teacher("w3_race")
        client = Client()
        client.force_login(owner)
        resource, _ = source_case(owner, "W3-RACE")
        result = client.post(reverse("books:collection"),
                             {"resource_id": resource.pk, "draft_revision": 4, "request_key": str(uuid4())},
                             content_type="application/json")
        book = AccountingBook.objects.get(pk=result.json()["book"]["id"])
        attachment = attachment_of(book)
        original = bytes(attachment.data)
        reader_connection = connection.connection

        from . import voucher_views
        real = voucher_views._scoped_attachments

        def grow():
            try:
                with connection.cursor() as cursor:
                    self.assertIsNot(connection.connection, reader_connection)
                    cursor.execute("UPDATE teaching_casedocumentattachment SET data=%s WHERE id=%s",
                                   [b"%PDF-1.4\n" + b"0" * (ATTACHMENT_LIMIT + 500) + b"\n%%EOF\n", attachment.pk])
                    self.assertEqual(cursor.rowcount, 1)
            finally:
                connections.close_all()

        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                def after_scope(*args, **kwargs):
                    query = real(*args, **kwargs)
                    pool.submit(grow).result(timeout=20)
                    return query

                with patch.object(voucher_views, "_scoped_attachments", after_scope):
                    response = client.get(f"/api/books/{book.pk}/attachments/{attachment.pk}/")
            self.assertGreater(len(CaseDocumentAttachment.objects.get(pk=attachment.pk).data), ATTACHMENT_LIMIT)
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json()["error"]["code"], "attachment_not_found")
        finally:
            CaseDocumentAttachment.objects.filter(pk=attachment.pk).update(data=original)


class NoMutationTests(VoucherReadTests):
    """A09: reads leave every accounting table and stored byte untouched."""

    TABLES = ("teaching_accountingbook", "teaching_casecontent", "teaching_dynamicvoucher",
              "teaching_dynamicvoucherline", "teaching_casedocumentattachment")

    def fingerprint(self):
        state = {}
        with connection.cursor() as cursor:
            for table in self.TABLES:
                # First column is each table's primary key; SQLite has rowid,
                # MySQL does not.
                cursor.execute(f"SELECT * FROM {table} ORDER BY 1")
                state[table] = [tuple(row) for row in cursor.fetchall()]
        return state

    def test_every_read_route_is_side_effect_free(self):
        book, source = self.make_book("W3-WRITE")
        voucher = self.make_voucher(book, source)
        create_voucher(self.owner, book.pk, uuid4(), {"lines": []})
        attachment = attachment_of(book)
        before = self.fingerprint()
        for path in (self.url(book), self.url(book, "vouchers"),
                     self.url(book, f"vouchers/{voucher['id']}"),
                     self.url(book, f"attachments/{attachment.pk}")):
            self.assertEqual(self.client.get(path).status_code, 200, path)
        self.assertEqual(self.fingerprint(), before)
