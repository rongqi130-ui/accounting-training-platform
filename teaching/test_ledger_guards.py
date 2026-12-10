"""Shared guard tests for the ledger safety layer (3B-2H-I1, F02/F03/F04/F05).

The storage paths are exercised against a real file-backed SQLite database so
the probe and the guarded load run under the same engine behavior a request
would see. Capacity fixtures adjust bytes directly in the database: they are
artificial capacity cases, kept apart from the legal-write cases that go through
`initialize_book`.
"""
import json
import tempfile
from pathlib import Path
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.test import TransactionTestCase

from .ledger_guards import (
    MAX_ACCOUNT_NAME_CHARS, MAX_ACCOUNT_NAME_UTF8_BYTES, MAX_ACCOUNTS_STORAGE_BYTES,
    MAX_SNAPSHOT_STORAGE_BYTES, account_name_problem, check_account_name,
    check_snapshot_storage, json_storage_bytes, snapshot_storage_bytes,
)
from .ledger_api import (
    LOAD_SQL, PROBE_SQL, GuardedSnapshot, authorized_context, read_snapshot_guarded,
)
from .models import CaseContent
from .test_accounting_books import teacher as teacher_user
from .test_dynamic_general import chart_case


def error_of(exc):
    field = next(iter(exc.error_dict))
    inner = exc.error_dict[field][0]
    return field, inner.code, inner.params


class AccountNameGuardTests(TransactionTestCase):
    """F02: one name rule for every writer."""

    def test_ascii_boundary(self):
        assert check_account_name("A" * MAX_ACCOUNT_NAME_CHARS) is None
        assert check_account_name("A" * (MAX_ACCOUNT_NAME_CHARS + 1)) == "too_many_chars"

    def test_chinese_boundary(self):
        assert check_account_name("科" * MAX_ACCOUNT_NAME_CHARS) is None
        assert check_account_name("科" * (MAX_ACCOUNT_NAME_CHARS + 1)) == "too_many_chars"

    def test_four_byte_boundary(self):
        """120 four-byte characters are exactly 480 bytes and still accepted."""
        name = "\U00020000" * MAX_ACCOUNT_NAME_CHARS
        assert len(name.encode("utf-8")) == MAX_ACCOUNT_NAME_UTF8_BYTES
        assert check_account_name(name) is None
        assert check_account_name("\U00020000" * (MAX_ACCOUNT_NAME_CHARS + 1)) == "too_many_chars"

    def test_byte_ceiling_is_redundant_under_char_ceiling(self):
        """No name within 120 characters can exceed 480 bytes."""
        for width in (1, 3, 4):
            char = {1: "A", 3: "科", 4: "\U00020000"}[width]
            name = char * MAX_ACCOUNT_NAME_CHARS
            assert len(name.encode("utf-8")) <= MAX_ACCOUNT_NAME_UTF8_BYTES
            assert check_account_name(name) is None

    def test_blank_and_non_string(self):
        for value in ("", " " * 12, "\t\n", None, 42, [], {}):
            assert check_account_name(value) == "blank"

    def test_quotes_backslashes_and_controls(self):
        for value in ('银行"存款"\\科目', '"' * 120, "\\" * 120, "科目\t换行\n回车\r区"):
            assert check_account_name(value) is None

    def test_lone_surrogate_is_structured_not_crash(self):
        assert check_account_name("\ud800") == "invalid_unicode"
        assert check_account_name("A" + "\udfff") == "invalid_unicode"

    def test_names_are_never_rewritten(self):
        name = "  " + "A" * 118
        assert check_account_name(name) is None
        assert name == "  " + "A" * 118

    def test_account_name_problem_reports_code(self):
        assert account_name_problem([{"code": "1002", "name": "银行"}]) is None
        assert account_name_problem([{"code": "1002", "name": "A" * 200}]) == (
            "1002", "too_many_chars")
        assert account_name_problem({"bad": "container"}) == ("", "not_a_list")
        assert account_name_problem(["not a row"]) == ("", "invalid_account_row")


