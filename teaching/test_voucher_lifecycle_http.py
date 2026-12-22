"""W5 lifecycle checks using the production routes and database operations."""
from contextlib import contextmanager
from decimal import Decimal
from unittest.mock import patch
from uuid import UUID, uuid4

from django.db import DatabaseError, connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext

from . import book_api as api, dynamic_ledgers, dynamic_vouchers, voucher_views
from .models import CaseContent, DiscardedVoucherRequest, DynamicVoucher
from .test_accounting_books import teacher
from .test_dynamic_vouchers import payload_for
from .test_voucher_writes import EMPTY, JSON, VoucherWriteFixture


@contextmanager
def write_fault(name, trigger):
    # MySQL trigger DDL implicitly commits. Inject the equivalent change at
    # the SQL boundary inside the application's real transaction instead.
    if connection.vendor == "sqlite":
        with connection.cursor() as cursor:
            cursor.execute(trigger)
        try:
            yield
        finally:
            with connection.cursor() as cursor:
                cursor.execute(f"DROP TRIGGER {name}")
        return

    hits = []

    def inject(execute, sql, params, many, context):
        if name == "w5_rollback" and "BEFORE INSERT" in trigger and sql.startswith(
                "INSERT INTO `teaching_discardedvoucherrequest`"):
            hits.append(sql)
            raise DatabaseError("tombstone failure")
        if name == "w5_rollback" and "BEFORE DELETE" in trigger and sql.startswith(
                "DELETE FROM `teaching_dynamicvoucher`"):
            hits.append(sql)
            sql += " AND 1=0"
        elif name == "w5_ignore_tomb" and sql.startswith("INSERT INTO `teaching_discardedvoucherrequest`"):
            hits.append(sql)
            return execute("DELETE FROM teaching_discardedvoucherrequest WHERE 1=0", (), False, context)
        elif name == "w5_ignore_tail" and sql.startswith("DELETE FROM `teaching_dynamicvoucherline`"):
            hits.append(sql)
            sql += " AND position < 3"
        elif name in ("w5_wrong_position", "w5_wrong_scale") and sql.startswith(
                "INSERT INTO `teaching_dynamicvoucherline`"):
            columns = [c.strip(" `") for c in sql.split("(", 1)[1].split(")", 1)[0].split(",")]
            params = list(params)
            for i in range(0, len(params), len(columns)):
                position = params[i + columns.index("position")]
                if name == "w5_wrong_position" and position == 2:
                    hits.append(sql)
                    params[i + columns.index("position")] = 3
                elif name == "w5_wrong_scale" and position == 1:
                    # DECIMAL(14,2) rounds 2.101 back to 2.10. Drift by a full cent.
                    hits.append(sql)
                    params[i + columns.index("debit")] = Decimal("2.11")
        return execute(sql, params, many, context)

    with connection.execute_wrapper(inject):
        yield
    if not hits:
        raise AssertionError(f"Fault did not reach SQL: {name}")


