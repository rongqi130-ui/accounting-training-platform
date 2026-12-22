"""W4 Django Client coverage through the production URLConf on SQLite and MySQL."""
import json
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from unittest.mock import patch
from uuid import UUID, uuid4

from django.db import DatabaseError, IntegrityError, OperationalError, connection, connections, transaction
from django.db.models import F
from django.test import Client, TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext

from . import book_api as api, dynamic_vouchers as vouchers, ledger_api
from .accounting_books import initialize_book
from .models import AccountingBook, CaseContent, DiscardedVoucherRequest, DynamicVoucher
from .test_accounting_books import source_case, teacher
from .test_dynamic_vouchers import payload_for


JSON = "application/json"
EMPTY = {"number": "", "date": None, "business_id": "", "memo": "", "document_ids": [], "lines": []}


def normalized(sql):
    return sql.replace("`", '"')


def book_lock(sql):
    if connection.vendor == "mysql":
        return 'FROM `teaching_accountingbook`' in sql and "FOR UPDATE" in sql
    return sql.startswith('UPDATE "teaching_accountingbook"')


class VoucherWriteFixture:
    def setUp(self):
        super().setUp()
        self.owner = teacher("w4_owner")
        self.book, self.source = self.make_book(self.owner, "W4")
        self.client.force_login(self.owner)
        self.collection = f"/api/books/{self.book.pk}/vouchers/"

    def make_book(self, owner, tag):
        resource, source = source_case(owner, tag)
        return initialize_book(owner, resource.pk, uuid4(), draft_revision=4), source

    def path(self, key):
        return f"{self.collection}{key}/"

    def post(self, payload=None, *, key=None, client=None, **controls):
        return (client or self.client).post(self.collection, {
            "request_key": str(key or uuid4()), **(EMPTY if payload is None else payload), **controls,
        }, content_type=JSON)

    def edit(self, key, revision=0, payload=None, *, client=None, **controls):
        return (client or self.client).patch(self.path(key), {
            "expected_revision": revision, **(EMPTY if payload is None else payload), **controls,
        }, content_type=JSON)

    def assert_error(self, response, status, code, field=None):
        self.assertEqual(response.status_code, status, response.content)
        self.assertEqual(response.json()["error"]["code"], code)
        if field is not None:
            self.assertEqual(response.json()["error"]["field"], field)
        self.assertEqual(response["Content-Type"], "application/json; charset=utf-8")
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertIn("Cookie", response["Vary"])
        self.assertLessEqual(len(response.content), 65536 if "current" in response.json() else 16384)


