"""HTTP endpoint tests for the dynamic ledger family (3B-2H-I2, F12).

These drive the real URLConf through Django's test client, so they cover the
parts a service-level test cannot: the route, the framework ordering (CSRF
before the view, method before login), the 401/404 contract and the actual
response bytes.
"""
import json
from decimal import Decimal
from unittest import mock
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import Resolver404, resolve, reverse

from . import dynamic_ledgers as ledgers
from .models import (
    AccountingBook, Case, CaseResource, DynamicVoucher, DynamicVoucherLine,
)
from .test_accounting_books import teacher
from .test_dynamic_general import chart_case

TWO = [{"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit"},
       {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"}]
OPENINGS = [{"account": "1002", "debit": "1000.00"},
            {"account": "4001", "credit": "1000.00"}]


def body_of(response):
    return json.loads(response.content.decode("utf-8"))


class UrlContractTests(TransactionTestCase):
    """F02: three named routes, reverse and resolve agree."""

    def test_reverse_and_resolve(self):
        book_id = uuid4()
        cases = {
            "ledgers:account": f"/ledgers/books/{book_id}/account/",
            "ledgers:general": f"/ledgers/books/{book_id}/general/",
            "ledgers:trial_balance": f"/ledgers/books/{book_id}/trial-balance/",
        }
        for name, expected in cases.items():
            assert reverse(name, args=[book_id]) == expected
            match = resolve(expected)
            assert match.namespace == "ledgers"
            assert match.kwargs["book_id"] == book_id

    def test_bad_uuid_is_a_routing_404(self):
        with self.assertRaises(Resolver404):
            resolve("/ledgers/books/not-a-uuid/general/")


class AuthenticationTests(TransactionTestCase):
    """F03: authentication/authorization matrix on all three routes."""

    def setUp(self):
        self.owner = teacher("http_owner")
        self.other = teacher("http_other")
        self.student = get_user_model().objects.create_user(
            username="http_student", password="pw-123456")
        self.book = chart_case(self.owner, "HTTP-BOOK", TWO, OPENINGS)

    def _routes(self, book_id=None):
        book_id = book_id or self.book.pk
        return {"account": f"/ledgers/books/{book_id}/account/?account_code=1002",
                "general": f"/ledgers/books/{book_id}/general/",
                "trial_balance": f"/ledgers/books/{book_id}/trial-balance/"}

    def test_anonymous_is_401_not_a_redirect(self):
        client = Client()
        for kind, url in self._routes().items():
            response = client.get(url)
            assert response.status_code == 401, (kind, response.status_code)
            assert response.get("Location") is None
            assert body_of(response)["error"]["code"] == "not_authenticated"
            assert "json" in response["Content-Type"]

    def test_owner_reads_all_three(self):
        client = Client()
        client.force_login(self.owner)
        for kind, url in self._routes().items():
            response = client.get(url)
            assert response.status_code == 200, (kind, response.status_code,
                                                 response.content[:200])

    def test_unauthorized_responses_are_indistinguishable(self):
        signatures = set()
        for actor in (self.other, self.student):
            client = Client()
            client.force_login(actor)
            for _kind, url in self._routes().items():
                response = client.get(url)
                assert response.status_code == 404
                signatures.add((response.status_code, response.content,
                                response["Content-Type"],
                                response.get("Cache-Control"), response.get("Vary")))
        client = Client()
        client.force_login(self.owner)
        unknown = self._routes(uuid4())["general"]
        response = client.get(unknown)
        signatures.add((response.status_code, response.content,
                        response["Content-Type"], response.get("Cache-Control"),
                        response.get("Vary")))
        assert len(signatures) == 1, signatures
        assert body_of(client.get(unknown))["error"]["code"] == "book_not_found"

    def test_inactive_and_expired_session_are_401(self):
        inactive = teacher("http_inactive")
        client = Client()
        client.force_login(inactive)
        get_user_model().objects.filter(pk=inactive.pk).update(is_active=False)
        assert client.get(self._routes()["general"]).status_code == 401

        client = Client()
        client.force_login(self.owner)
        client.session.flush()
        assert client.get(self._routes()["general"]).status_code == 401

    def test_group_revoked_is_404(self):
        revoked = teacher("http_revoked")
        book = chart_case(revoked, "HTTP-REVOKED", TWO, OPENINGS)
        client = Client()
        client.force_login(revoked)
        get_user_model().objects.get(pk=revoked.pk).groups.clear()
        response = client.get(f"/ledgers/books/{book.pk}/general/")
        assert response.status_code == 404
        assert body_of(response)["error"]["code"] == "book_not_found"

    def test_creator_mismatch_and_not_ready_are_404(self):
        foreign = CaseResource.objects.create(creator=self.other, code="HTTP-MISMATCH",
                                              title="m", mode=Case.Mode.INDIVIDUAL,
                                              revision=0)
        mismatch = AccountingBook.objects.create(created_by=self.owner,
                                                 resource=foreign, source_revision=0,
                                                 request_key=uuid4())
        not_ready = AccountingBook.objects.create(created_by=self.owner,
                                                  resource=foreign, source_revision=0,
                                                  request_key=uuid4())
        client = Client()
        client.force_login(self.owner)
        for book in (mismatch, not_ready):
            response = client.get(f"/ledgers/books/{book.pk}/general/")
            assert response.status_code == 404, book.pk
            assert body_of(response)["error"]["code"] == "book_not_found"

    def test_unauthorized_scenarios_run_zero_snapshot_sql(self):
        over = chart_case(self.other, "HTTP-OVER", TWO, OPENINGS)
        with connection.cursor() as cursor:
            cursor.execute("UPDATE teaching_casecontent SET accounts = %s WHERE id = %s",
                           [json.dumps([{"code": f"C{i:04d}", "name": "备" * 6000,
                                         "kind": "asset", "normal_side": "debit"}
                                        for i in range(120)]),
                            over.content_snapshot.pk])
        damaged = chart_case(self.other, "HTTP-DMG", TWO, OPENINGS)
        with connection.cursor() as cursor:
            cursor.execute("UPDATE teaching_casecontent SET accounts = %s WHERE id = %s",
                           [json.dumps([{"code": "1002", "name": "科" * 200,
                                         "kind": "asset", "normal_side": "debit"}]),
                            damaged.content_snapshot.pk])
        client = Client()
        client.force_login(self.owner)
        for book in (over, damaged):
            connection.close()
            with CaptureQueriesContext(connection) as ctx:
                response = client.get(f"/ledgers/books/{book.pk}/general/")
            assert response.status_code == 404
            assert not [q for q in ctx.captured_queries
                        if "teaching_casecontent" in q["sql"]]


class MethodAndCsrfTests(TransactionTestCase):
    """F04: GET only; method before login; CSRF stays framework-owned."""

    def setUp(self):
        self.owner = teacher("http_method")
        self.book = chart_case(self.owner, "HTTP-METHOD", TWO, OPENINGS)
        self.url = f"/ledgers/books/{self.book.pk}/general/"

    def test_head_and_options_are_405(self):
        client = Client(enforce_csrf_checks=True)
        for method in ("head", "options"):
            response = getattr(client, method)(self.url)
            assert response.status_code == 405, method
            assert response["Allow"] == "GET"
        assert client.head(self.url).content == b""

    def test_method_check_precedes_login(self):
        client = Client(enforce_csrf_checks=True)
        assert client.head(self.url).status_code == 405

    def test_unsafe_methods_with_csrf_are_405(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        client.cookies["csrftoken"] = "a" * 32
        for method in ("post", "put", "patch", "delete"):
            response = getattr(client, method)(self.url, HTTP_X_CSRFTOKEN="a" * 32)
            assert response.status_code == 405, (method, response.status_code)
            assert response["Allow"] == "GET"

    def test_unsafe_methods_without_csrf_are_framework_403(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        for method in ("post", "put", "patch", "delete"):
            response = getattr(client, method)(self.url)
            assert response.status_code == 403, (method, response.status_code)
            assert "text/html" in response["Content-Type"]

    def test_append_slash_keeps_query_string(self):
        client = Client()
        client.force_login(self.owner)
        response = client.get(self.url.rstrip("/") + "?start_date=2026-12-01")
        assert response.status_code == 301
        assert response["Location"].endswith("/general/?start_date=2026-12-01")


class ParameterGuardTests(TransactionTestCase):
    """F05: request guards on the real route."""

    def setUp(self):
        self.owner = teacher("http_params")
        self.book = chart_case(self.owner, "HTTP-PARAMS", TWO, OPENINGS,
                               period=("2026-12-01", "2026-12-31"))
        self.client = Client()
        self.client.force_login(self.owner)
        self.base = f"/ledgers/books/{self.book.pk}"

    def test_query_string_ceiling(self):
        for size, expected in ((4095, 200), (4096, 200), (4097, 400)):
            response = self.client.get(f"{self.base}/general/?pad=" + "x" * (size - 4))
            assert response.status_code == expected, size

    def test_value_ceiling(self):
        for length in (255, 256):
            response = self.client.get(
                f"{self.base}/account/?account_code=" + "A" * length)
            assert body_of(response)["error"]["code"] == "account_not_found", length
        response = self.client.get(f"{self.base}/account/?account_code=" + "A" * 257)
        assert response.status_code == 400
        payload = body_of(response)
        assert payload["error"]["code"] == "invalid_parameters"
        assert payload["error"]["fields"]["account_code"]["code"] == "value_too_long"

    def test_duplicate_parameters(self):
        for query in ("start_date=2026-12-01&start_date=2026-12-02",
                      "start%5Fdate=2026-12-01&start_date=2026-12-02"):
            response = self.client.get(f"{self.base}/general/?{query}")
            assert response.status_code == 400
            payload = body_of(response)
            assert payload["error"]["fields"]["start_date"]["code"] \
                == "duplicate_parameter"

    def test_empty_and_unknown_parameters(self):
        assert self.client.get(
            f"{self.base}/general/?start_date=&end_date=").status_code == 200
        assert self.client.get(f"{self.base}/general/?foo=1&bar=2").status_code == 200
        response = self.client.get(f"{self.base}/account/?account_code=")
        assert response.status_code == 400
        assert body_of(response)["error"]["code"] == "account_code_invalid"

    def test_semantic_errors(self):
        cases = {
            "?start_date=2026-13-40": "date_invalid",
            "?start_date=2026-12-31&end_date=2026-12-01": "date_range_invalid",
            "?start_date=2024-01-01": "date_out_of_period",
        }
        for query, code in cases.items():
            response = self.client.get(f"{self.base}/general/{query}")
            assert response.status_code == 400, query
            assert body_of(response)["error"]["code"] == code, query
        response = self.client.get(f"{self.base}/account/?account_code=9999")
        assert response.status_code == 400
        assert body_of(response)["error"]["code"] == "account_not_found"

    def test_too_many_fields_is_a_400_not_500(self):
        many = "&".join(["a="] * 1200)
        response = self.client.get(f"{self.base}/general/?{many}")
        assert response.status_code == 400
        assert b"TooManyFieldsSent" not in response.content


class ErrorContractTests(TransactionTestCase):
    """F06/F07: real-route status codes, shape and headers."""

    def setUp(self):
        self.owner = teacher("http_errors")
        self.book = chart_case(self.owner, "HTTP-ERRORS", TWO, OPENINGS,
                               period=("2026-12-01", "2026-12-31"))
        self.client = Client()
        self.client.force_login(self.owner)
        self.base = f"/ledgers/books/{self.book.pk}"

    def test_status_mapping(self):
        cases = [
            (f"{self.base}/account/", 400, "account_code_invalid"),
            (f"{self.base}/account/?account_code=9999", 400, "account_not_found"),
            (f"{self.base}/general/?start_date=bad", 400, "date_invalid"),
            (f"{self.base}/general/?start_date=2024-01-01", 400, "date_out_of_period"),
            (f"{self.base}/general/?start_date=2026-12-31&end_date=2026-12-01",
             400, "date_range_invalid"),
        ]
        for url, status, code in cases:
            response = self.client.get(url)
            assert response.status_code == status, (url, response.status_code)
            payload = body_of(response)
            assert payload["error"]["code"] == code
            assert set(payload) == {"error"}
            assert set(payload["error"]) <= {"code", "message", "field", "params"}

    def test_unbalanced_voucher_is_redacted(self):
        from datetime import date

        voucher = DynamicVoucher.objects.create(
            book=self.book, number="HTTP-BAD", business_id=uuid4(), memo="不平",
            date=date(2026, 12, 9),
            status=DynamicVoucher.Status.READY, revision=1, request_key=uuid4(),
            creation_fingerprint="0" * 64)
        DynamicVoucherLine.objects.bulk_create([
            DynamicVoucherLine(voucher=voucher, position=1, account_code="1002",
                               debit=Decimal("12345.67")),
            DynamicVoucherLine(voucher=voucher, position=2, account_code="4001",
                               credit=Decimal("12000.00"))])
        response = self.client.get(f"{self.base}/general/")
        assert response.status_code == 500
        payload = body_of(response)
        assert payload["error"]["code"] == "ledger_unbalanced_voucher"
        assert payload["error"]["params"] is None
        text = response.content.decode("utf-8")
        for marker in ("12345.67", "12000.00", "345.67", str(voucher.pk)):
            assert marker not in text

    def test_snapshot_damage_keeps_only_reason_code(self):
        with connection.cursor() as cursor:
            cursor.execute("UPDATE teaching_casecontent SET accounts = %s WHERE id = %s",
                           [json.dumps([{"code": "1002", "name": "科" * 200,
                                         "kind": "asset", "normal_side": "debit"}]),
                            self.book.content_snapshot.pk])
        response = self.client.get(f"{self.base}/general/")
        assert response.status_code == 500
        payload = body_of(response)
        assert payload["error"]["code"] == "ledger_snapshot_damaged"
        assert payload["error"]["params"] == {"reason_code": "too_many_chars"}

    def test_capacity_is_422_not_413(self):
        with connection.cursor() as cursor:
            cursor.execute("UPDATE teaching_casecontent SET accounts = %s WHERE id = %s",
                           [json.dumps([{"code": f"C{i:04d}", "name": "备" * 6000,
                                         "kind": "asset", "normal_side": "debit"}
                                        for i in range(120)]),
                            self.book.content_snapshot.pk])
        response = self.client.get(f"{self.base}/general/")
        assert response.status_code == 422
        payload = body_of(response)
        assert payload["error"]["code"] == "ledger_capacity_exceeded"
        assert payload["error"]["params"]["scope"] == "snapshot_accounts"

    def test_success_headers(self):
        response = self.client.get(f"{self.base}/general/")
        assert response.status_code == 200
        assert response["Content-Type"] == "application/json; charset=utf-8"
        assert response["Cache-Control"] == "private, no-store"
        assert "Cookie" in response["Vary"]
        assert "ETag" not in response
        assert "Last-Modified" not in response

    def test_head_has_no_body(self):
        response = self.client.head(f"{self.base}/general/")
        assert response.status_code == 405
        assert response.content == b""


class LedgerPayloadTests(TransactionTestCase):
    """F08: the HTTP body is exactly what the public service returns."""

    def setUp(self):
        self.owner = teacher("http_payload")
        self.book = chart_case(self.owner, "HTTP-PAYLOAD", TWO, OPENINGS,
                               period=("2026-12-01", "2026-12-31"))
        from .dynamic_vouchers import create_voucher
        from .test_dynamic_vouchers import payload_for

        create_voucher(self.owner, self.book.pk, uuid4(), payload_for(
            self.book.content_snapshot,
            lines=[{"account": "1002", "debit": "200.00"},
                   {"account": "4001", "credit": "200.00"}]), ready=True)
        self.client = Client()
        self.client.force_login(self.owner)
        self.base = f"/ledgers/books/{self.book.pk}"

    def test_three_ledgers_match_public_services(self):
        checks = [
            ("account", f"{self.base}/account/?account_code=1002",
             lambda: ledgers.read_account_ledger(self.owner, self.book.pk, "1002"),
             ledgers.ledger_response_body),
            ("general", f"{self.base}/general/",
             lambda: ledgers.read_general_ledger(self.owner, self.book.pk),
             ledgers.strict_response_body),
            ("trial", f"{self.base}/trial-balance/",
             lambda: ledgers.read_trial_balance(self.owner, self.book.pk),
             ledgers.strict_response_body),
        ]
        for kind, url, service, serializer in checks:
            response = self.client.get(url)
            assert response.status_code == 200, kind
            expected = service()
            assert body_of(response) == expected, kind
            assert response.content == serializer(expected), kind

    def test_read_only(self):
        connection.close()
        with CaptureQueriesContext(connection) as ctx:
            self.client.get(f"{self.base}/general/")
        for statement in ctx.captured_queries:
            upper = statement["sql"].upper()
            for verb in ("INSERT", "UPDATE", "DELETE"):
                assert verb not in upper, (verb, statement["sql"][:80])

    def test_business_select_budget(self):
        connection.close()
        with CaptureQueriesContext(connection) as ctx:
            self.client.get(f"{self.base}/general/")
        selects = [q["sql"] for q in ctx.captured_queries
                   if q["sql"].strip().upper().startswith("SELECT")]
        business = [s for s in selects
                    if "teaching_" in s
                    or ("auth_group" in s and "auth_user_groups" in s)]
        assert len(business) == 5, business
        assert any("LEFT OUTER JOIN" in s.upper() for s in selects)

    def test_ledger_tracks_voucher_lifecycle(self):
        before = body_of(self.client.get(f"{self.base}/account/?account_code=1002"))
        assert len(before["entries"]) == 1
        voucher = DynamicVoucher.objects.filter(book=self.book).first()
        DynamicVoucher.objects.filter(pk=voucher.pk).update(
            status=DynamicVoucher.Status.DRAFT, revision=2)
        after = body_of(self.client.get(f"{self.base}/account/?account_code=1002"))
        assert after["entries"] == []
        DynamicVoucher.objects.filter(pk=voucher.pk).update(
            status=DynamicVoucher.Status.READY, revision=3)
        again = body_of(self.client.get(f"{self.base}/account/?account_code=1002"))
        assert len(again["entries"]) == 1

    def test_books_are_isolated(self):
        other_book = chart_case(self.owner, "HTTP-ISOLATED", TWO, [])
        response = self.client.get(
            f"/ledgers/books/{other_book.pk}/account/?account_code=1002")
        payload = body_of(response)
        assert payload["book"]["id"] == str(other_book.pk)
        assert payload["entries"] == []


class ResolutionOrderTests(TransactionTestCase):
    """3B-2H-A-R1 F02: method → identity → resource-independent parameters.

    `check_query_guards` used to run before the login check while also enforcing
    the query-parameter rules, so an anonymous request with a bad query string
    answered 400 instead of 401 — and, worse, parsed the query string for a
    caller who had not been identified yet. These cases pin the approved order.
    """

    def setUp(self):
        self.owner = teacher("http_order_owner")
        self.other = teacher("http_order_other")
        self.book = chart_case(self.owner, "HTTP-ORDER", TWO, OPENINGS,
                               period=("2026-12-01", "2026-12-31"))
        self.base = f"/ledgers/books/{self.book.pk}"

    @staticmethod
    def _many_fields_query():
        return "&".join(f"k{i}=1" for i in range(1500))

    def test_anonymous_malformed_parameters_are_still_401(self):
        """Identity precedes every parameter rule, including the byte ceiling."""
        client = Client()
        cases = {
            "oversized_query": "?pad=" + "x" * 4093,
            "duplicate_known": "?start_date=2026-12-01&start_date=2026-12-20",
            "value_too_long": "?account_code=" + "A" * 257,
            "too_many_fields": "?" + self._many_fields_query(),
        }
        for label, query in cases.items():
            response = client.get(f"{self.base}/general/{query}")
            assert response.status_code == 401, (label, response.status_code)
            assert body_of(response)["error"]["code"] == "not_authenticated", label

    def test_anonymous_never_touches_the_query_string(self):
        """The 401 path must not parse `request.GET` for an unknown caller."""
        from . import ledger_api as api

        calls = []
        original = api.check_query_guards

        def spy(request, kind):
            calls.append(request.META.get("QUERY_STRING", ""))
            return original(request, kind)

        with mock.patch.object(api, "check_query_guards", spy):
            response = Client().get(f"{self.base}/general/?pad=" + "x" * 4093)
            assert response.status_code == 401
        assert calls == []

    def test_anonymous_head_and_options_are_405(self):
        client = Client()
        for method in ("head", "options", "post", "put", "delete"):
            response = getattr(client, method)(f"{self.base}/general/")
            assert response.status_code == 405, method
            assert response.get("Allow") == "GET", method
        head = client.head(f"{self.base}/general/")
        assert head.content == b""

    def test_authenticated_malformed_parameters_are_400(self):
        client = Client()
        client.force_login(self.owner)
        response = client.get(f"{self.base}/general/?pad=" + "x" * 4093)
        assert response.status_code == 400
        assert body_of(response)["error"]["code"] == "invalid_parameters"

    def test_resource_independent_guards_ignore_the_book(self):
        """A foreign or unknown book must not change a parameter verdict."""
        client = Client()
        client.force_login(self.other)
        unknown = uuid4()
        for book_id in (self.book.pk, unknown):
            response = client.get(
                f"/ledgers/books/{book_id}/general/?pad=" + "x" * 4093)
            assert response.status_code == 400, book_id
            assert body_of(response)["error"]["code"] == "invalid_parameters"

    def test_foreign_and_unknown_books_are_identical_404(self):
        client = Client()
        client.force_login(self.other)
        foreign = client.get(f"{self.base}/general/")
        unknown = client.get(f"/ledgers/books/{uuid4()}/general/")
        assert foreign.status_code == unknown.status_code == 404
        assert foreign.content == unknown.content
        assert body_of(foreign)["error"]["code"] == "book_not_found"

    def test_resource_dependent_semantics_only_after_authorization(self):
        """A foreign book with a bad date is 404, never a 400 leak."""
        client = Client()
        client.force_login(self.other)
        response = client.get(f"{self.base}/general/?start_date=2026-13-40")
        assert response.status_code == 404
        assert body_of(response)["error"]["code"] == "book_not_found"

    def test_authorized_bad_date_is_400(self):
        client = Client()
        client.force_login(self.owner)
        response = client.get(f"{self.base}/general/?start_date=2026-13-40")
        assert response.status_code == 400
        assert body_of(response)["error"]["code"] == "date_invalid"

    def test_check_method_is_shared_not_duplicated(self):
        """The split helper stays a single implementation of the method rule."""
        import inspect

        from . import ledger_api as api

        assert list(inspect.signature(api.check_method).parameters) == ["request"]
        body = inspect.getsource(api.check_query_guards)
        assert "method_not_allowed" not in body