class VoucherLifecycleHTTPTests(VoucherWriteFixture, TestCase):
    def action(self, voucher_id, action, revision=0, **controls):
        return self.client.post(f"{self.path(voucher_id)}{action}/",
                                {"expected_revision": revision, **controls}, content_type=JSON)

    def balanced(self, amount="10.37", **fields):
        return payload_for(self.source, lines=[
            {"account": "1002", "debit": amount}, {"account": "4001", "credit": amount},
        ], **fields)

    def saved(self, response, revision, status, *, http_status=200):
        self.assertEqual(response.status_code, http_status, response.content)
        voucher = response.json()["voucher"]
        self.assertEqual((voucher["revision"], voucher["status"]), (revision, status))
        return voucher

    def state(self):
        return (
            list(self.book.vouchers.order_by("pk").values()),
            list(self.book.vouchers.order_by("pk", "lines__position").values(
                "pk", "lines__pk", "lines__position", "lines__account_code", "lines__debit", "lines__credit")),
            list(self.book.discarded_voucher_requests.order_by("pk").values()),
        )

    def assert_recovery(self, response, code, revision, *, complete):
        self.assert_error(response, 409, code)
        body = response.json()
        self.assertEqual(body["error"]["params"], {"current": revision})
        if complete:
            self.assertEqual(set(body["current"]), set(api.CURRENT_FIELDS))
            self.assertEqual(body["current"]["revision"], revision)
        else:
            self.assertNotIn("current", body)
            self.assertIn("重新获取", body["error"]["message"])

    def ledger(self, kind, query=""):
        response = self.client.get(f"/ledgers/books/{self.book.pk}/{kind}/{query}",
                                   HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def assert_ledgers(self, amount, *, count):
        account = self.ledger("account", "?account_code=1002")
        general = self.ledger("general")
        trial = self.ledger("trial-balance")
        debit = next(item for item in general["accounts"] if item["code"] == "1002")
        self.assertEqual((account["totals"]["debit"], debit["direct"]["period"]["debit"],
                          trial["totals"]["period_debit"], trial["totals"]["period_credit"]), (amount,) * 4)
        self.assertEqual((len(account["entries"]), general["counts"]["vouchers"], trial["counts"]["vouchers"]),
                         (count,) * 3)
        self.assertEqual(Decimal(account["closing_balance"]["amount"]), Decimal("5000.00") + Decimal(amount))
        self.assertTrue(general["closure"]["period_balanced"])

    def test_formal_create_fingerprint_survives_edits_and_reopen(self):
        key, session, later_session = uuid4(), uuid4(), uuid4()
        payload = self.balanced(memo=" 原创建 ")
        first = self.post(payload, key=key, ready=True, session_id=str(session))
        row = self.saved(first, 0, "ready", http_status=201)
        self.assertIs(first.json()["replayed"], False)
        voucher_id = row["id"]
        fingerprint = DynamicVoucher.objects.get(pk=voucher_id).creation_fingerprint
        opposite = self.post(payload, key=key, ready=False)
        self.assert_error(opposite, 409, "voucher_conflict", "request_key")
        edit = self.edit(voucher_id, 0, self.balanced("7.61"), ready=True, session_id=str(later_session))
        current = self.saved(edit, 1, "ready")
        replay = self.post({**payload, "memo": "原创建"}, key=key, ready=True)
        self.assertEqual(replay.json(), {"voucher": current, "replayed": True})
        reopened = self.action(voucher_id, "reopen", 1)
        current = self.saved(reopened, 2, "draft")
        self.assertEqual(self.post(payload, key=key, ready=True).json(), {"voucher": current, "replayed": True})
        stored = DynamicVoucher.objects.get(pk=voucher_id)
        self.assertEqual((stored.creation_fingerprint, stored.session_id), (fingerprint, later_session))

    def test_formal_rules_reject_create_and_failed_promotion_without_writes(self):
        payload = self.balanced()
        draft = self.saved(self.post({**EMPTY, "memo": "保留草稿"}), 0, "draft", http_status=201)
        before = self.state()
        fixtures = (
            ("number", {"number": ""}), ("memo", {"memo": ""}),
            ("date", {"date": "2027-01-01"}), ("business_id", {"business_id": str(uuid4())}),
            ("document_ids.0", {"document_ids": [str(uuid4())]}),
            ("lines", {"lines": payload["lines"][:1]}),
            ("lines.0.account", {"lines": [{**payload["lines"][0], "account": "9999"}, payload["lines"][1]]}),
            ("lines.0.debit", {"lines": [{**payload["lines"][0], "debit": "10.371"}, payload["lines"][1]]}),
            ("lines", {"lines": [payload["lines"][0], {**payload["lines"][1], "credit": "10.36"}]}),
        )
        for field, changes in fixtures:
            with self.subTest(field=field, changes=changes):
                for response in (self.post({**payload, **changes}, ready=True),
                                 self.edit(draft["id"], 0, {**payload, **changes}, ready=True)):
                    self.assert_error(response, 400, "field_invalid")
                    error = response.json()["error"]
                    self.assertTrue(error["field"] == field or field in error.get("fields", {}), error)
                self.assertEqual(self.state(), before)
        self.assertEqual(self.client.get(self.path(draft["id"])).json(), draft)

    def test_formal_lifecycle_in_all_three_ledgers(self):
        self.assert_ledgers("0.00", count=0)
        payload = self.balanced()
        draft = self.saved(self.post(), 0, "draft", http_status=201)
        key = draft["id"]
        self.saved(self.edit(key, 0, payload), 1, "draft")
        self.assert_ledgers("0.00", count=0)
        promoted = self.edit(key, 1, payload, ready=True)
        self.saved(promoted, 2, "ready")
        self.assert_ledgers("10.37", count=1)
        before = self.state()
        self.assertEqual(self.edit(key, 1, payload, ready=True, replay=True,
                                   session_id=str(uuid4())).json(), promoted.json())
        self.assertEqual(self.state(), before)
        self.saved(self.edit(key, 2, self.balanced("17.29"), ready=True), 3, "ready")
        self.assert_ledgers("17.29", count=1)
        self.saved(self.action(key, "reopen", 3), 4, "draft")
        self.assert_ledgers("0.00", count=0)
        self.saved(self.edit(key, 4, self.balanced("12.03"), ready=True), 5, "ready")
        other = self.saved(self.post(), 0, "draft", http_status=201)
        self.assertIs(self.action(other["id"], "discard").json()["deleted"], True)
        self.assert_ledgers("12.03", count=1)

    def test_formal_postable_account_linked_document_and_duplicate_number(self):
        snapshot = self.book.content_snapshot
        snapshot.accounts.append({"code": "100201", "name": "银行子科目", "kind": "asset",
                                  "normal_side": "debit", "parent_code": "1002"})
        first_business = snapshot.transactions[0]
        second_business = str(uuid4())
        snapshot.transactions.append({**first_business, "id": second_business, "number": "YW-002"})
        first_doc = snapshot.source_documents[0]
        second_doc = str(uuid4())
        snapshot.source_documents.append({**first_doc, "id": second_doc, "business_id": second_business})
        snapshot.save(update_fields=["accounts", "transactions", "source_documents"])
        payload = self.balanced()
        self.assert_error(self.post(payload, ready=True), 400, "field_invalid")
        payload["lines"][0]["account"] = "100201"
        mismatch = self.post({**payload, "document_ids": [second_doc]}, ready=True)
        self.assert_error(mismatch, 400, "field_invalid")
        self.assertFalse(self.book.vouchers.exists())
        self.saved(self.post(payload, ready=True), 0, "ready", http_status=201)
        before = self.state()
        self.assert_error(self.post(payload, ready=True), 400, "field_invalid")
        self.assertEqual(self.state(), before)

    def test_w4_guarded_draft_service_keeps_direct_result_contract(self):
        draft = self.saved(self.post(), 0, "draft", http_status=201)
        kind, saved = dynamic_vouchers.update_draft_with_recovery(self.owner, self.book.pk, draft["id"], 0, EMPTY)
        self.assertEqual((kind, saved["revision"], saved["status"]), ("saved", 1, "draft"))

    def test_reopen_checks_status_before_revision_and_keeps_lines(self):
        initial = self.saved(self.post(self.balanced(), ready=True), 0, "ready", http_status=201)
        key, first_session, second_session = initial["id"], uuid4(), uuid4()
        before = self.state()
        self.assert_recovery(self.action(key, "reopen", 1), "voucher_conflict", 0, complete=True)
        self.assertEqual(self.state(), before)
        with CaptureQueriesContext(connection) as captured:
            response = self.action(key, "reopen", 0, session_id=str(first_session))
        after = self.saved(response, 1, "draft")
        self.assertIs(response.json()["already_draft"], False)
        self.assertEqual(after["session_id"], str(first_session))
        self.assertEqual(before[1], self.state()[1])
        self.assertFalse(any("teaching_casecontent" in q["sql"] for q in captured))
        reopened = self.state()
        for revision in (0, 1):
            repeat = self.action(key, "reopen", revision, session_id=str(second_session))
            self.assertEqual(repeat.json(), {"voucher": after, "already_draft": True})
        self.assertEqual(self.state(), reopened)

    def test_discard_scope_and_tombstone_keep_original_formal_fingerprint(self):
        key = uuid4()
        payload = self.balanced()
        row = self.saved(self.post(payload, key=key, ready=True), 0, "ready", http_status=201)
        voucher_id = row["id"]
        self.assert_recovery(self.action(voucher_id, "discard", 3), "voucher_locked", 0, complete=True)
        self.saved(self.action(voucher_id, "reopen"), 1, "draft")
        self.assert_recovery(self.action(voucher_id, "discard", 0), "voucher_conflict", 1, complete=True)
        fingerprint = DynamicVoucher.objects.get(pk=voucher_id).creation_fingerprint
        self.saved(self.edit(voucher_id, 1, self.balanced(memo="edited after reopen")), 2, "draft")
        response = self.action(voucher_id, "discard", 2)
        self.assertEqual(response.json(), {"id": voucher_id, "deleted": True})
        self.assertEqual(self.action(voucher_id, "discard", 2).json(), {"id": voucher_id, "deleted": False})
        self.assertFalse(self.book.vouchers.exists())
        tombstone = DiscardedVoucherRequest.objects.get(book=self.book)
        self.assertEqual((tombstone.request_key, tombstone.creation_fingerprint), (key, fingerprint))
        self.assertEqual({field.name for field in tombstone._meta.fields},
                         {"id", "book", "request_key", "creation_fingerprint", "discarded_at"})
        for ready in (True, False):
            replay = self.post(payload, key=key, ready=ready)
            self.assert_error(replay, 409, "voucher_discarded")
            self.assertIs(replay.json()["error"]["params"]["same_content"], ready)
            self.assertNotIn("current", replay.json())
        self.saved(self.post(payload, ready=True), 0, "ready", http_status=201)
        sibling, _ = self.make_book(self.owner, "W5-SIBLING")
        endpoint = f"/api/books/{sibling.pk}/vouchers/"
        active = self.book.vouchers.get()
        for voucher in (active.pk, uuid4()):
            response = self.client.post(f"{endpoint}{voucher}/discard/", {"expected_revision": 0}, content_type=JSON)
            self.assertEqual((response.status_code, response.json()), (200, {"id": str(voucher), "deleted": False}))
        self.assertTrue(self.book.vouchers.filter(pk=active.pk).exists())

    def test_state_routes_use_shared_recovery_for_corrupt_content(self):
        ready = self.saved(self.post(self.balanced(), ready=True), 0, "ready", http_status=201)
        draft = self.saved(self.post(EMPTY), 0, "draft", http_status=201)
        for key in (ready["id"], draft["id"]):
            self.book.vouchers.filter(pk=key).update(document_ids=[[str(uuid4())]])
        for key, route, code in ((ready["id"], "reopen", "voucher_conflict"),
                                 (ready["id"], "discard", "voucher_locked"),
                                 (draft["id"], "discard", "voucher_conflict")):
            with self.subTest(route=route, code=code), CaptureQueriesContext(connection) as captured:
                self.assert_recovery(self.action(key, route, 1), code, 0, complete=False)
            statements = [q["sql"].replace('`', '"') for q in captured]
            self.assertEqual(sum('"recovery_document_ids"' in sql for sql in statements), 1)
            self.assertFalse(any("teaching_casecontent" in sql or
                                 'FROM "teaching_dynamicvoucherline"' in sql for sql in statements))

    def test_state_route_conflict_byte_boundary_and_real_database_fault(self):
        draft = self.saved(self.post({**EMPTY, "lines": [{"debit": "999999999999.99"}] * 30}), 0,
                           "draft", http_status=201)
        key = draft["id"]
        mold = self.action(key, "discard", 1).json()
        count = (65536 - len(api._encode_json(mold))) // 39
        documents = [str(UUID(int=n)) for n in range(1, count + 1)]
        mold["current"]["document_ids"] = documents
        padding = 65536 - len(api._encode_json(mold))
        if not padding:
            documents.pop()
            padding = 65536 - len(api._encode_json(mold))
        for offset in (-1, 0, 1):
            self.book.vouchers.filter(pk=key).update(document_ids=documents, memo="x" * (padding + offset))
            result = self.action(key, "discard", 1)
            self.assert_recovery(result, "voucher_conflict", 0, complete=offset <= 0)
            if offset <= 0:
                self.assertEqual(len(result.content), 65536 + offset)
                self.assertEqual(result.json()["current"]["document_ids"], documents)
        before = self.state()

        def inject(execute, sql, params, many, context):
            if '"recovery_document_ids"' in sql.replace('`', '"'):
                return execute("SELECT * FROM w5_missing_recovery_table", None, False, context)
            return execute(sql, params, many, context)

        with connection.execute_wrapper(inject):
            response = self.action(key, "discard", 1)
        self.assert_error(response, 500, "internal_error")
        self.assertNotIn("current", response.json())
        self.assertIsNone(response.json()["error"]["params"])
        self.assertEqual(self.state(), before)

    def test_permission_csrf_methods_and_state_body_whitelist(self):
        key = self.saved(self.post(), 0, "draft", http_status=201)["id"]
        stranger = Client()
        stranger.force_login(teacher("w5_outsider"))
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.owner)
        for route, code in (("reopen", "voucher_not_found"), ("discard", "book_not_found")):
            url = f"{self.path(key)}{route}/"
            self.assert_error(stranger.post(url, {"expected_revision": 0}, content_type=JSON), 404, code)
            for method in (self.client.get, self.client.patch, self.client.delete, self.client.options):
                response = method(url)
                self.assert_error(response, 405, "method_not_allowed")
                self.assertEqual(response["Allow"], "POST")
            response = csrf.post(url, {"expected_revision": 0}, content_type=JSON)
            self.assertEqual(response.status_code, 403)
            for body in ({}, {"expected_revision": True}, {"expected_revision": 0, "ready": True},
                         {"expected_revision": 0, "session_id": "invalid"}):
                self.assert_error(self.client.post(url, body, content_type=JSON), 400, "field_invalid")
            self.assertEqual(self.client.post(url, "{}", content_type="text/plain").status_code, 415)

    def test_snapshot_capacity_blocks_formal_writes_but_allows_removal(self):
        ready = self.saved(self.post(self.balanced(), ready=True), 0, "ready", http_status=201)
        draft = self.saved(self.post(), 0, "draft", http_status=201)
        snapshot = CaseContent.objects.get(book=self.book)
        snapshot.accounts = [{"data": "x" * (4 * 1024 * 1024)}]
        snapshot.save(update_fields=["accounts"])
        before = self.state()
        for invoke in (lambda: self.post(self.balanced(number="OTHER"), ready=True),
                       lambda: self.edit(draft["id"], 0, self.balanced(number="OTHER"), ready=True)):
            with CaptureQueriesContext(connection) as captured:
                self.assert_error(invoke(), 422, "snapshot_capacity_exceeded")
            self.assertTrue(any(("OCTET_LENGTH(accounts)" if connection.vendor == "mysql" else "length(CAST(accounts AS BLOB))") in q["sql"] for q in captured))
            self.assertFalse(any(q["sql"].startswith(("SELECT company, accounts", "SELECT CAST(company AS BINARY)")) for q in captured))
            self.assertEqual(self.state(), before)
        self.saved(self.action(ready["id"], "reopen"), 1, "draft")
        self.assertEqual(self.action(ready["id"], "discard", 1).json(), {"id": ready["id"], "deleted": True})

    def test_success_encoding_failure_rolls_back_all_four_write_routes(self):
        payload = self.balanced()
        draft = self.saved(self.post(payload), 0, "draft", http_status=201)
        ready = self.saved(self.post(self.balanced(number="READY"), ready=True), 0, "ready", http_status=201)
        before = self.state()

        def fail(*args, **kwargs):
            self.assertTrue(connection.in_atomic_block)
            raise TypeError("response construction failed")

        operations = (
            lambda: self.post(self.balanced(number="NEW"), ready=True),
            lambda: self.edit(draft["id"], 0, payload, ready=True),
            lambda: self.action(ready["id"], "reopen"),
            lambda: self.action(draft["id"], "discard"),
        )
        for operate in operations:
            with patch.object(voucher_views, "_success", side_effect=fail) as encode:
                self.assert_error(operate(), 500, "internal_error")
                encode.assert_called_once()
            self.assertEqual(self.state(), before)
        self.assert_ledgers("10.37", count=1)

    def test_tombstone_failure_and_ignored_delete_roll_back_lines(self):
        draft = self.saved(self.post(self.balanced()), 0, "draft", http_status=201)
        key = draft["id"]
        before = self.state()
        triggers = (
            "BEFORE INSERT ON teaching_discardedvoucherrequest BEGIN SELECT RAISE(ABORT, 'tombstone failure'); END",
            "BEFORE DELETE ON teaching_dynamicvoucher BEGIN SELECT RAISE(IGNORE); END",
        )
        for trigger in triggers:
            with write_fault("w5_rollback", f"CREATE TRIGGER w5_rollback {trigger}"):
                self.assert_error(self.action(key, "discard"), 500, "internal_error")
                self.assertEqual(self.state(), before)
        self.assertEqual(self.action(key, "discard").json(), {"id": key, "deleted": True})

    def test_silently_ignored_tombstone_insert_rolls_back_both_discard_entry_points(self):
        first = self.balanced("7.83", number="LEDGER-REFERENCE")
        self.saved(self.post(first, ready=True), 0, "ready", http_status=201)
        key, payload = uuid4(), self.balanced("2.72", number="IGNORED-TOMB")
        draft = self.saved(self.post(payload, key=key), 0, "draft", http_status=201)
        before = self.state()
        with write_fault("w5_ignore_tomb", "CREATE TRIGGER w5_ignore_tomb BEFORE INSERT ON teaching_discardedvoucherrequest "
                           "BEGIN SELECT RAISE(IGNORE); END"):
            self.assert_error(self.action(draft["id"], "discard"), 500, "internal_error")
            self.assertEqual(self.state(), before)
            with self.assertRaises(DatabaseError):
                dynamic_vouchers.discard_draft(self.owner, self.book.pk, draft["id"], 0)
            self.assertEqual(self.state(), before)
        self.assert_ledgers("7.83", count=1)
        replay = self.post(payload, key=key)
        self.assertEqual(replay.json(), {"voucher": draft, "replayed": True})

    def test_existing_tombstones_are_checked_against_the_original_creation_fingerprint(self):
        for matches in (False, True):
            with self.subTest(matches=matches):
                key = uuid4()
                draft = self.saved(self.post(self.balanced(number=f"EXISTING-{int(matches)}"), key=key),
                                   0, "draft", http_status=201)
                fingerprint = DynamicVoucher.objects.get(pk=draft["id"]).creation_fingerprint
                tombstone = DiscardedVoucherRequest.objects.create(
                    book=self.book, request_key=key,
                    creation_fingerprint=fingerprint if matches else "e" * 64,
                )
                before = self.state()
                response = self.action(draft["id"], "discard")
                if matches:
                    self.assertEqual(response.json(), {"id": draft["id"], "deleted": True})
                    self.assertFalse(DynamicVoucher.objects.filter(pk=draft["id"]).exists())
                else:
                    self.assert_error(response, 500, "internal_error")
                    self.assertEqual(self.state(), before)
                self.assertEqual(list(self.book.discarded_voucher_requests.filter(request_key=key)
                                      .values_list("pk", "creation_fingerprint", "discarded_at")),
                                 [(tombstone.pk, tombstone.creation_fingerprint, tombstone.discarded_at)])

    def test_replacement_rejects_silently_retained_tail_lines(self):
        short = self.balanced("5.31", number="OLD-TAIL")
        long = {**short, "lines": short["lines"] + self.balanced("0.81")["lines"]}
        draft = self.saved(self.post(long), 0, "draft", http_status=201)
        before = self.state()
        with write_fault("w5_ignore_tail", "CREATE TRIGGER w5_ignore_tail BEFORE DELETE ON teaching_dynamicvoucherline "
                           "WHEN OLD.position>=3 BEGIN SELECT RAISE(IGNORE); END"):
            self.assert_error(self.edit(draft["id"], 0, short, ready=True), 500, "internal_error")
            self.assertEqual(self.state(), before)
            with self.assertRaises(DatabaseError):
                dynamic_vouchers.update_voucher(self.owner, self.book.pk, draft["id"], 0, short, ready=True)
            self.assertEqual(self.state(), before)
        self.assert_ledgers("0.00", count=0)
        self.assertEqual(len(self.saved(self.edit(draft["id"], 0, short, ready=True), 1, "ready")["lines"]), 2)

    def test_replacement_position_mismatch_rolls_back_all_write_entries(self):
        formal = self.balanced("7.83", number="POSITION-READY")
        draft = self.balanced("2.72", number="POSITION-DRAFT")
        formal_row = self.saved(self.post(formal, ready=True), 0, "ready", http_status=201)
        draft_row = self.saved(self.post(draft), 0, "draft", http_status=201)
        before = self.state()
        session_id = uuid4()
        edited = self.balanced("4.19", number="POSITION-READY")
        with write_fault("w5_wrong_position", "CREATE TRIGGER w5_wrong_position AFTER INSERT ON teaching_dynamicvoucherline "
                           "WHEN NEW.position=2 BEGIN UPDATE teaching_dynamicvoucherline "
                           "SET position=3 WHERE id=NEW.id; END"):
            self.assert_error(self.edit(formal_row["id"], 0, edited, ready=True,
                                        session_id=str(session_id)), 500, "internal_error")
            self.assertEqual(self.state(), before)
            with self.assertRaises(DatabaseError):
                dynamic_vouchers.update_voucher(self.owner, self.book.pk, formal_row["id"], 0, edited,
                                                 ready=True, session_id=session_id)
            self.assertEqual(self.state(), before)
            with self.assertRaises(DatabaseError):
                dynamic_vouchers.save_draft(self.owner, self.book.pk, {**draft, "memo": "different"},
                                           voucher_id=draft_row["id"], expected_revision=0, session_id=session_id)
            self.assertEqual(self.state(), before)
        self.assert_ledgers("7.83", count=1)

    def test_creation_rejects_stored_amount_drift_with_the_correct_line_count(self):
        key = uuid4()
        payload = self.balanced("2.10", number="WRONG-SCALE")
        before = self.state()
        with write_fault("w5_wrong_scale", "CREATE TRIGGER w5_wrong_scale AFTER INSERT ON teaching_dynamicvoucherline "
                           "WHEN NEW.position=1 BEGIN UPDATE teaching_dynamicvoucherline "
                           "SET debit=2.101 WHERE id=NEW.id; END"):
            with self.assertRaises(DatabaseError):
                dynamic_vouchers.create_voucher(self.owner, self.book.pk, key, payload, ready=True)
            self.assertEqual(self.state(), before)
            with self.assertRaises(DatabaseError):
                dynamic_vouchers.create_voucher_with_result(self.owner, self.book.pk, key, payload, ready=True)
            self.assertEqual(self.state(), before)
            self.assert_error(self.post(payload, key=key, ready=True), 500, "internal_error")
            self.assertEqual(self.state(), before)
        self.assert_ledgers("0.00", count=0)
        created = self.saved(self.post(payload, key=key, ready=True), 0, "ready", http_status=201)
        self.assertEqual(self.post(payload, key=key, ready=True).json(), {"voucher": created, "replayed": True})

    def test_ledger_read_limit_does_not_block_formal_creation_or_reopen(self):
        ready = self.saved(self.post(self.balanced(), ready=True), 0, "ready", http_status=201)
        with patch.object(dynamic_ledgers, "MAX_LEDGER_VOUCHERS", 1):
            second = self.post(self.balanced("2.41", number="SECOND"), ready=True)
            self.saved(second, 0, "ready", http_status=201)
            response = self.client.get(f"/ledgers/books/{self.book.pk}/general/", HTTP_ACCEPT="application/json")
            self.assertEqual(response.status_code, 422, response.content)
            self.saved(self.action(ready["id"], "reopen"), 1, "draft")
            self.assert_ledgers("2.41", count=1)