class StorageMeasurementTests(TransactionTestCase):
    """F02/F05: predicted bytes must equal what SQLite actually stores."""

    def setUp(self):
        self.owner = teacher_user("guard_measure")
        self.book = chart_case(self.owner, "GS-MEASURE", [
            {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit"},
            {"code": "4001", "name": "实收资本", "kind": "equity",
             "normal_side": "credit"},
        ], [])

    def _stored(self):
        snapshot_id = self.book.content_snapshot.pk
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT " + ", ".join(f"length(CAST({field} AS BLOB))"
                                      for field in ("company", "accounts",
                                                    "opening_balances", "transactions",
                                                    "source_documents"))
                + " FROM teaching_casecontent WHERE id = %s", [snapshot_id])
            return cursor.fetchone()

    def test_prediction_equals_storage(self):
        snapshot = self.book.content_snapshot
        values = {field: getattr(snapshot, field)
                  for field in ("company", "accounts", "opening_balances",
                                "transactions", "source_documents")}
        per_field, total = snapshot_storage_bytes(values)
        stored = self._stored()
        assert tuple(per_field[field] for field in
                     ("company", "accounts", "opening_balances", "transactions",
                      "source_documents")) == stored
        assert total == sum(stored)

    def test_storage_is_escaped_not_compact(self):
        """Non-ASCII names are stored escaped, so storage exceeds a compact dump."""
        snapshot = self.book.content_snapshot
        compact = len(json.dumps(snapshot.accounts, ensure_ascii=False,
                                 separators=(",", ":")).encode("utf-8"))
        stored = json_storage_bytes(snapshot.accounts, "accounts")
        assert stored > compact

    def test_storage_ceiling_order(self):
        assert check_snapshot_storage({
            "company": {}, "accounts": [], "opening_balances": [],
            "transactions": [], "source_documents": []}) is None
        scope, limit, actual = check_snapshot_storage({
            "company": {}, "accounts": [{"name": "x" * 100}] * 1,
            "opening_balances": [], "transactions": [], "source_documents": []}) or (None, None, None)
        assert scope is None