class VoucherWriteTests(VoucherWriteFixture, TestCase):
    def test_create_replay_after_edit_keeps_original_fingerprint(self):
        key, first_session, second_session = uuid4(), uuid4(), uuid4()
        original = payload_for(self.source, number=" dz-01 ", memo=" original ")
        first = self.post(original, key=key, session_id=str(first_session))
        self.assertEqual(first.status_code, 201, first.content)
        self.assertIs(first.json()["replayed"], False)
        initial = first.json()["voucher"]
        row = DynamicVoucher.objects.get(pk=initial["id"])
        fingerprint = row.creation_fingerprint
        edited = self.edit(row.pk, payload={**EMPTY, "memo": "revised"}, session_id=str(second_session))
        self.assertEqual(edited.status_code, 200, edited.content)
        normalized = {**original, "number": "DZ-01", "memo": "original"}
        replay = self.post(normalized, key=key, session_id=str(first_session))
        self.assertEqual(replay.status_code, 200)
        self.assertIs(replay.json()["replayed"], True)
        self.assertEqual(replay.json()["voucher"], edited.json()["voucher"])
        row.refresh_from_db()
        self.assertEqual((row.creation_fingerprint, row.session_id, row.revision), (fingerprint, second_session, 1))
        conflict = self.post({**original, "memo": "revised"}, key=key)
        self.assert_error(conflict, 409, "voucher_conflict", "request_key")
        self.assertEqual(conflict.json()["error"]["params"], {"reason": "request_key"})
        self.assertNotIn("current", conflict.json())

    def test_tombstone_beats_active_record_and_never_resurrects(self):
        key = uuid4()
        row = self.post(key=key).json()["voucher"]
        vouchers.discard_draft(self.owner, self.book.pk, row["id"], 0)
        tombstone = DiscardedVoucherRequest.objects.get(book=self.book, request_key=key)
        for memo in ("", "different"):
            result = self.post({**EMPTY, "memo": memo}, key=key)
            self.assert_error(result, 409, "voucher_discarded", "request_key")
            params = result.json()["error"]["params"]
            self.assertIs(params["same_content"], memo == "")
            self.assertEqual(params["discarded_at"], tombstone.discarded_at.isoformat())
            self.assertNotIn("current", result.json())
        self.assertFalse(self.book.vouchers.exists())
        self.assertEqual(self.post().status_code, 201)
        # A synthetic inconsistent pair proves which lookup has priority.
        self.book.vouchers.create(request_key=key, creation_fingerprint=tombstone.creation_fingerprint)
        self.assert_error(self.post(key=key), 409, "voucher_discarded", "request_key")

    def test_missing_fields_never_clear_a_saved_value(self):
        base = payload_for(self.source)
        row = self.post(base).json()["voucher"]
        for missing in ({name} for name in EMPTY):
            with self.subTest(missing=missing):
                result = self.edit(row["id"], payload={name: val for name, val in base.items() if name not in missing})
                self.assert_error(result, 400, "field_invalid")
                self.assertEqual(set(result.json()["error"]["fields"]), missing)
                self.assertEqual(self.client.get(self.path(row["id"])).json(), row)
        replaced = self.edit(row["id"])
        self.assertEqual(replaced.status_code, 200, replaced.content)
        current = replaced.json()["voucher"]
        self.assertEqual({name: current[name] for name in EMPTY}, {**EMPTY, "business_id": None})
        self.assertEqual(current["revision"], 1)
        formal_missing_memo = {name: value for name, value in base.items() if name != "memo"}
        response = self.edit(row["id"], 1, formal_missing_memo, ready=True)
        self.assert_error(response, 400, "field_invalid")
        self.assertEqual(set(response.json()["error"]["fields"]), {"memo"})

    def test_controls_and_business_types_are_strict(self):
        row = self.post().json()["voucher"]
        for name, value in (("ready", 0), ("replay", "true"), ("expected_revision", True),
                            ("expected_revision", -1), ("expected_revision", 0.0),
                            ("expected_revision", api.MAX_REVISION + 1), ("session_id", 9),
                            ("business_id", 1), ("document_ids", [False]), ("lines", None),
                            ("number", False), ("date", 20261212), ("memo", None)):
            with self.subTest(field=name, value=value):
                response = self.edit(row["id"], **{name: value})
                self.assert_error(response, 400, "field_invalid")
        for payload in ({"request_key": str(uuid4())}, {"raw-user-field": True}, {"lines": [{"raw-user-field": True}]}):
            response = self.edit(row["id"], **payload)
            self.assert_error(response, 400, "field_invalid")
            self.assertNotIn(b"raw-user-field", response.content)
        self.assert_error(self.post(request_key="not-a-uuid"), 400, "field_invalid", "request_key")
        response = self.client.patch(self.path(row["id"]), EMPTY, content_type=JSON)
        self.assert_error(response, 400, "field_invalid")
        self.assertEqual(set(response.json()["error"]["fields"]), {"expected_revision"})
        self.assertEqual(self.client.get(self.path(row["id"])).json(), row)

    def test_strict_amounts_with_positive_precision_boundaries(self):
        for amount in (True, 1, 200.00, "1.005", "1000000000000", "-1", "0", "1e2"):
            with self.subTest(amount=amount):
                self.assert_error(self.post({**EMPTY, "lines": [{"debit": amount}]}),
                                  400, "field_invalid", "lines.0.debit")
        self.assert_error(self.post({**EMPTY, "lines": [{"debit": "0.01", "credit": "1"}]}), 400, "field_invalid")
        pair = [{"account": "", "debit": " 999999999999.99\t"}, {"credit": "0.01"}, {"debit": "", "credit": None}]
        response = self.post({**EMPTY, "lines": pair})
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual([(line["debit"], line["credit"]) for line in response.json()["voucher"]["lines"]],
                         [("999999999999.99", None), (None, "0.01"), (None, None)])

    def test_draft_validation_number_date_memo_and_line_limits(self):
        for changes in ({"number": "x" * 31}, {"number": "凭证-1"}, {"date": "2027-01-01"}, {"memo": "字" * 121},
                        {"lines": [{}] * 31}, {"lines": [{"account": "MISSING"}]},
                        {"business_id": str(uuid4())}, {"document_ids": [str(uuid4())]}):
            with self.subTest(changes=changes):
                self.assert_error(self.post({**EMPTY, **changes}), 400, "field_invalid")
        self.assertFalse(self.book.vouchers.exists())

    def test_legacy_formal_writes_and_draft_key_replay(self):
        complete = payload_for(self.source)
        key = uuid4()
        row = self.post(complete, key=key).json()["voucher"]
        self.assert_error(self.post(complete, key=key, ready=True), 409, "voucher_conflict", "request_key")
        upgraded = vouchers.update_voucher(self.owner, self.book.pk, row["id"], 0, complete, ready=True)
        self.assertEqual((upgraded["status"], upgraded["revision"]), ("ready", 1))
        locked = self.edit(row["id"], 1)
        self.assert_error(locked, 409, "voucher_locked", "status")
        self.assertEqual(locked.json()["current"]["status"], "ready")
        modified = vouchers.update_voucher(self.owner, self.book.pk, row["id"], 1, complete, ready=True)
        self.assertEqual((modified["status"], modified["revision"]), ("ready", 2))
        vouchers.reopen_voucher(self.owner, self.book.pk, row["id"], 2)
        replayed = self.post(complete, key=key)
        self.assertEqual(replayed.status_code, 200, replayed.content)
        self.assertEqual((replayed.json()["voucher"]["revision"], replayed.json()["voucher"]["status"]), (3, "draft"))
        formal = vouchers.create_voucher(self.owner, self.book.pk, uuid4(),
                                         {**complete, "number": "FORMAL"}, ready=True)
        self.assertEqual(formal["status"], "ready")
        self.assertNotIn("position", formal["lines"][0])

    def test_lost_response_replay_and_exact_cas(self):
        row = self.post().json()["voucher"]
        saved = self.edit(row["id"], payload={**EMPTY, "memo": "accepted"}, session_id=str(uuid4()))
        self.assertEqual(saved.status_code, 200, saved.content)
        replay = self.edit(row["id"], payload={**EMPTY, "memo": " accepted "}, replay=True, session_id=str(uuid4()))
        self.assertEqual(replay.json(), saved.json())
        for revision, memo, replay_flag in ((0, "accepted", False), (0, "different", True), (2, "accepted", True)):
            response = self.edit(row["id"], revision, {**EMPTY, "memo": memo}, replay=replay_flag)
            self.assert_error(response, 409, "voucher_conflict", "revision")
            self.assertEqual(response.json()["error"]["params"], {"current": 1})
            self.assertEqual(set(response.json()["current"]), set(api.CURRENT_FIELDS))
        self.assertEqual(self.client.get(self.path(row["id"])).json(), saved.json()["voucher"])
        self.assertEqual(self.edit(row["id"], 1, replay=True).json()["voucher"]["revision"], 2)

    def test_revision_at_storage_ceiling_cannot_overflow_on_save(self):
        row = self.post().json()["voucher"]
        DynamicVoucher.objects.filter(pk=row["id"]).update(revision=api.MAX_REVISION)
        replay = self.edit(row["id"], api.MAX_REVISION - 1, replay=True)
        self.assertEqual(replay.json()["voucher"]["revision"], api.MAX_REVISION)
        response = self.edit(row["id"], api.MAX_REVISION, {**EMPTY, "memo": "cannot increment"})
        self.assert_error(response, 400, "field_invalid")
        persisted = DynamicVoucher.objects.get(pk=row["id"])
        self.assertEqual((persisted.revision, persisted.memo), (api.MAX_REVISION, ""))

    def test_conflict_projection_and_malformed_line_fallback(self):
        row = self.post(payload_for(self.source)).json()["voucher"]
        response = self.edit(row["id"], 1)
        self.assert_error(response, 409, "voucher_conflict")
        current = response.json()["current"]
        self.assertEqual(set(current), set(api.CURRENT_FIELDS))
        self.assertEqual([set(line) for line in current["lines"]], [set(api.CURRENT_LINE_FIELDS)] * 4)
        DynamicVoucher.objects.get(pk=row["id"]).lines.filter(position=4).update(position=31)
        response = self.edit(row["id"], 1)
        self.assert_error(response, 409, "voucher_conflict")
        self.assertNotIn("current", response.json())
        self.assertEqual(response.json()["error"]["params"], {"current": 0})
        self.assertIn("重新获取", response.json()["error"]["message"])

    def assert_recovery_omitted(self, response, revision, code="voucher_conflict"):
        self.assert_error(response, 409, code)
        self.assertNotIn("current", response.json())
        self.assertEqual(response.json()["error"]["params"], {"current": revision})
        self.assertIn("重新获取", response.json()["error"]["message"])

    def raw_voucher_state(self, voucher_id):
        key = UUID(voucher_id).hex
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT revision, hex(memo), hex(date), hex(updated_at), hex(session_id), hex(document_ids)"
                " FROM teaching_dynamicvoucher WHERE id=%s", [key],
            )
            header = cursor.fetchone()
            cursor.execute("SELECT * FROM teaching_dynamicvoucherline WHERE voucher_id=%s ORDER BY position", [key])
            return header, cursor.fetchall()

    @contextmanager
    def damaged_field(self, key, column, value, *, revision=None, line=False):
        table = "teaching_dynamicvoucherline" if line else "teaching_dynamicvoucher"
        where = "voucher_id=%s AND position=1" if line else "id=%s"
        sql = f"UPDATE {table} SET {column}={value} WHERE {where}"
        if revision is not None:
            DynamicVoucher.objects.filter(pk=key).update(revision=revision)
        if connection.vendor == "sqlite":
            with connection.cursor() as cursor:
                cursor.execute(sql, [key])
            yield
            return
        # Strict MySQL refuses invalid bytes/dates. Verify rejection, then
        # supply corrupt bytes solely in the optional recovery projection.
        with self.assertRaises(DatabaseError) as rejected, transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql.replace("CAST(X'80' AS TEXT)", "X'80'"), [key])
        self.assertIn(rejected.exception.args[0], (1292, 1366, 3854))
        source = f"CAST(`{table}`.`{column}` AS BINARY)"
        hits = []

        def damage(execute, statement, params, many, context):
            if source in statement:
                hits.append(statement)
                # Even a nullable date must reach the decoder in this test.
                statement = statement.replace(f"WHEN `{table}`.`{column}` IS NULL THEN NULL",
                                              "WHEN 1=0 THEN NULL").replace(source, "X'80'")
            return execute(statement, params, many, context)

        with connection.execute_wrapper(damage):
            yield hits

    def test_invalid_utf8_preserves_scoped_revision_without_a_second_body_read(self):
        row = self.post(payload_for(self.source)).json()["voucher"]
        with self.damaged_field(UUID(row["id"]).hex, "memo", "CAST(X'80' AS TEXT)", revision=7) as hits:
            before = self.raw_voucher_state(row["id"])
            if connection.vendor == "sqlite":
                self.assertEqual(before[0][:2], (7, "80"))
            with CaptureQueriesContext(connection) as captured:
                response = self.edit(row["id"], 0)
            self.assert_recovery_omitted(response, 7)
            if hits is not None:
                self.assertEqual(len(hits), 1)
            statements = [normalized(item["sql"]) for item in captured]
            metadata = next(i for i, sql in enumerate(statements) if 'FROM "teaching_dynamicvoucher"' in sql)
            bodies = [i for i, sql in enumerate(statements) if '"recovery_document_ids"' in sql]
            self.assertEqual(len(bodies), 1)
            self.assertLess(metadata, bodies[0])
            self.assertNotIn('"memo"', statements[metadata])
            self.assertFalse(any('FROM "teaching_dynamicvoucherline"' in sql for sql in statements))
            self.assertTrue(any("ROLLBACK TO SAVEPOINT" in sql for sql in statements[bodies[0] + 1:]))
            self.assertEqual(self.raw_voucher_state(row["id"]), before)

    def test_locked_ready_with_invalid_utf8_in_a_line_still_reports_locked(self):
        row = vouchers.create_voucher(self.owner, self.book.pk, uuid4(), payload_for(self.source), ready=True)
        with self.damaged_field(row["id"].hex, "account_code", "CAST(X'80' AS TEXT)", line=True) as hits:
            self.assert_recovery_omitted(self.edit(row["id"], 0), 0, "voucher_locked")
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT hex(account_code) FROM teaching_dynamicvoucherline WHERE voucher_id=%s AND position=1",
                    [row["id"].hex],
                )
                stored = cursor.fetchone()
                if hits is None:
                    self.assertEqual(stored, ("80",))
                else:
                    self.assertEqual(len(hits), 1)
                    self.assertNotEqual(stored, ("80",))

    def test_unreadable_or_unprojectable_body_is_not_a_successful_replay(self):
        for assignment in ("memo=CAST(X'80' AS TEXT)", "updated_at='invalid timestamp'", "date='invalid date'"):
            with self.subTest(assignment=assignment):
                row = self.post().json()["voucher"]
                column, value = assignment.split("=", 1)
                with self.damaged_field(UUID(row["id"]).hex, column, value, revision=3) as hits:
                    before = self.raw_voucher_state(row["id"])
                    with CaptureQueriesContext(connection) as captured:
                        response = self.edit(row["id"], 2, replay=True)
                    self.assert_recovery_omitted(response, 3)
                    self.assertEqual(self.raw_voucher_state(row["id"]), before)
                    self.assertEqual(sum('"recovery_document_ids"' in normalized(q["sql"]) for q in captured), 1)
                    self.assert_recovery_omitted(self.edit(row["id"], 1), 3)
                    if hits is not None:
                        self.assertEqual(len(hits), 2)

    def test_deep_stored_documents_degrade_for_conflict_replay_and_locked(self):
        draft = self.post().json()["voucher"]["id"]
        ready = vouchers.create_voucher(self.owner, self.book.pk, uuid4(), payload_for(self.source), ready=True)
        depth = 90 if connection.vendor == "mysql" else 1250
        document_ids = "[" * depth + "0" + "]" * depth
        with connection.cursor() as cursor:
            cursor.execute("SELECT json_valid(%s)", [document_ids])
            accepts_history = cursor.fetchone()[0]
            # Recent SQLite versions reject this depth on writes. A migrated
            # database can still contain it from an older SQLite version.
            if not accepts_history:
                cursor.execute("PRAGMA ignore_check_constraints=ON")
            try:
                cursor.execute(
                    "UPDATE teaching_dynamicvoucher SET document_ids=%s, revision=1 WHERE id=%s",
                    [document_ids, UUID(draft).hex],
                )
                cursor.execute("UPDATE teaching_dynamicvoucher SET document_ids=%s WHERE id=%s",
                               [document_ids, ready["id"].hex])
            finally:
                if not accepts_history:
                    cursor.execute("PRAGMA ignore_check_constraints=OFF")
        cases = ((draft, 1, 0, False, "voucher_conflict"),
                 (draft, 1, 0, True, "voucher_conflict"),
                 (str(ready["id"]), 0, 0, False, "voucher_locked"))
        for voucher_id, stored, expected, replay, code in cases:
            with self.subTest(replay=replay, code=code):
                before = self.raw_voucher_state(voucher_id)
                with CaptureQueriesContext(connection) as captured:
                    response = self.edit(voucher_id, expected, replay=replay)
                self.assert_recovery_omitted(response, stored, code)
                self.assertEqual(self.raw_voucher_state(voucher_id), before)
                self.assertFalse(any('FROM "teaching_dynamicvoucherline"' in normalized(q["sql"]) for q in captured))

    def test_stored_document_shape_count_and_capacity_are_rejected(self):
        row = self.post().json()["voucher"]
        uid = str(uuid4())
        storage_limit = api.MAX_DOCUMENT_IDS * (36 * 6 + 4) + 2
        examples = (
            json.dumps([{"id": uid}]), json.dumps([uid, uid]),
            json.dumps([str(UUID(int=n)) for n in range(1, api.MAX_DOCUMENT_IDS + 2)]),
            json.dumps(["x" * storage_limit]),
        )
        for raw in examples:
            with self.subTest(size=len(raw)):
                with connection.cursor() as cursor:
                    cursor.execute("UPDATE teaching_dynamicvoucher SET document_ids=%s WHERE id=%s",
                                   [raw, UUID(row["id"]).hex])
                with CaptureQueriesContext(connection) as captured, patch.object(
                    vouchers, "_decode_recovery_text", wraps=vouchers._decode_recovery_text,
                ) as decode:
                    self.assert_recovery_omitted(self.edit(row["id"], 1), 0)
                header_sql = next(normalized(q["sql"]) for q in captured if '"recovery_document_ids"' in normalized(q["sql"]))
                self.assertIn('OCTET_LENGTH("teaching_dynamicvoucher"."document_ids")' if connection.vendor == "mysql"
                              else 'length(CAST("teaching_dynamicvoucher"."document_ids" AS BLOB))', header_sql)
                if len(raw) > storage_limit:
                    self.assertTrue(any(call.args == (b"\xff" if connection.vendor == "mysql" else -1,) for call in decode.call_args_list))
                    self.assertFalse(any(call.args == (raw.encode(),) for call in decode.call_args_list))

    def test_bounded_recovery_preserves_escaped_uuid_and_multibyte_memo(self):
        row = self.post({**EMPTY, "lines": [{"debit": "999999999999.99"}]}).json()["voucher"]
        uid = str(uuid4())
        encoded = ' [ "' + "".join(f"\\u{ord(char):04x}" for char in uid) + '" ] '
        memo = "账📄" * 60
        with connection.cursor() as cursor:
            cursor.execute("UPDATE teaching_dynamicvoucher SET document_ids=%s, memo=%s WHERE id=%s",
                           [encoded, memo, UUID(row["id"]).hex])
        with CaptureQueriesContext(connection) as captured:
            response = self.edit(row["id"], 1)
        self.assert_error(response, 409, "voucher_conflict")
        restored = response.json()["current"]
        self.assertEqual(restored["document_ids"], [uid])
        self.assertEqual(restored["memo"], memo)
        self.assertEqual(restored["lines"][0]["debit"], "999999999999.99")
        line_sql = next(normalized(q["sql"]) for q in captured if 'FROM "teaching_dynamicvoucherline"' in normalized(q["sql"]))
        self.assertIn("LIMIT 31", line_sql)
        self.assertIn('"teaching_dynamicvoucher"."book_id"', line_sql)

    def test_wrong_sqlite_storage_type_never_becomes_a_recovered_date_or_line(self):
        row = self.post({**EMPTY, "lines": [{"debit": "9.50"}]}).json()["voucher"]
        key = UUID(row["id"]).hex
        if connection.vendor == "mysql":
            for query in ("UPDATE teaching_dynamicvoucher SET date='invalid' WHERE id=%s",
                          "UPDATE teaching_dynamicvoucherline SET position='bad' WHERE voucher_id=%s"):
                with self.assertRaises(DatabaseError) as rejected, transaction.atomic(), connection.cursor() as cursor:
                    cursor.execute(query, [key])
                self.assertIn(rejected.exception.args[0], (1292, 1366, 3854))
            self.assertEqual(self.edit(row["id"], 1).json()["current"]["lines"][0]["debit"], "9.50")
            # MySQL coerces a hex literal to an integer, so check the stored
            # out-of-range position and ensure recovery rejects it.
            with connection.cursor() as cursor:
                cursor.execute("UPDATE teaching_dynamicvoucherline SET position=X'80' WHERE voucher_id=%s", [key])
                cursor.execute("SELECT position FROM teaching_dynamicvoucherline WHERE voucher_id=%s", [key])
                self.assertEqual(cursor.fetchone(), (128,))
            self.assert_recovery_omitted(self.edit(row["id"], 1), 0)
            return
        with connection.cursor() as cursor:
            cursor.execute("UPDATE teaching_dynamicvoucher SET date=CAST('2026-01-01' AS BLOB) WHERE id=%s", [key])
        self.assert_recovery_omitted(self.edit(row["id"], 1), 0)
        with connection.cursor() as cursor:
            cursor.execute("UPDATE teaching_dynamicvoucher SET date=NULL WHERE id=%s", [key])
            cursor.execute("UPDATE teaching_dynamicvoucherline SET position=X'80' WHERE voucher_id=%s", [key])
        self.assert_recovery_omitted(self.edit(row["id"], 1), 0)

    def test_matching_revision_keeps_regular_save_and_rollback_behavior(self):
        row = self.post(payload_for(self.source)).json()["voucher"]
        key = UUID(row["id"]).hex
        with self.damaged_field(key, "memo", "CAST(X'80' AS TEXT)") as hits:
            repaired = self.edit(row["id"], payload={**EMPTY, "memo": "replaced corrupt memo"})
            if hits is not None:
                self.assertFalse(hits)
        self.assertEqual(repaired.status_code, 200, repaired.content)
        self.assertEqual(repaired.json()["voucher"]["revision"], 1)
        with connection.cursor() as cursor:
            invalid = "'invalid-uuid'" if connection.vendor == "mysql" else "CAST(X'80' AS TEXT)"
            cursor.execute(f"UPDATE teaching_dynamicvoucher SET session_id={invalid} WHERE id=%s", [key])
        before = self.raw_voucher_state(row["id"])
        failed = self.edit(row["id"], 1, {**EMPTY, "memo": "would be a partial change", "lines": [{"debit": "1"}]})
        self.assert_error(failed, 500, "internal_error")
        self.assertNotIn("current", failed.json())
        self.assertEqual(self.raw_voucher_state(row["id"]), before)

    def test_unrelated_database_error_is_not_optional_body_corruption(self):
        row = self.post().json()["voucher"]
        before = self.raw_voucher_state(row["id"])

        for target in ('"recovery_document_ids"', 'FROM "teaching_dynamicvoucherline"'):
            with self.subTest(target=target):
                def fail_body_load(execute, sql, params, many, context):
                    if target in normalized(sql):
                        return execute("SELECT * FROM w4_r2_missing_table", None, False, context)
                    return execute(sql, params, many, context)

                with connection.execute_wrapper(fail_body_load):
                    response = self.edit(row["id"], 1)
                self.assert_error(response, 500, "internal_error")
                self.assertNotIn("current", response.json())
                self.assertIsNone(response.json()["error"]["params"])
                self.assertEqual(self.raw_voucher_state(row["id"]), before)

    def test_zero_updated_rows_without_a_revision_change_do_not_confirm_conflict(self):
        row = self.post().json()["voucher"]
        before = self.raw_voucher_state(row["id"])
        if connection.vendor == "mysql":
            def ignore(execute, sql, params, many, context):
                if sql.startswith("UPDATE `teaching_dynamicvoucher` SET"):
                    sql += " AND 1=0"
                return execute(sql, params, many, context)

            with connection.execute_wrapper(ignore):
                response = self.edit(row["id"], 0)
        else:
            with connection.cursor() as cursor:
                cursor.execute("CREATE TRIGGER w4_r1_ignore_voucher_update BEFORE UPDATE ON teaching_dynamicvoucher"
                               " BEGIN SELECT RAISE(IGNORE); END")
            try:
                response = self.edit(row["id"], 0)
            finally:
                with connection.cursor() as cursor:
                    cursor.execute("DROP TRIGGER w4_r1_ignore_voucher_update")
        self.assert_error(response, 500, "internal_error")
        self.assertIsNone(response.json()["error"]["params"])
        self.assertEqual(self.raw_voucher_state(row["id"]), before)

    def test_corrupt_body_neither_overrides_a_bad_snapshot_nor_expands_scope(self):
        row = self.post().json()["voucher"]
        key = UUID(row["id"]).hex
        with self.damaged_field(key, "memo", "CAST(X'80' AS TEXT)", revision=7):
            before = self.raw_voucher_state(row["id"])
            other_book, _ = self.make_book(self.owner, "W4-R1-CROSS")
            with CaptureQueriesContext(connection) as captured:
                response = self.client.patch(f"/api/books/{other_book.pk}/vouchers/{row['id']}/",
                                             {**EMPTY, "expected_revision": 0}, content_type=JSON)
            self.assert_error(response, 404, "voucher_not_found")
            self.assertNotIn("current", response.json())
            self.assertIsNone(response.json()["error"]["params"])
            self.assertFalse(any("teaching_dynamicvoucherline" in normalized(q["sql"]) for q in captured))

            CaseContent.objects.filter(book=self.book).update(accounts={"damaged": True})
            with CaptureQueriesContext(connection) as captured:
                response = self.edit(row["id"], 0)
            self.assert_error(response, 500, "internal_error")
            self.assertFalse(any("teaching_dynamicvoucherline" in normalized(q["sql"]) for q in captured))
            self.assertEqual(self.raw_voucher_state(row["id"]), before)

    def test_recovery_capacity_exact_boundary(self):
        row = self.post({**EMPTY, "lines": [{"debit": "999999999999.99"}] * 30}).json()["voucher"]
        voucher = DynamicVoucher.objects.get(pk=row["id"])
        response = self.edit(row["id"], 1).json()
        header_bytes = len(api._encode_json(response))
        n = (65536 - header_bytes) // 39
        documents = [str(UUID(int=i)) for i in range(1, n + 1)]
        response["current"]["document_ids"] = documents
        memo_bytes = 65536 - len(api._encode_json(response))
        for offset in (-1, 0, 1):
            DynamicVoucher.objects.filter(pk=voucher.pk).update(document_ids=documents, memo="x" * (memo_bytes + offset))
            result = self.edit(row["id"], 1)
            self.assert_error(result, 409, "voucher_conflict")
            if offset <= 0:
                self.assertEqual(len(result.content), 65536 + offset)
                self.assertEqual(result.json()["current"]["document_ids"], documents)
                self.assertEqual(len(result.json()["current"]["lines"]), 30)
            else:
                self.assertNotIn("current", result.json())
                self.assertEqual(result.json()["error"]["params"], {"current": 0})

    def test_forged_exception_current_is_never_recovered(self):
        row = self.post(payload_for(self.source)).json()["voucher"]
        injected = vouchers.VoucherConflict(current=row)
        injected.authorized = True
        with patch.object(vouchers, "update_voucher_with_recovery", side_effect=injected):
            response = self.edit(row["id"], 1)
        self.assert_error(response, 409, "voucher_conflict")
        self.assertNotIn("current", response.json())
        self.assertIsNone(response.json()["error"]["params"])

    def test_raw_and_business_capacity_have_independent_boundaries(self):
        key = str(uuid4())
        raw = json.dumps({"request_key": key}, separators=(",", ":")).encode()
        for size, status in ((65535, 201), (65536, 200), (65537, 413)):
            response = self.client.post(self.collection, raw.ljust(size), content_type=JSON)
            self.assertEqual(response.status_code, status, response.content)
        payload = {"document_ids": [UUID(int=index).hex for index in range(1850)]}
        body = json.dumps({"request_key": key, **payload}, separators=(",", ":")).encode()
        self.assertLessEqual(len(body), 65536)
        self.assertGreater(len(json.dumps(payload).encode()), 65536)
        self.assert_error(self.client.post(self.collection, body, content_type=JSON),
                          400, "payload_too_large_business", "payload")

    def test_short_document_ids_expand_past_the_normalized_budget(self):
        snapshot = self.book.content_snapshot
        document = snapshot.source_documents[0]
        ids = [UUID(int=index + 1) for index in range(1750)]
        CaseContent.objects.filter(pk=snapshot.pk).update(
            source_documents=[{**document, "id": str(key)} for key in ids],
        )
        payload = {"business_id": document["business_id"], "document_ids": [key.hex for key in ids]}
        body = json.dumps({"request_key": str(uuid4()), **payload}, separators=(",", ":")).encode()
        self.assertLessEqual(len(body), 65536)
        self.assertLessEqual(len(json.dumps(payload).encode()), 65536)
        self.assert_error(self.client.post(self.collection, body, content_type=JSON),
                          400, "payload_too_large_business", "payload")
        self.assertFalse(self.book.vouchers.exists())

    def test_w1_raw_guards_run_on_real_write_routes(self):
        row = self.post().json()["voucher"]
        for write, path in ((self.client.post, self.collection), (self.client.patch, self.path(row["id"]))):
            for body, media, status, code in (
                (b'{"lines":[{"debit":null,"debit":null}]}', JSON, 400, "duplicate_json_key"),
                (b'{"memo":"\\ud800"}', JSON, 400, "invalid_payload"),
                (b'{"memo":"\xff"}', JSON, 400, "invalid_json"),
                (b'{"memo":NaN}', JSON, 400, "invalid_payload"),
                (b'{}', "text/plain", 415, "unsupported_media_type"),
            ):
                with self.subTest(write=write.__name__, code=code):
                    self.assert_error(write(path, body, content_type=media), status, code)

    def test_unauthorized_writes_never_load_snapshot_or_lines(self):
        row = self.post().json()["voucher"]
        other = teacher("w4_other")
        rival = Client()
        rival.force_login(other)
        another_book, _ = self.make_book(self.owner, "W4-CROSS")
        for client, collection, status, code in (
            (rival, self.collection, 404, "voucher_not_found"),
            (self.client, f"/api/books/{another_book.pk}/vouchers/", 404, "voucher_not_found"),
            (Client(), self.collection, 401, "not_authenticated"),
        ):
            with CaptureQueriesContext(connection) as captured:
                response = client.patch(f"{collection}{row['id']}/", {**EMPTY, "expected_revision": 5}, content_type=JSON)
            self.assert_error(response, status, code)
            self.assertNotIn("current", response.json())
            self.assertFalse(any("teaching_casecontent" in q["sql"] or "teaching_dynamicvoucherline" in q["sql"]
                                 for q in captured))
        self.assert_error(self.post(client=rival), 404, "book_not_found")
        # Each ownership leg is necessary, independently of the ready condition.
        resource = self.book.resource
        resource.creator = other
        resource.save(update_fields=["creator"])
        self.assert_error(self.edit(row["id"]), 404, "voucher_not_found")
        resource.creator = self.owner
        resource.save(update_fields=["creator"])
        AccountingBook.objects.filter(pk=self.book.pk).update(status="draft")
        self.assert_error(self.post(), 404, "book_not_found")

    def test_csrf_and_role_revocation(self):
        row = self.post().json()["voucher"]
        enforced = Client(enforce_csrf_checks=True)
        enforced.force_login(self.owner)
        response = self.edit(row["id"], 1, client=enforced)
        self.assertEqual(response.status_code, 403)
        self.assertTrue(response["Content-Type"].startswith("text/html"))
        self.owner.groups.clear()
        self.assert_error(self.post(), 403, "not_teacher")
        self.assert_error(self.edit(row["id"], 1), 403, "not_teacher")
        self.assertEqual(DynamicVoucher.objects.get(pk=row["id"]).revision, 0)

    def test_transaction_snapshot_guard_on_first_write_and_both_replays(self):
        key = uuid4()
        row = self.post(key=key).json()["voucher"]
        self.assertEqual(self.edit(row["id"]).status_code, 200)
        snapshot = self.book.content_snapshot
        for data, status, code in (({"broken": "x" * (4 * 1024 * 1024)}, 422, "snapshot_capacity_exceeded"),
                                   ({"broken": True}, 500, "internal_error")):
            CaseContent.objects.filter(pk=snapshot.pk).update(accounts=data)
            for action in (lambda: self.post(), lambda: self.post(key=key),
                           lambda: self.edit(row["id"], 1), lambda: self.edit(row["id"], 0, replay=True)):
                with CaptureQueriesContext(connection) as captured:
                    response = action()
                self.assert_error(response, status, code)
                sql = [query["sql"] for query in captured]
                probe = next(i for i, query in enumerate(sql) if query.startswith(ledger_api._snapshot_sql(ledger_api.PROBE_SQL)[:34]))
                self.assertTrue(any(book_lock(query) for query in sql[:probe]))
                loads = [i for i, query in enumerate(sql) if query.startswith(ledger_api._snapshot_sql(ledger_api.LOAD_SQL)[:70])]
                self.assertEqual(len(loads), 0 if status == 422 else 1)
                if loads:
                    self.assertGreater(loads[0], probe)
                self.assertNotIn("current", response.json())
        self.assertEqual(list(self.book.vouchers.values_list("revision", flat=True)), [1])

    def test_failed_line_replacement_rolls_back_whole_create_and_edit(self):
        key = uuid4()
        initial = self.post(payload_for(self.source, number="BEFORE")).json()["voucher"]
        real_replace = vouchers.replace_lines

        def partial_write(row, lines):
            real_replace(row, lines[:1])
            raise RuntimeError("fault after insert")

        with patch.object(vouchers, "replace_lines", side_effect=partial_write):
            self.assert_error(self.post(payload_for(self.source, number="NEW"), key=key), 500, "internal_error")
            self.assert_error(self.edit(initial["id"], payload={**EMPTY, "memo": "would replace"}), 500, "internal_error")
        self.assertEqual(self.client.get(self.path(initial["id"])).json(), initial)
        self.assertEqual(self.book.vouchers.count(), 1)
        self.assertFalse(self.book.vouchers.filter(request_key=key).exists())
        self.assertEqual(self.post(key=key).status_code, 201)


