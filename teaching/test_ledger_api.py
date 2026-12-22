"""HTTP safety layer tests (3B-2H-I1, F07–F13).

Request guards and error rendering are exercised through `RequestFactory`; the
race scenarios use a real file-backed SQLite database with two independent
connections and `threading.Event` handshakes, driving the product function
`read_snapshot_guarded` rather than a re-implemented reader.
"""
import json
import sqlite3
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.test import RequestFactory, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.db import connection

from . import dynamic_ledgers as ledgers
from . import ledger_api as api
from .ledger_guards import MAX_ACCOUNTS_STORAGE_BYTES, MAX_SNAPSHOT_STORAGE_BYTES
from .models import CaseAssessment, CaseContent, CaseDocumentAttachment
from .test_accounting_books import teacher
from .test_dynamic_general import chart_case

FIELDS = ("company", "accounts", "opening_balances", "transactions", "source_documents")
ACCOUNT_LIMIT = MAX_ACCOUNTS_STORAGE_BYTES
SNAPSHOT_LIMIT = MAX_SNAPSHOT_STORAGE_BYTES

TWO_ACCOUNTS = [
    {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit"},
    {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
]
OPENINGS = [{"account": "1002", "debit": "1000.00"},
            {"account": "4001", "credit": "1000.00"}]


def body_of(response):
    return json.loads(response.content.decode("utf-8"))


class QueryGuardTests(TransactionTestCase):
    """F07: resource-independent guards, no database access."""

    def setUp(self):
        self.factory = RequestFactory()

    def _guards(self, query_string, method="get", kind="general"):
        request = getattr(self.factory, method)("/ledgers/x/?" + query_string) \
            if query_string else getattr(self.factory, method)("/ledgers/x/")
        return api.check_query_guards(request, kind)

    def test_query_string_ceiling_precedes_parsing(self):
        with self.assertRaises(api.LedgerApiError) as caught:
            self._guards("foo=1&" * 1000)
        assert caught.exception.status == 400
        assert caught.exception.code == "invalid_parameters"

    def test_duplicate_known_parameter(self):
        for query in ("start_date=2026-12-01&start_date=2026-12-02",
                      "end_date=2026-12-01&end_date=2026-12-02"):
            with self.assertRaises(api.LedgerApiError) as caught:
                self._guards(query)
            assert caught.exception.status == 400
            fields = caught.exception.fields
            assert len(fields) == 1
            (name, detail), = fields.items()
            assert name in ("start_date", "end_date")
            assert detail["code"] == "duplicate_parameter"
            assert "2026-12-02" not in detail["message"]

    def test_value_ceiling(self):
        with self.assertRaises(api.LedgerApiError) as caught:
            self._guards("account_code=" + "A" * 300, kind="account")
        assert caught.exception.fields["account_code"]["code"] == "value_too_long"
        assert "A" * 50 not in json.dumps(caught.exception.fields, ensure_ascii=False)

    def test_unknown_parameters_ignored_but_counted(self):
        values = self._guards("account_code=1002&foo=1&bar=" + "x" * 200, kind="account")
        assert values["account_code"] == "1002"
        assert "foo" not in values and "bar" not in values
        # 未知参数仍计入查询串容量：加长到超过上限即被拒绝
        with self.assertRaises(api.LedgerApiError):
            self._guards("unknown=" + "x" * 4200, kind="account")

    def test_guards_are_book_independent(self):
        """The guard signature cannot see a book, so its verdict cannot probe existence."""
        import inspect

        parameters = list(inspect.signature(api.check_query_guards).parameters)
        assert parameters == ["request", "kind"]
        for query in ("", "start_date=2026-12-01", "account_code=" + "A" * 300,
                      "start_date=a&start_date=b"):
            outcomes = []
            for _ in range(2):
                try:
                    outcomes.append(("ok", self._guards(query, kind="account")))
                except api.LedgerApiError as error:
                    outcomes.append(("error", error.status, error.code))
            assert outcomes[0] == outcomes[1]

    def test_blank_and_missing_dates(self):
        assert api.request_arguments("general", {"start_date": "", "end_date": None}) == {
            "start_date": None, "end_date": None}
        assert api.request_arguments("account", {"account_code": ""})["account_code"] == ""

    def test_forbidden_methods(self):
        for method in ("post", "put", "delete"):
            with self.assertRaises(api.LedgerApiError) as caught:
                self._guards("", method=method)
            assert caught.exception.status == 405
            assert caught.exception.headers["Allow"] == "GET"


class ErrorContractTests(TransactionTestCase):
    """F08: status mapping, fixed copy and sanitised params."""

    def test_status_mapping(self):
        assert api.ERROR_STATUS["account_not_found"] == (400, "account_not_found")
        assert api.ERROR_STATUS["account_not_postable"] == (422, "account_not_postable")
        for scope_code in ("ledger_capacity_exceeded",):
            assert api.ERROR_STATUS[scope_code][0] == 422
        assert api.ERROR_STATUS["ledger_snapshot_damaged"][0] == 500
        assert 500 not in [status for status, _code in api.ERROR_STATUS.values()
                           if _code == "internal_error"]
        assert api.MESSAGES["internal_error"]

    def test_all_capacity_scopes_map_to_422(self):
        expected = {"snapshot_accounts", "snapshot_total", "response", "accounts",
                    "depth", "vouchers", "lines", "entries"}
        assert set(api.SCOPE_LIMITS) == expected
        for scope in expected:
            params = api.sanitize_params("ledger_capacity_exceeded", {
                "scope": scope, "limit": api.SCOPE_LIMITS[scope], "actual": 1,
                "end": None, "truncated": False, "label": api.SCOPE_LABELS[scope]})
            assert params["scope"] == scope
            assert params["label"] == api.SCOPE_LABELS[scope]

    def test_params_whitelist_rejects_unknown_keys(self):
        params = api.sanitize_params("ledger_capacity_exceeded", {
            "scope": "accounts", "limit": 2000, "actual": 2001,
            "path": "/etc/passwd", "sql": "SELECT 1", "traceback": "..."})
        assert "path" not in params and "sql" not in params and "traceback" not in params

    def test_bool_is_not_an_int(self):
        assert api.sanitize_params("ledger_capacity_exceeded", {"limit": True}) is None
        assert api.sanitize_params("ledger_overflow", {"limit": True}) is None
        # 3B-2H-I1-R2 (F01) changed the expectation here on purpose: a 500-class
        # `ledger_overflow` no longer publishes boundary amounts at all, so the
        # valid int case is dropped too. The bool-vs-int check itself stays
        # exercised on the 422 capacity path above.
        assert api.sanitize_params("ledger_overflow", {"limit": 10}) is None
        assert api.sanitize_params("ledger_capacity_exceeded",
                                   {"scope": "accounts", "limit": 2000,
                                    "actual": 2001}) == {"scope": "accounts",
                                                          "limit": 2000,
                                                          "actual": 2001}

    def test_scope_and_limit_must_agree(self):
        params = api.sanitize_params("ledger_capacity_exceeded", {
            "scope": "accounts", "limit": 8388608, "label": "响应体"})
        assert params == {"scope": "accounts"}

    def test_invalid_scope_and_label_dropped(self):
        assert api.sanitize_params("ledger_capacity_exceeded", {"scope": "root"}) is None
        assert api.sanitize_params("ledger_capacity_exceeded",
                                   {"label": "<script>x</script>"}) is None

    def test_dates_must_be_iso_or_null(self):
        assert api.sanitize_params("date_out_of_period", {
            "start_date": "2026-12-01", "period_start": "2026-12-01",
            "period_end": "2026-12-31"})["start_date"] == "2026-12-01"
        assert api.sanitize_params("date_out_of_period", {
            "start_date": "2026-13-01"}) is None
        assert api.sanitize_params("date_out_of_period", {
            "start_date": "../../etc"}) is None

    def test_reason_code_mapping(self):
        assert api.public_reason_code("科目表不是列表。") == "not_a_list"
        assert api.public_reason_code("快照在读取期间被替换（replaced_between_reads）。") \
            == "replaced_between_reads"
        assert api.public_reason_code("/srv/app/teaching/models.py") is None
        assert api.public_reason_code("SELECT * FROM teaching_casecontent") is None

    def test_unknown_internal_reason_omits_reason_code(self):
        error = api.from_validation_error(ValidationError(
            {"book": ValidationError("/secret/path/x.py", code="ledger_snapshot_damaged",
                                     params={"reason": "/secret/path/x.py"})}))
        assert error.status == 500
        assert error.code == "ledger_snapshot_damaged"
        assert error.params is None
        assert "/secret" not in json.dumps(error.as_body(), ensure_ascii=False)

    def test_messages_are_fixed(self):
        for code, message in api.MESSAGES.items():
            assert message and "{" not in message
        error = api.LedgerApiError(500, "internal_error")
        assert body_of(api.error_response(error))["error"]["message"] == \
            api.MESSAGES["internal_error"]

    def test_error_body_ceiling(self):
        oversized = api.LedgerApiError(
            422, "ledger_capacity_exceeded", field="book",
            params={"scope": "lines", "limit": 20000, "actual": 22001,
                    "end": "2026-12-31", "truncated": True, "label": "分录行"})
        response = api.error_response(oversized)
        assert len(response.content) <= api.MAX_ERROR_BODY_BYTES
        assert response.status_code == 422

    def test_headers(self):
        response = api.error_response(api.LedgerApiError(404, "book_not_found"))
        assert response["Cache-Control"] == "private, no-store"
        assert "Cookie" in response["Vary"]
        assert "ETag" not in response
        assert "Last-Modified" not in response
        assert response["Content-Type"] == "application/json; charset=utf-8"

    def test_existing_vary_is_preserved(self):
        response = HttpResponse("{}")
        response["Vary"] = "Accept-Encoding"
        api._apply_common_headers(response)
        assert "Accept-Encoding" in response["Vary"]
        assert "Cookie" in response["Vary"]


class ResponseByteTests(TransactionTestCase):
    """F09: exact response ceiling and no truncated ledger."""

    def setUp(self):
        self.owner = teacher("api_bytes")
        self.book = chart_case(self.owner, "API-BYTES", TWO_ACCOUNTS, OPENINGS)

    def _read(self, kind="general"):
        book = ledgers.load_book(self.owner, self.book.pk)
        context = api.authorized_context(book)
        arguments = {} if kind != "account" else {"account_code": "1002"}
        return ledgers.ledger_from_context(kind, context, **arguments)

    def test_success_bytes_match_service_serializer(self):
        for kind in ("general", "trial", "account"):
            result = self._read(kind)
            response = api.success_response(kind, result)
            assert response.status_code == 200
            expected = (ledgers.ledger_response_body(result) if kind == "account"
                        else ledgers.strict_response_body(result))
            assert response.content == expected

    def test_exact_ceiling_accepted_and_one_byte_over_rejected(self):
        result = self._read("general")
        base = len(ledgers.strict_response_body(result))
        result["_pad"] = ""
        filler = ledgers.MAX_GL_RESPONSE_BYTES - base
        for _ in range(12):
            result["_pad"] = "a" * max(filler, 0)
            delta = ledgers.MAX_GL_RESPONSE_BYTES - len(ledgers.strict_response_body(result))
            if delta == 0:
                break
            filler += delta
        assert len(ledgers.strict_response_body(result)) == ledgers.MAX_GL_RESPONSE_BYTES
        response = api.success_response("general", result)
        assert response.status_code == 200
        result["_pad"] += "a"
        over = api.success_response("general", result)
        assert over.status_code == 422
        payload = body_of(over)
        assert payload["error"]["code"] == "ledger_capacity_exceeded"
        assert payload["error"]["params"]["scope"] == "response"
        assert payload["error"]["params"]["actual"] == ledgers.MAX_GL_RESPONSE_BYTES + 1

    def test_account_ledger_keeps_default_str(self):
        result = self._read("account")
        body = ledgers.ledger_response_body(result)
        assert b"warnings" in body


class SafetyPathTests(TransactionTestCase):
    """F06/F10: product-level path, query budget and read-only behavior."""

    def setUp(self):
        self.owner = teacher("api_path")
        self.book = chart_case(self.owner, "API-PATH", TWO_ACCOUNTS, OPENINGS)
        from .dynamic_vouchers import create_voucher
        from .test_dynamic_vouchers import payload_for

        create_voucher(self.owner, self.book.pk, uuid4(), payload_for(
            self.book.content_snapshot,
            lines=[{"account": "1002", "debit": "200.00"},
                   {"account": "4001", "credit": "200.00"}]), ready=True)

    def _sql(self, kind="general", **arguments):
        with CaptureQueriesContext(connection) as ctx:
            book = ledgers.load_book(self.owner, self.book.pk)
            context = api.authorized_context(book)
            result = ledgers.ledger_from_context(kind, context, **arguments)
            api.success_response(kind, result)
        return [q["sql"] for q in ctx.captured_queries]

    def test_http_path_uses_five_business_selects(self):
        sql = self._sql("general")
        selects = [statement for statement in sql
                   if statement.strip().upper().startswith("SELECT")]
        assert len(selects) == 5, selects
        assert "LEFT OUTER JOIN" in " ".join(selects).upper()
        size_expression = ("OCTET_LENGTH(accounts)" if connection.vendor == "mysql"
                           else "length(CAST(accounts AS BLOB))")
        assert any(size_expression in statement for statement in selects)

    def test_http_path_matches_public_service_data(self):
        public = ledgers.read_general_ledger(self.owner, self.book.pk)
        book = ledgers.load_book(self.owner, self.book.pk)
        context = api.authorized_context(book)
        internal = ledgers.ledger_from_context("general", context)
        assert internal == public

    def test_trial_and_account_match_public(self):
        book = ledgers.load_book(self.owner, self.book.pk)
        context = api.authorized_context(book)
        assert ledgers.ledger_from_context("trial", context) == \
            ledgers.read_trial_balance(self.owner, self.book.pk)
        book = ledgers.load_book(self.owner, self.book.pk)
        context = api.authorized_context(book)
        assert ledgers.ledger_from_context("account", context, account_code="1002") == \
            ledgers.read_account_ledger(self.owner, self.book.pk, "1002")

    def test_no_write_statements(self):
        sql = self._sql("trial")
        joined = " ".join(sql).upper()
        for verb in ("INSERT", "UPDATE", "DELETE"):
            assert verb not in joined

    def test_snapshot_read_once(self):
        sql = self._sql("general")
        loads = [statement for statement in sql
                 if "FROM teaching_casecontent" in statement and "SELECT " in statement]
        assert len(loads) == 2, loads


class RaceTests(TransactionTestCase):
    """F10: real two-connection races against the product function."""

    def setUp(self):
        self.owner = teacher("api_race")
        self.failure = None

    def _book(self, code, accounts=None):
        return chart_case(self.owner, code, accounts or TWO_ACCOUNTS, OPENINGS)

    def _direct_update(self, snapshot_id, **values):
        encoder = {field: CaseContent._meta.get_field(field).encoder for field in FIELDS}
        assignments = ", ".join(f"{field} = %s" for field in values)
        params = [json.dumps(value, cls=encoder[field]) if not isinstance(value, str)
                  else value for field, value in values.items()]
        with connection.cursor() as cursor:
            cursor.execute(f"UPDATE teaching_casecontent SET {assignments} WHERE id = %s",
                           params + [snapshot_id])

    def _race(self, book, mutate):
        """Probe, then write on a second connection, then the guarded load."""
        probed = threading.Event()
        committed = threading.Event()
        captured = {}

        def reader():
            snapshot = api.read_snapshot_guarded(book)
            captured["first"] = {
                "accounts": len(snapshot.accounts),
                "opening_bytes": len(json.dumps(snapshot.opening_balances)),
            }
            probed.set()
            committed.wait(20)

        thread = threading.Thread(target=reader)
        thread.start()
        assert probed.wait(20), "first probe did not complete"
        mutate()
        committed.set()
        thread.join(20)
        assert not thread.is_alive()
        return captured.get("first")

    def test_a_accounts_over_after_probe(self):
        book = self._book("API-RA")
        big = [{"code": f"C{i:04d}", "name": "备" * 6000, "kind": "asset",
                "normal_side": "debit"} for i in range(300)]
        first = self._race(book, lambda: self._direct_update(book.content_snapshot.pk,
                                                            accounts=big))
        assert first is not None
        with self.assertRaises(ValidationError) as caught:
            api.read_snapshot_guarded(book)
        inner = caught.exception.error_dict["book"][0]
        assert inner.code == "ledger_capacity_exceeded"
        assert inner.params["scope"] == "snapshot_accounts"

    def test_b_total_over_after_probe(self):
        book = self._book("API-RB")
        filler = [{"id": str(uuid4()), "number": f"YW-{i:05d}", "date": "2026-12-05",
                   "kind": "receipt", "description": "说明" * 200, "amount": "1.00"}
                  for i in range(6000)]
        self._race(book, lambda: self._direct_update(book.content_snapshot.pk,
                                                     transactions=filler))
        with self.assertRaises(ValidationError) as caught:
            api.read_snapshot_guarded(book)
        inner = caught.exception.error_dict["book"][0]
        assert inner.code == "ledger_capacity_exceeded"
        assert inner.params["scope"] == "snapshot_total"

    def test_c_deleted_after_probe(self):
        book = self._book("API-RC")

        def delete():
            # 快照被 CaseAssessment / 附件以 PROTECT 引用；先删除依赖行，再删除
            # 快照本身，让受保护读取看不到该行（缺失语义）。SQLite 与 MySQL 均适用。
            snapshot_id = book.content_snapshot.pk
            CaseDocumentAttachment.objects.filter(content_id=snapshot_id).delete()
            CaseAssessment.objects.filter(content_id=snapshot_id).delete()
            CaseContent.objects.filter(pk=snapshot_id).delete()

        self._race(book, delete)
        with self.assertRaises(ValidationError) as caught:
            api.read_snapshot_guarded(book)
        inner = caught.exception.error_dict["book"][0]
        assert inner.code == "book_snapshot_missing"

    def test_d_replaced_with_legal_content(self):
        book = self._book("API-RD")
        replacement = [{"code": f"C{i:04d}", "name": "A" * 40, "kind": "asset",
                        "normal_side": "debit"} for i in range(30)]
        self._race(book, lambda: self._direct_update(book.content_snapshot.pk,
                                                     accounts=replacement))
        snapshot = api.read_snapshot_guarded(book)
        assert len(snapshot.accounts) == 30

    def test_e_other_teacher_over_limit(self):
        from .ledger_api import LedgerApiError

        stranger = teacher("api_race_stranger")
        book = self._book("API-RE", TWO_ACCOUNTS)
        from django.core.exceptions import PermissionDenied

        with self.assertRaises(PermissionDenied):
            ledgers.load_book(stranger, book.pk)

    def test_f_unknown_book(self):
        from django.core.exceptions import PermissionDenied

        with self.assertRaises(PermissionDenied):
            ledgers.load_book(self.owner, uuid4())

    def test_g_both_over_after_probe(self):
        book = self._book("API-RG")
        big = [{"code": f"C{i:04d}", "name": "备" * 6000, "kind": "asset",
                "normal_side": "debit"} for i in range(300)]
        filler = [{"id": str(uuid4()), "number": f"YW-{i:05d}", "date": "2026-12-05",
                   "kind": "receipt", "description": "说明" * 200, "amount": "1.00"}
                  for i in range(6000)]
        self._race(book, lambda: self._direct_update(book.content_snapshot.pk,
                                                     accounts=big, transactions=filler))
        with self.assertRaises(ValidationError) as caught:
            api.read_snapshot_guarded(book)
        inner = caught.exception.error_dict["book"][0]
        assert inner.params["scope"] == "snapshot_accounts"

    def test_h_both_over_at_probe(self):
        big = [{"code": f"C{i:04d}", "name": "备" * 6000, "kind": "asset",
                "normal_side": "debit"} for i in range(300)]
        book = self._book("API-RH")
        content = book.content_snapshot
        filler = [{"id": str(uuid4()), "number": f"YW-{i:05d}", "date": "2026-12-05",
                   "kind": "receipt", "description": "说明" * 200, "amount": "1.00"}
                  for i in range(6000)]
        self._direct_update(content.pk, accounts=big, transactions=filler)
        with self.assertRaises(ValidationError) as caught:
            api.read_snapshot_guarded(book)
        inner = caught.exception.error_dict["book"][0]
        assert inner.params["scope"] == "snapshot_accounts"

    def test_i_snapshot_id_belongs_to_another_book(self):
        """The load binds book_id too, so a swapped id cannot cross books."""
        first = self._book("API-RI1")
        second = self._book("API-RI2")
        with connection.cursor() as cursor:
            cursor.execute("SELECT id FROM teaching_casecontent WHERE book_id = %s",
                           [second.pk.hex])
            foreign_id = cursor.fetchone()[0]
        with connection.cursor() as cursor:
            cursor.execute(api._snapshot_sql(api.LOAD_SQL),
                           [foreign_id, first.pk.hex, ACCOUNT_LIMIT, SNAPSHOT_LIMIT])
            assert cursor.fetchone() is None
        assert api.LOAD_SQL.count("%s") == 4


class InitializationCapacityTests(TransactionTestCase):
    """F04: the write path refuses what the read path would refuse."""

    def setUp(self):
        self.owner = teacher("api_init")

    def _chart(self, count, name_len=4, filler="科"):
        rows = [{"code": "C0000", "name": "根", "kind": "asset",
                 "normal_side": "debit"}]
        rows += [{"code": f"C{i:04d}", "name": filler * name_len, "kind": "asset",
                  "normal_side": "debit", "parent_code": "C0000"}
                 for i in range(1, count)]
        return rows

    def test_rejects_overlong_name(self):
        book_code = "INIT-NAME"
        with self.assertRaises(ValidationError) as caught:
            chart_case(self.owner, book_code, [
                {"code": "1002", "name": "科" * 121, "kind": "asset",
                 "normal_side": "debit"},
                {"code": "4001", "name": "资本", "kind": "equity",
                 "normal_side": "credit"},
            ], [])
        assert "名称" in " ".join(caught.exception.messages)

    def test_rejects_too_many_accounts(self):
        with self.assertRaises(ValidationError) as caught:
            chart_case(self.owner, "INIT-COUNT", self._chart(2001), [])
        assert "2001" in " ".join(caught.exception.messages)

    def test_accepts_boundary(self):
        book = chart_case(self.owner, "INIT-OK", self._chart(2000), [])
        assert len(book.content_snapshot.accounts) == 2000

    def test_rejection_leaves_no_rows(self):
        """No book, no book snapshot, no assessment, no request key survives."""
        from .models import AccountingBook, CaseAssessment, CaseContent as Content

        before_book = AccountingBook.objects.count()
        before_book_content = Content.objects.filter(book__isnull=False).count()
        # 草稿侧的 CaseAssessment 由 chart_case 在初始化前创建，只统计绑定到账套的
        before_assessment = CaseAssessment.objects.filter(
            content__book__isnull=False).count()
        with self.assertRaises(ValidationError):
            chart_case(self.owner, "INIT-ATOMIC", self._chart(2001), [])
        assert AccountingBook.objects.count() == before_book, (
            AccountingBook.objects.count(), before_book)
        assert Content.objects.filter(book__isnull=False).count() == before_book_content, (
            Content.objects.filter(book__isnull=False).count(), before_book_content)
        assert CaseAssessment.objects.filter(
            content__book__isnull=False).count() == before_assessment

    def test_replay_of_existing_key_is_not_rechecked(self):
        """An existing book replays without re-running the new capacity check."""
        from .accounting_books import initialize_book
        from .models import CaseResource, Case

        book = chart_case(self.owner, "INIT-REPLAY", self._chart(20), [])
        resource = CaseResource.objects.get(code="INIT-REPLAY")
        # Raising the stored payload above the ceiling must not break replay.
        content = book.content_snapshot
        big = self._chart(200, 3000)
        encoder = Content_encoder = CaseContent._meta.get_field("accounts").encoder
        with connection.cursor() as cursor:
            cursor.execute("UPDATE teaching_casecontent SET accounts = %s WHERE id = %s",
                           [json.dumps(big, cls=encoder), content.pk])
        again = initialize_book(self.owner, resource.pk, book.request_key,
                                draft_revision=resource.revision)
        assert again.pk == book.pk


class RedactionTests(TransactionTestCase):
    """R2-F01: a 500-class error publishes the minimum diagnostic only.

    The service-side `ValidationError` contract is untouched; only the HTTP
    projection is narrowed. Every case below is asserted on the real
    `from_validation_error` + `error_response` pair, not on a stub.
    """

    def setUp(self):
        self.owner = teacher("api_redact")
        self.book = chart_case(self.owner, "API-REDACT", TWO_ACCOUNTS, OPENINGS)

    def _public(self, code, params, message="内部细节"):
        error = api.from_validation_error(
            ValidationError({"book": ValidationError(message, code=code, params=params)}))
        response = api.error_response(error)
        return error, response, body_of(response)

    def _assert_no_amounts(self, text, amounts):
        for amount in amounts:
            assert amount not in text, (amount, text)

    def test_unbalanced_voucher_hides_amounts_and_identity(self):
        """真实不平衡凭证经完整安全路径后不公开借、贷、差额及凭证身份。

        服务层 `create_voucher` 会在写入前拒绝不平凭证，因此这里按
        `test_dynamic_general.make_voucher` 的方式直接建 ready 凭证，
        模拟历史遗留/直改库造成的不平衡数据。
        """
        from datetime import date
        from decimal import Decimal

        from .dynamic_ledgers import read_general_ledger
        from .models import DynamicVoucher, DynamicVoucherLine

        voucher = DynamicVoucher.objects.create(
            book=self.book, number="YW-007", date=date(2026, 12, 9),
            business_id=uuid4(), memo="不平凭证",
            status=DynamicVoucher.Status.READY, revision=1,
            request_key=uuid4(), creation_fingerprint="0" * 64)
        DynamicVoucherLine.objects.bulk_create([
            DynamicVoucherLine(voucher=voucher, position=1, account_code="1002",
                               debit=Decimal("12345.67")),
            DynamicVoucherLine(voucher=voucher, position=2, account_code="4001",
                               credit=Decimal("12000.00")),
        ])
        with self.assertRaises(ValidationError) as caught:
            read_general_ledger(self.owner, self.book.pk)
        inner = caught.exception.error_dict["book"][0]
        assert inner.code == "ledger_unbalanced_voucher"
        # 服务层契约未变：原始 params 仍带核算细节
        assert inner.params["debit"] == "12345.67"
        assert inner.params["difference"] == "345.67"

        error = api.from_validation_error(caught.exception)
        response = api.error_response(error)
        payload = body_of(response)
        assert response.status_code == 500
        assert payload["error"]["code"] == "ledger_unbalanced_voucher"
        assert payload["error"]["params"] is None
        text = response.content.decode("utf-8")
        self._assert_no_amounts(text, ["12345.67", "12000.00", "345.67"])
        assert str(inner.params["voucher"]) not in text
        assert set(payload["error"]) == {"code", "message", "field", "params"}

    def test_overflow_hides_boundary_amount(self):
        from .dynamic_ledgers import MAX_LEDGER_CENTS, serialize_cents

        with self.assertRaises(ValidationError) as caught:
            serialize_cents(MAX_LEDGER_CENTS + 1)
        inner = caught.exception.error_dict["book"][0]
        assert inner.code == "ledger_overflow"
        error, response, payload = self._public(inner.code, inner.params)
        assert response.status_code == 500
        assert payload["error"]["params"] is None
        text = response.content.decode("utf-8")
        self._assert_no_amounts(text, [str(MAX_LEDGER_CENTS),
                                       str(MAX_LEDGER_CENTS + 1)])

    def test_internal_closure_hides_failed_checks(self):
        _, response, payload = self._public("ledger_internal_inconsistency", {
            "failed_checks": [{"check": "closing_identity", "expected": 100,
                               "actual": 101}],
            "voucher_source_identity": "abc123", "expected": 100, "actual": 101})
        assert response.status_code == 500
        assert payload["error"]["code"] == "ledger_internal_inconsistency"
        assert payload["error"]["params"] is None
        text = response.content.decode("utf-8")
        self._assert_no_amounts(text, ["closing_identity", "abc123", "101"])

    def test_raw_text_path_sql_and_free_form_are_not_echoed(self):
        secrets = ["/srv/app/teaching/models.py", "SELECT * FROM teaching_casecontent",
                   "Traceback (most recent call last)", "password=hunter2",
                   "csrfmiddlewaretoken=abc", "sessionid=deadbeef"]
        for secret in secrets:
            error, response, payload = self._public("ledger_snapshot_damaged",
                                                    {"reason": secret}, message=secret)
            text = response.content.decode("utf-8")
            assert secret not in text, secret
            assert payload["error"]["params"] is None

    def test_huge_integers_are_dropped(self):
        """10^40 与更大整数不得作为 limit/actual 出现在任何公共响应。

        对 422 容量错误，limit/actual 是容量计数而非核算金额，允许公开；
        但只有与 scope 期望上限一致才保留，两者不符时一并剔除。
        对 500 类错误，一律剔除。
        """
        for huge in (10 ** 40, 10 ** 60):
            for scope, limit in api.SCOPE_LIMITS.items():
                _, _, payload = self._public("ledger_capacity_exceeded", {
                    "scope": scope, "limit": huge, "actual": huge,
                    "end": None, "truncated": False,
                    "label": api.SCOPE_LABELS[scope]})
                params = payload["error"]["params"]
                # limit/actual 被剔除，其余合法容量诊断保留
                assert params == {"scope": scope, "end": None, "truncated": False,
                                  "label": api.SCOPE_LABELS[scope]}
                text = json.dumps(payload, ensure_ascii=False)
                assert str(huge) not in text
                assert str(limit) not in text
            for code in ("ledger_overflow", "ledger_internal_inconsistency"):
                _, response, payload = self._public(code, {"limit": huge,
                                                           "actual": huge})
                assert payload["error"]["params"] is None
                assert str(huge) not in response.content.decode("utf-8")

    def test_lone_surrogate_is_structured_and_not_echoed(self):
        _, response, payload = self._public("ledger_snapshot_damaged",
                                            {"reason": "A\ud800"},
                                            message="坏字符 \ud800")
        assert response.status_code == 500
        assert payload["error"]["code"] == "ledger_snapshot_damaged"
        assert payload["error"]["params"] is None
        assert response.content.decode("utf-8", "replace").count("\ud800") == 0

    def test_arbitrary_field_and_fields_injection(self):
        injected = {"<script>alert(1)</script>": {"code": "x", "message": "y"}}
        error = api.from_validation_error(ValidationError("任意文本"))
        assert error.code == "internal_error" and error.params is None
        error = api.LedgerApiError(400, "invalid_parameters", fields=injected)
        payload = body_of(api.error_response(error))
        # 3B-2H-I2 (F01-A): 任意 fields 键被整份丢弃，既不回显键也不 500
        assert payload["error"]["code"] == "invalid_parameters"
        assert payload["error"]["params"] is None
        assert "fields" not in payload["error"]
        # 已登记的参数键走固定词表，message 由产品重建
        registered = api.LedgerApiError(
            400, "invalid_parameters",
            fields={"start_date": {"code": "duplicate_parameter",
                                   "message": "任意用户文案"}})
        payload = body_of(api.error_response(registered))
        assert payload["error"]["fields"] == {
            "start_date": {"code": "duplicate_parameter",
                           "message": "参数 start_date 重复提供。"}}
        assert "任意用户文案" not in json.dumps(payload, ensure_ascii=False)

    def test_unknown_reason_code_omits_params(self):
        _, response, payload = self._public("ledger_snapshot_damaged",
                                            {"reason": "某个未登记的内部原因"})
        assert payload["error"]["code"] == "ledger_snapshot_damaged"
        assert payload["error"]["params"] is None
        assert response.status_code == 500

    def test_approved_reason_codes_still_published(self):
        for reason, expected in (
                ("快照在读取期间被替换（replaced_between_reads）。",
                 "replaced_between_reads"),
                ("科目名称无效：too_many_chars。", "too_many_chars"),
                ("科目表不是列表。", "not_a_list")):
            _, _, payload = self._public("ledger_snapshot_damaged", {"reason": reason})
            assert payload["error"]["params"] == {"reason_code": expected}

    def test_capacity_422_keeps_all_fields(self):
        for scope, limit in api.SCOPE_LIMITS.items():
            params = {"scope": scope, "limit": limit, "actual": limit + 1,
                      "end": "2026-12-31", "truncated": True,
                      "label": api.SCOPE_LABELS[scope]}
            error = api.from_validation_error(ValidationError({"book": ValidationError(
                "x", code="ledger_capacity_exceeded", params=params)}))
            response = api.error_response(error)
            assert response.status_code == 422
            body = body_of(response)
            assert body["error"]["params"] == params

    def test_serialisation_failure_degrades_to_minimal_body(self):
        """投影阶段抛任何异常都必须降级，而不是冒泡成框架 500 页。"""
        error = api.LedgerApiError(422, "ledger_capacity_exceeded",
                                   params={"scope": "accounts"})

        # 1) as_body 自身抛 TypeError
        with mock.patch.object(api.LedgerApiError, "as_body",
                               side_effect=TypeError("boom")):
            response = api.error_response(error)
        payload = body_of(response)
        assert response.status_code == 500
        assert payload["error"]["code"] == "internal_error"
        assert payload["error"]["params"] is None
        assert "boom" not in response.content.decode("utf-8")

        # 2) as_body 返回不可 JSON 化的结构（非 TypeError，走同一降级）
        with mock.patch.object(api.LedgerApiError, "as_body",
                               side_effect=RuntimeError("unexpected")):
            response = api.error_response(error)
        assert response.status_code == 500
        assert body_of(response)["error"]["code"] == "internal_error"

        # 3) 缓存响应头在降级响应上仍然保留
        assert response["Cache-Control"] == "private, no-store"
        assert "Cookie" in response["Vary"]

        # 4) 直接构造的对象本身也已被投影，不再以 500 收场
        class Opaque:
            pass

        projected = api.error_response(api.LedgerApiError(
            422, "ledger_capacity_exceeded",
            params={"scope": "accounts", "limit": Opaque()}))
        assert projected.status_code == 422
        assert "Opaque" not in projected.content.decode("utf-8")

    def test_error_body_ceiling_degrades_to_minimal_body(self):
        """16 KiB 上限分支：用受控替身构造超限 body，验证降级不改用原始字段。"""
        oversized_body = {"error": {
            "code": "invalid_parameters",
            "message": api.MESSAGES["invalid_parameters"],
            "field": None,
            "params": None,
            "fields": {"start_date": {
                "code": "duplicate_parameter",
                "message": "参数 start_date 重复提供。" * 700}},
        }}
        raw = json.dumps(oversized_body, ensure_ascii=False).encode("utf-8")
        assert len(raw) > api.MAX_ERROR_BODY_BYTES

        error = api.LedgerApiError(400, "invalid_parameters")
        with mock.patch.object(api.LedgerApiError, "as_body",
                               return_value=oversized_body):
            response = api.error_response(error)
        payload = body_of(response)
        assert response.status_code == 500
        assert payload["error"]["code"] == "internal_error"
        assert payload["error"]["params"] is None
        assert len(response.content) <= api.MAX_ERROR_BODY_BYTES
        # 降级体不得复用原始超长字段
        assert "duplicate_parameter" not in response.content.decode("utf-8")
        assert response["Cache-Control"] == "private, no-store"
        assert "Cookie" in response["Vary"]


class BackendGuardTests(TransactionTestCase):
    """R2-F02: an unsupported database backend is refused before any SQL."""

    def setUp(self):
        self.owner = teacher("api_vendor")
        self.book = chart_case(self.owner, "API-VENDOR", TWO_ACCOUNTS, OPENINGS)

    def test_sqlite_read_still_works(self):
        snapshot = api.read_snapshot_guarded(self.book)
        assert len(snapshot.accounts) == len(TWO_ACCOUNTS)
        assert connection.vendor in api.SUPPORTED_VENDORS
        assert api.SUPPORTED_VENDORS == frozenset({"sqlite", "mysql"})

    def test_non_sqlite_vendor_is_refused_with_zero_snapshot_sql(self):
        class VendorProxy:
            vendor = "postgresql"

            def __getattr__(self, name):
                return getattr(connection, name)

        with CaptureQueriesContext(connection) as ctx:
            with mock.patch.object(api, "connection", VendorProxy()):
                with self.assertRaises(ValidationError) as caught:
                    api.read_snapshot_guarded(self.book)
        inner = caught.exception.error_dict["book"][0]
        assert inner.code == api.UNSUPPORTED_BACKEND_CODE
        assert inner.params is None
        assert ctx.captured_queries == []

        response = api.error_response(api.from_validation_error(caught.exception))
        payload = body_of(response)
        assert response.status_code == 500
        assert payload["error"]["code"] == "internal_error"
        assert payload["error"]["params"] is None
        text = response.content.decode("utf-8")
        for marker in ("postgresql", "length(CAST", "teaching_casecontent",
                       "psycopg", "Traceback"):
            assert marker not in text

    def test_vendor_refusal_does_not_fall_back_to_orm(self):
        """拒绝后不得有任何 ORM 快照读取（无容量保护的路径）。"""
        class VendorProxy:
            vendor = "postgresql"

            def __getattr__(self, name):
                return getattr(connection, name)

        with CaptureQueriesContext(connection) as ctx:
            with mock.patch.object(api, "connection", VendorProxy()):
                with self.assertRaises(ValidationError) as caught:
                    api.authorized_context(self.book)
        inner = caught.exception.error_dict["book"][0]
        assert inner.code == api.UNSUPPORTED_BACKEND_CODE
        assert inner.params is None
        assert not [q for q in ctx.captured_queries
                    if "teaching_casecontent" in q["sql"]]

    def test_snapshot_sql_keeps_sqlite_template_and_translates_for_mysql(self):
        """`_snapshot_sql` must only rewrite the byte-count expression, never bindings."""
        expected = {
            "sqlite": (api.PROBE_SQL, api.LOAD_SQL),
            "mysql": (
                api.PROBE_SQL.replace("length(CAST(company AS BLOB))", "OCTET_LENGTH(company)")
                .replace("length(CAST(accounts AS BLOB))", "OCTET_LENGTH(accounts)")
                .replace("length(CAST(opening_balances AS BLOB))", "OCTET_LENGTH(opening_balances)")
                .replace("length(CAST(transactions AS BLOB))", "OCTET_LENGTH(transactions)")
                .replace("length(CAST(source_documents AS BLOB))", "OCTET_LENGTH(source_documents)"),
                api.LOAD_SQL.replace(", ".join(FIELDS), ", ".join(f"CAST({field} AS BINARY)" for field in FIELDS))
                .replace("length(CAST(company AS BLOB))", "OCTET_LENGTH(company)")
                .replace("length(CAST(accounts AS BLOB))", "OCTET_LENGTH(accounts)")
                .replace("length(CAST(opening_balances AS BLOB))", "OCTET_LENGTH(opening_balances)")
                .replace("length(CAST(transactions AS BLOB))", "OCTET_LENGTH(transactions)")
                .replace("length(CAST(source_documents AS BLOB))", "OCTET_LENGTH(source_documents)"),
            ),
        }[connection.vendor]
        assert (api._snapshot_sql(api.PROBE_SQL), api._snapshot_sql(api.LOAD_SQL)) == expected
        probe, load = expected
        assert probe.count("%s") == api.PROBE_SQL.count("%s")
        assert load.count("%s") == api.LOAD_SQL.count("%s") == 4
        if connection.vendor == "mysql":
            for statement in (probe, load):
                assert statement.count(" AS BINARY)") == (0 if statement is probe else len(FIELDS))
                assert " AS BLOB" not in statement
                assert "length(" not in statement
                for field in FIELDS:
                    assert statement.count(f"OCTET_LENGTH({field})") == (
                        2 if field == "accounts" or statement is probe else 1)
        else:
            assert (probe, load) == (api.PROBE_SQL, api.LOAD_SQL)


class FieldAllowlistTests(TransactionTestCase):
    """R2A-F01-A: `field` / `fields` are a closed vocabulary (3B-2H-I2).

    3B-2H-I1-R2-A §3.6 showed `field` and `fields` echoed whatever the service
    (or a caller-built `LedgerApiError`) put there. These cases pin the closing
    of that path for both `from_validation_error` and direct construction.
    """

    def _body(self, error):
        response = api.error_response(error)
        return response, body_of(response)

    def test_public_field_vocabulary(self):
        assert api.PUBLIC_FIELD_NAMES == frozenset(
            {"book", "account_code", "start_date", "end_date", "parameters"})
        for name in api.PUBLIC_FIELD_NAMES:
            assert api.public_field(name) == name

    def test_dangerous_field_becomes_null(self):
        payloads = ["/srv/app/teaching/models.py", "../../etc/passwd",
                    "<script>alert(1)</script>", "a" * 4000,
                    "SELECT * FROM teaching_casecontent", "\ud800",
                    "Book", "BOOK", "book ", ""]
        for name in payloads:
            exc = ValidationError({name: ValidationError("x", code="ledger_overflow")})
            error = api.from_validation_error(exc)
            response, body = self._body(error)
            assert body["error"]["field"] is None, name
            text = response.content.decode("utf-8", "replace")
            assert name not in text or name == ""

    def test_real_service_fields_survive(self):
        cases = [
            ("book", "ledger_snapshot_damaged", {"reason": "科目表不是列表。"}, 500),
            ("book", "ledger_capacity_exceeded",
             {"scope": "accounts", "limit": 2000, "actual": 2001, "end": None,
              "truncated": False, "label": "科目数量"}, 422),
            ("account_code", "account_not_found", None, 400),
            ("account_code", "account_not_postable", None, 422),
            ("start_date", "date_invalid", {"field": "start_date"}, 400),
            ("end_date", "date_range_invalid",
             {"start_date": "2026-12-31", "end_date": "2026-12-01"}, 400),
        ]
        for field, code, params, status in cases:
            exc = ValidationError({field: ValidationError("x", code=code,
                                                          params=params)})
            response, body = self._body(api.from_validation_error(exc))
            assert response.status_code == status, (code, response.status_code)
            assert body["error"]["field"] == field, (code, body["error"]["field"])

    def test_nested_fields_arbitrary_keys_dropped(self):
        error = api.LedgerApiError(400, "invalid_parameters", fields={
            "arbitrary_key": {"code": "duplicate_parameter", "message": "x"},
            "<script>": {"code": "value_too_long", "message": "y"},
            "start_date": {"code": "unknown_kind", "message": "z"},
            "end_date": {"code": "duplicate_parameter", "message": "用户文案" * 200},
        })
        response, body = self._body(error)
        assert response.status_code == 400
        assert body["error"]["fields"] == {
            "end_date": {"code": "duplicate_parameter",
                         "message": "参数 end_date 重复提供。"}}
        text = response.content.decode("utf-8")
        for marker in ("arbitrary_key", "<script>", "unknown_kind", "用户文案"):
            assert marker not in text

    def test_nested_fields_rejects_non_dict(self):
        for bad in ({"start_date": "x"}, {"start_date": ["a"]},
                    {"start_date": {"code": ["x"]}}, {"start_date": None}, "text",
                    ["a"], None):
            error = api.LedgerApiError(400, "invalid_parameters", fields=bad)
            response, body = self._body(error)
            assert response.status_code == 400
            assert "fields" not in body["error"]

    def test_500_never_publishes_fields(self):
        for code in ("ledger_snapshot_damaged", "ledger_damaged_voucher",
                     "ledger_unbalanced_voucher", "ledger_overflow",
                     "ledger_internal_inconsistency", "internal_error"):
            error = api.LedgerApiError(500, code, fields={
                "start_date": {"code": "duplicate_parameter", "message": "x"}})
            response, body = self._body(error)
            assert response.status_code == 500
            assert "fields" not in body["error"], code

    def test_direct_construction_is_projected(self):
        error = api.LedgerApiError(
            422, "ledger_capacity_exceeded", field="/etc/passwd",
            params={"scope": "accounts", "limit": 2000, "actual": 2001,
                    "path": "/etc/passwd", "sql": "SELECT 1"},
            fields={"k": {"code": "duplicate_parameter", "message": "m"}})
        response, body = self._body(error)
        assert response.status_code == 422
        assert body["error"]["field"] is None
        assert body["error"]["params"] == {"scope": "accounts", "limit": 2000,
                                           "actual": 2001}
        text = response.content.decode("utf-8")
        for marker in ("/etc/passwd", "SELECT 1"):
            assert marker not in text

    def test_unknown_code_and_status_are_normalised(self):
        response, body = self._body(api.LedgerApiError(200, "no_such_code"))
        assert response.status_code == 500
        assert body["error"]["code"] == "internal_error"
        assert body["error"]["message"] == api.MESSAGES["internal_error"]
        # 已登记的错误码使用登记状态，调用方无法伪造 200
        response, body = self._body(api.LedgerApiError(200, "ledger_capacity_exceeded",
                                                        params={"scope": "accounts"}))
        assert response.status_code == 422

    def test_approved_reason_codes_and_position_preserved(self):
        exc = ValidationError({"book": ValidationError(
            "x", code="ledger_damaged_voucher",
            params={"reason": "分录行数超过 30 行上限。", "position": 31,
                    "limit": 30, "actual": 12, "voucher": "0" * 32})})
        response, body = self._body(api.from_validation_error(exc))
        assert response.status_code == 500
        params = body["error"]["params"]
        assert params["position"] == 31 and params["limit"] == 30
        assert params["actual"] == 12
        assert "voucher" not in params
        assert "0" * 32 not in response.content.decode("utf-8")


class GuardStatusNormalisationTests(TransactionTestCase):
    """3B-2H-A-R1 F01: a public code's status is not the caller's to choose.

    `invalid_parameters`, `not_authenticated`, `book_not_found` and
    `method_not_allowed` used to live only in `MESSAGES`, so `error_response`
    found no registered status for them and published whatever `status` the
    caller passed. Four guards × seven forged statuses are pinned here, plus
    the regression that every other registered code already held.
    """

    GUARDS = {
        "invalid_parameters": 400,
        "not_authenticated": 401,
        "book_not_found": 404,
        "method_not_allowed": 405,
    }
    FORGED = (200, 204, 302, 403, 404, 422, 500)

    def _response(self, error):
        response = api.error_response(error)
        return response, body_of(response)

    def test_every_guard_ignores_the_supplied_status(self):
        """28 combinations: 4 guards × 7 forged statuses."""
        checked = 0
        for code, declared in self.GUARDS.items():
            for forged in self.FORGED:
                response, body = self._response(api.LedgerApiError(forged, code))
                assert response.status_code == declared, (code, forged)
                assert body["error"]["code"] == code, (code, forged)
                assert body["error"]["message"] == api.MESSAGES[code]
                checked += 1
        assert checked == 28

    def test_guard_codes_are_registered(self):
        """The status table is the single source of truth for all four guards."""
        for code, declared in self.GUARDS.items():
            assert api.ERROR_STATUS[code][0] == declared, code
            assert api.ERROR_STATUS[code][1] == code, code

    def test_registered_codes_win_over_a_forged_200(self):
        for code, (declared, _alias) in api.ERROR_STATUS.items():
            response, body = self._response(api.LedgerApiError(200, code))
            assert response.status_code == declared, code
            assert body["error"]["code"] == code, code

    def test_unknown_code_degrades_to_500_internal_error(self):
        for forged in self.FORGED:
            response, body = self._response(api.LedgerApiError(forged, "no_such_code"))
            assert response.status_code == 500, forged
            assert body["error"]["code"] == "internal_error"
            assert body["error"]["message"] == api.MESSAGES["internal_error"]

    def test_method_not_allowed_keeps_allow_header(self):
        """Normalising the status must not drop `Allow: GET`."""
        response, _body = self._response(
            api.LedgerApiError(200, "method_not_allowed", headers={"Allow": "GET"}))
        assert response.status_code == 405
        assert response["Allow"] == "GET"

    def test_guard_responses_keep_cache_headers(self):
        for code in self.GUARDS:
            response, _body = self._response(api.LedgerApiError(200, code))
            assert response["Cache-Control"] == "private, no-store", code
            assert "Cookie" in response["Vary"], code


# Real MySQL coverage for the translated snapshot SQL. Defined only when the
# suite runs against MySQL so the default SQLite suite neither skips nor
# substitutes a mock for the backend behavior.
if connection.vendor == "mysql":
    class MySQLSnapshotSqlTests(TransactionTestCase):
        def setUp(self):
            self.owner = teacher("api_mysql_sql")
            self.book = chart_case(self.owner, "API-MYSQL-SQL", TWO_ACCOUNTS, OPENINGS)

        def _probe(self):
            with connection.cursor() as cursor:
                cursor.execute(api._snapshot_sql(api.PROBE_SQL), [self.book.pk.hex])
                return cursor.fetchone()

        def test_probe_and_load_use_mysql_stored_byte_lengths(self):
            row = self._probe()
            self.assertIsNotNone(row)
            row_id = row[0]
            per_field = dict(zip(FIELDS, row[1:1 + len(FIELDS)]))
            total = row[-1]
            self.assertEqual(total, sum(per_field.values()))
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT " + ", ".join(f"OCTET_LENGTH({field})" for field in FIELDS)
                    + " FROM teaching_casecontent WHERE id = %s", [row_id])
                direct = cursor.fetchone()
            self.assertEqual(tuple(per_field[field] for field in FIELDS), tuple(direct))
            snapshot = api.read_snapshot_guarded(self.book)
            self.assertEqual(snapshot.accounts[0]["name"], "银行存款")
            with connection.cursor() as cursor:
                cursor.execute(api._snapshot_sql(api.LOAD_SQL),
                               [row_id, self.book.pk.hex, per_field["accounts"], total])
                loaded = cursor.fetchone()
            self.assertIsNotNone(loaded)
            self.assertEqual(json.loads(loaded[1]) if isinstance(loaded[1], (str, bytes)) else loaded[1],
                             snapshot.accounts)

        def test_load_predicates_enforce_exact_boundary(self):
            row = self._probe()
            row_id = row[0]
            per_field = dict(zip(FIELDS, row[1:1 + len(FIELDS)]))
            total = row[-1]
            sql = api._snapshot_sql(api.LOAD_SQL)
            for account_limit, total_limit, expected in (
                (per_field["accounts"], total, True),
                (per_field["accounts"] - 1, total, False),
                (per_field["accounts"], total - 1, False),
            ):
                with connection.cursor() as cursor:
                    cursor.execute(sql, [row_id, self.book.pk.hex, account_limit, total_limit])
                    self.assertEqual(cursor.fetchone() is not None, expected)

        def test_utf8_and_json_null_payloads(self):
            content = self.book.content_snapshot
            accounts = [
                {"code": "1002", "name": "银行存款\U00020000", "kind": "asset",
                 "normal_side": "debit", "parent_code": None},
                {"code": "4001", "name": "实收资本", "kind": "equity",
                 "normal_side": "credit", "parent_code": None},
            ]
            with connection.cursor() as cursor:
                cursor.execute("UPDATE teaching_casecontent SET accounts = %s WHERE id = %s",
                               [json.dumps(accounts, ensure_ascii=False), content.pk])
            snapshot = api.read_snapshot_guarded(self.book)
            self.assertEqual(snapshot.accounts[0]["name"], "银行存款\U00020000")
            self.assertIsNone(snapshot.accounts[0]["parent_code"])
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT OCTET_LENGTH(JSON_EXTRACT(accounts, '$[0].name')), "
                    "CHAR_LENGTH(JSON_UNQUOTE(JSON_EXTRACT(accounts, '$[0].name'))), "
                    "JSON_TYPE(JSON_EXTRACT(accounts, '$[0].parent_code')) "
                    "FROM teaching_casecontent WHERE id = %s", [content.pk])
                name_bytes, name_chars, null_type = cursor.fetchone()
            # 4 Chinese characters (3 UTF-8 bytes each) + 1 four-byte character.
            self.assertEqual(name_chars, 5)
            self.assertEqual(name_bytes, 18)
            self.assertEqual(null_type, "NULL")
            self.assertGreater(self._probe()[2], 0)

        def test_sql_null_length_semantics_match_sqlite(self):
            with connection.cursor() as cursor:
                cursor.execute("SELECT OCTET_LENGTH(NULL), (OCTET_LENGTH(NULL) <= %s)",
                               [SNAPSHOT_LIMIT])
                length, predicate = cursor.fetchone()
            self.assertIsNone(length)
            self.assertIsNone(predicate)

        def test_over_ceiling_chinese_accounts_rejected_at_probe(self):
            content = self.book.content_snapshot
            big = [{"code": f"C{i:04d}", "name": "备" * 6000, "kind": "asset",
                    "normal_side": "debit"} for i in range(300)]
            with connection.cursor() as cursor:
                cursor.execute("UPDATE teaching_casecontent SET accounts = %s WHERE id = %s",
                               [json.dumps(big, ensure_ascii=False), content.pk])
            with self.assertRaises(ValidationError) as caught:
                api.read_snapshot_guarded(self.book)
            inner = caught.exception.error_dict["book"][0]
            self.assertEqual(inner.code, "ledger_capacity_exceeded")
            self.assertEqual(inner.params["scope"], "snapshot_accounts")