class GuardedSnapshotTests(TransactionTestCase):
    """F05: probe then predicate-guarded load, with no unguarded fallback."""

    def setUp(self):
        self.owner = teacher_user("guard_snapshot")
        self.book = chart_case(self.owner, "GS-SNAP", [
            {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit"},
            {"code": "4001", "name": "实收资本", "kind": "equity",
             "normal_side": "credit"},
        ], [{"account": "1002", "debit": "100.00"},
            {"account": "4001", "credit": "100.00"}])

    def _set_accounts(self, accounts):
        content = self.book.content_snapshot
        encoder = CaseContent._meta.get_field("accounts").encoder
        from django.db import connection as conn

        with conn.cursor() as cursor:
            cursor.execute("UPDATE teaching_casecontent SET accounts = %s WHERE id = %s",
                           [json.dumps(accounts, cls=encoder), content.pk])

    def test_returns_light_snapshot(self):
        snapshot = read_snapshot_guarded(self.book)
        assert isinstance(snapshot, GuardedSnapshot)
        assert isinstance(snapshot.accounts, list)
        assert not hasattr(snapshot, "pk")
        assert not hasattr(snapshot, "_state")

    def test_missing_snapshot(self):
        book = chart_case(self.owner, "GS-MISS", [
            {"code": "1002", "name": "银行", "kind": "asset", "normal_side": "debit"},
            {"code": "4001", "name": "资本", "kind": "equity", "normal_side": "credit"},
        ], [])
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA ignore_check_constraints = ON")
            cursor.execute("UPDATE teaching_casecontent SET book_id = NULL WHERE id = %s",
                           [book.content_snapshot.pk])
        with self.assertRaises(ValidationError) as caught:
            read_snapshot_guarded(book)
        field, code, _ = error_of(caught.exception)
        assert (field, code) == ("book", "book_snapshot_missing")

    def test_accounts_over_ceiling(self):
        self._set_accounts([{"code": f"C{i:04d}", "name": "备" * 6000,
                             "kind": "asset", "normal_side": "debit"}
                            for i in range(300)])
        with self.assertRaises(ValidationError) as caught:
            read_snapshot_guarded(self.book)
        field, code, params = error_of(caught.exception)
        assert (field, code) == ("book", "ledger_capacity_exceeded")
        assert params["scope"] == "snapshot_accounts"
        assert params["limit"] == MAX_ACCOUNTS_STORAGE_BYTES
        assert params["actual"] > MAX_ACCOUNTS_STORAGE_BYTES
        assert params["end"] is None
        assert params["truncated"] is False
        assert params["label"] == "科目数组"

    def test_total_over_ceiling(self):
        content = self.book.content_snapshot
        encoder = CaseContent._meta.get_field("transactions").encoder
        filler = [{"id": str(uuid4()), "number": f"YW-{i:05d}", "date": "2026-12-05",
                   "kind": "receipt", "description": "说明" * 200, "amount": "1.00"}
                  for i in range(6000)]
        with connection.cursor() as cursor:
            cursor.execute("UPDATE teaching_casecontent SET transactions = %s "
                           "WHERE id = %s",
                           [json.dumps(filler, cls=encoder), content.pk])
        with self.assertRaises(ValidationError) as caught:
            read_snapshot_guarded(self.book)
        field, code, params = error_of(caught.exception)
        assert (field, code) == ("book", "ledger_capacity_exceeded")
        assert params["scope"] == "snapshot_total"
        assert params["limit"] == MAX_SNAPSHOT_STORAGE_BYTES

    def test_both_over_reports_accounts_first(self):
        content = self.book.content_snapshot
        encoder = {field: CaseContent._meta.get_field(field).encoder
                   for field in ("accounts", "transactions")}
        big_accounts = [{"code": f"C{i:04d}", "name": "备" * 6000, "kind": "asset",
                         "normal_side": "debit"} for i in range(300)]
        filler = [{"id": str(uuid4()), "number": f"YW-{i:05d}", "date": "2026-12-05",
                   "kind": "receipt", "description": "说明" * 200, "amount": "1.00"}
                  for i in range(6000)]
        with connection.cursor() as cursor:
            cursor.execute("UPDATE teaching_casecontent SET accounts = %s, "
                           "transactions = %s WHERE id = %s",
                           [json.dumps(big_accounts, cls=encoder["accounts"]),
                            json.dumps(filler, cls=encoder["transactions"]), content.pk])
        with self.assertRaises(ValidationError) as caught:
            read_snapshot_guarded(self.book)
        _, _, params = error_of(caught.exception)
        assert params["scope"] == "snapshot_accounts"

    def test_second_read_uses_predicates(self):
        """The payload statement repeats both ceilings, so it cannot leak."""
        for fragment in ("WHERE id = %s", "AND book_id = %s",
                         "length(CAST(accounts AS BLOB)) <= %s", "<= %s"):
            assert fragment in LOAD_SQL
        assert "length(CAST(accounts AS BLOB))" in PROBE_SQL
        assert "WHERE book_id = %s" in PROBE_SQL

    def test_unauthorized_book_is_not_probed(self):
        """A raw id must never reach the guarded read; authorization precedes it."""
        from . import dynamic_ledgers as ledgers

        stranger = teacher_user("guard_stranger")
        with self.assertRaises(PermissionDenied):
            ledgers.load_book(stranger, self.book.pk)

    def test_historic_overlong_name_is_refused_not_rewritten(self):
        self._set_accounts([{"code": "1002", "name": "科" * 200, "kind": "asset",
                             "normal_side": "debit"}])
        with self.assertRaises(ValidationError) as caught:
            authorized_context(self.book)
        field, code, params = error_of(caught.exception)
        assert (field, code) == ("book", "ledger_snapshot_damaged")
        assert params["reason"] and "too_many_chars" in params["reason"]
        # Re-read from the database: `book.content_snapshot` is ORM-cached and
        # would return the pre-update row.
        from .models import CaseContent as Content

        stored = Content.objects.get(pk=self.book.content_snapshot.pk).accounts[0]["name"]
        assert stored == "科" * 200