class VoucherWriteConcurrencyTests(VoucherWriteFixture, TransactionTestCase):
    def run_pair(self, operations):
        clients = [Client(), Client()]
        for client in clients:
            client.force_login(self.owner)
        barrier = Barrier(2)

        def perform(operation, client):
            try:
                with connection.cursor():
                    native = connection.connection
                barrier.wait(timeout=10)
                response = operation(client)
                return native, response
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(perform, op, client) for op, client in zip(operations, clients)]
            first, second = [future.result(timeout=30) for future in futures]
        self.assertIsNot(first[0], second[0])
        self.assertIsNot(first[0], connection.connection)
        return first[1], second[1]

    def test_same_key_transactions_commit_one_complete_voucher(self):
        key = uuid4()
        payload = payload_for(self.source)

        def create(client):
            return self.post(payload, key=key, client=client)

        replies = self.run_pair((create, create))
        self.assertEqual(sorted(res.status_code for res in replies), [200, 201])
        self.assertEqual([res.json()["replayed"] for res in sorted(replies, key=lambda r: r.status_code)], [True, False])
        self.assertEqual(replies[0].json()["voucher"], replies[1].json()["voucher"])
        row = self.book.vouchers.get(request_key=key)
        self.assertEqual(row.lines.count(), 4)
        self.assertEqual((row.revision, self.book.vouchers.count()), (0, 1))

    def test_same_revision_transactions_commit_exactly_one_edit(self):
        row = self.post().json()["voucher"]

        def edit(memo):
            return lambda client: self.edit(row["id"], 0, {**EMPTY, "memo": memo}, client=client)

        saved, conflict = sorted(self.run_pair((edit("left"), edit("right"))), key=lambda r: r.status_code)
        self.assertEqual((saved.status_code, conflict.status_code), (200, 409))
        committed = DynamicVoucher.objects.get(pk=row["id"])
        self.assertEqual((committed.revision, committed.memo), (1, saved.json()["voucher"]["memo"]))
        self.assertEqual(conflict.json()["current"]["memo"], committed.memo)

    def independent_change_before_lock(self, change, write):
        paused, committed = Event(), Event()
        actor_connection = connection.connection

        def change_in_other_connection():
            try:
                self.assertTrue(paused.wait(timeout=10))
                with transaction.atomic():
                    other_connection = connection.connection
                    change()
                self.assertIsNot(actor_connection, other_connection)
                committed.set()
            finally:
                connections.close_all()

        def pause(execute, sql, params, many, context):
            if sql.startswith("BEGIN") or (connection.vendor == "mysql" and book_lock(sql)):
                paused.set()
                self.assertTrue(committed.wait(timeout=10))
            return execute(sql, params, many, context)

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(change_in_other_connection)
            with connection.execute_wrapper(pause):
                response = write()
            future.result(timeout=15)
        self.assertTrue(committed.is_set())
        return response

    def test_committed_snapshot_replacement_before_lock_is_refused(self):
        row = self.post().json()["voucher"]
        content = self.book.content_snapshot
        with CaptureQueriesContext(connection) as captured:
            response = self.independent_change_before_lock(
                lambda: CaseContent.objects.filter(pk=content.pk).update(accounts={"x": "y" * (4 * 1024 * 1024)}),
                lambda: self.edit(row["id"], 0, {**EMPTY, "memo": "should fail after replacement"}),
            )
        self.assert_error(response, 422, "snapshot_capacity_exceeded")
        self.assertTrue(any(ledger_api._snapshot_sql(ledger_api.PROBE_SQL)[:34] in normalized(q["sql"]) for q in captured))
        self.assertFalse(any(q["sql"].startswith(ledger_api._snapshot_sql(ledger_api.LOAD_SQL)[:70]) for q in captured))
        self.assertGreater(len(CaseContent.objects.get(pk=content.pk).accounts["x"]), 4000000)
        self.assertEqual(DynamicVoucher.objects.get(pk=row["id"]).revision, 0)

    def test_committed_teacher_revocation_before_lock_prevents_recovery(self):
        row = self.post().json()["voucher"]
        with CaptureQueriesContext(connection) as captured:
            response = self.independent_change_before_lock(self.owner.groups.clear, lambda: self.edit(row["id"], 1))
        self.assert_error(response, 404, "voucher_not_found")
        self.assertNotIn("current", response.json())
        self.assertFalse(any("teaching_casecontent" in q["sql"] or "teaching_dynamicvoucherline" in q["sql"]
                             for q in captured))

    def test_actual_sqlite_writer_contention_ends_before_response(self):
        held, release = Event(), Event()

        def hold_writer():
            try:
                with transaction.atomic():
                    AccountingBook.objects.filter(pk=self.book.pk).update(status=F("status"))
                    held.set()
                    self.assertTrue(release.wait(timeout=15))
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(hold_writer)
            self.assertTrue(held.wait(timeout=10))
            try:
                self.assertIsNotNone(connection.connection)
                with connection.cursor() as cursor:
                    cursor.execute("SET SESSION innodb_lock_wait_timeout=1" if connection.vendor == "mysql" else "PRAGMA busy_timeout=100")
                try:
                    response = self.post()
                finally:
                    with connection.cursor() as cursor:
                        cursor.execute("SET SESSION innodb_lock_wait_timeout=DEFAULT" if connection.vendor == "mysql" else "PRAGMA busy_timeout=5000")
            finally:
                release.set()
                future.result(timeout=20)
        self.assert_error(response, 503, "voucher_busy")
        self.assertFalse(self.book.vouchers.exists())
        self.assertEqual(self.post().status_code, 201)

    def test_failed_commit_never_acknowledges_creation(self):
        key = uuid4()
        with patch.object(connection, "commit", side_effect=IntegrityError("synthetic commit failure")):
            response = self.post(payload_for(self.source), key=key)
        self.assert_error(response, 500, "internal_error")
        self.assertFalse(self.book.vouchers.exists())
        self.assertEqual(self.post(payload_for(self.source), key=key).status_code, 201)

    def test_competing_snapshot_writer_cannot_commit_between_probe_and_load(self):
        content = self.book.content_snapshot
        attempted = Event()

        def contend():
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET SESSION innodb_lock_wait_timeout=1" if connection.vendor == "mysql" else "PRAGMA busy_timeout=100")
                with self.assertRaises(OperationalError) as failure:
                    with transaction.atomic():
                        CaseContent.objects.filter(pk=content.pk).update(accounts={"damaged": True})
                if connection.vendor == "mysql":
                    self.assertEqual(failure.exception.args[0], 1205)
                else:
                    self.assertIn("locked", str(failure.exception))
                attempted.set()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = None

            def at_load(execute, sql, params, many, context):
                nonlocal future
                if sql.startswith(ledger_api._snapshot_sql(ledger_api.LOAD_SQL)[:70]):
                    future = pool.submit(contend)
                    future.result(timeout=10)
                return execute(sql, params, many, context)

            with connection.execute_wrapper(at_load):
                response = self.post()
            self.assertIsNotNone(future)
        self.assertTrue(attempted.is_set())
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(CaseContent.objects.get(pk=content.pk).accounts, content.accounts)
        with ThreadPoolExecutor(max_workers=1) as pool:
            def after_commit():
                try:
                    with transaction.atomic():
                        return CaseContent.objects.filter(pk=content.pk).update(accounts={"damaged": True})
                finally:
                    connections.close_all()

            self.assertEqual(pool.submit(after_commit).result(timeout=10), 1)
        self.assert_error(self.post(), 500, "internal_error")
