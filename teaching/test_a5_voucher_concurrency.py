"""A5-02: real MySQL contention, independent connections and processes."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Barrier, Event
import time
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, connection, connections, transaction
from django.test import Client, TransactionTestCase

from basic_accounting.models import VoucherDraft, VoucherSubmission
from basic_accounting.services import save_workbook
from practice.models import PracticeAttempt
from practice.grading import REFERENCE, grade_a01
from practice.services import DraftConflict, owned_attempts, save_attempt, start_attempt
from practice.views import practice_forms, vouchers_from
from . import commands_queue, dynamic_vouchers as vouchers
from .models import Case, Classroom, Enrollment, Task, DynamicVoucher, DynamicVoucherLine, DiscardedVoucherRequest
from .services import publish_tasks
from .test_accounting_books import source_case, teacher
from .test_dynamic_vouchers import new_book, payload_for


@skipUnless(connection.vendor == "mysql", "requires real InnoDB row locks and connections")
class A5VoucherConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.owner = teacher("a5_teacher")
        self.student = get_user_model().objects.create_user("a5_student")
        self.peer = get_user_model().objects.create_user("a5_peer")
        self.case, _ = Case.objects.get_or_create(code="A01", version=1, defaults={
            "title": "A01", "instructions": "", "mode": Case.Mode.INDIVIDUAL,
        })
        resource, self.source = source_case(self.owner, "A5-02")
        self.book = new_book(self.owner, resource)
        self.path = f"/api/books/{self.book.pk}/vouchers/"

    def connection_id(self):
        with connections["default"].cursor() as cur:
            cur.execute("SELECT CONNECTION_ID()")
            return cur.fetchone()[0]

    def race(self, first, second):
        barrier = Barrier(2)

        def run(fn):
            try:
                cid = self.connection_id()
                barrier.wait(10)
                return cid, fn()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(run, fn) for fn in (first, second)]
            a, b = [f.result(timeout=30) for f in futures]
        self.assertNotEqual(a[0], b[0])
        return a[1], b[1]

    def client_pair(self):
        clients = [Client(), Client()]
        for client in clients:
            client.force_login(self.owner)
        return clients

    def post(self, client, key, payload, **controls):
        return client.post(self.path, {"request_key": str(key), **payload, **controls},
                           content_type="application/json")

    def edit(self, client, key, payload, **controls):
        return client.patch(f"{self.path}{key}/", {"expected_revision": 0, **payload, **controls},
                            content_type="application/json")

    def check_stored(self, voucher_id, expected_memo, expected_revision, count=4):
        item = DynamicVoucher.objects.get(pk=voucher_id)
        self.assertEqual((item.memo, item.revision), (expected_memo, expected_revision))
        self.assertEqual(list(item.lines.values_list("position", flat=True)), list(range(1, count + 1)))
        return item

    def competing_payload(self, index, prefix):
        body = payload_for(self.source, memo=f"{prefix}-{index}")
        # Both valid but unequal sets of amounts. A mixed write cannot pass.
        body["lines"][0]["debit"] = f"{index + 1}.10"
        body["lines"][3]["credit"] = f"{index + 1}.29"
        return body

    def assert_winning_lines(self, item, winner):
        index = int(winner["memo"].rsplit("-", 1)[-1])
        expected = self.competing_payload(index, "unused")["lines"]
        rows = list(item.lines.values_list("account_code", "debit", "credit"))
        self.assertEqual(rows, [(line["account"], Decimal(line["debit"]) if "debit" in line else None,
                                 Decimal(line["credit"]) if "credit" in line else None) for line in expected])

    def test_two_tabs_same_revision_one_wins(self):
        initial = vouchers.create_voucher(self.owner, self.book.pk, uuid4(), payload_for(self.source))
        clients = self.client_pair()
        a, b = self.race(*[
            lambda i=i: self.edit(clients[i], initial["id"], self.competing_payload(i, "tab"),
                                  session_id=str(uuid4()))
            for i in range(2)
        ])
        self.assertEqual(sorted([a.status_code, b.status_code]), [200, 409])
        winner = (a if a.status_code == 200 else b).json()["voucher"]
        loser = b if a.status_code == 200 else a
        self.assertEqual(loser.json()["error"]["code"], "voucher_conflict")
        self.assert_winning_lines(self.check_stored(initial["id"], winner["memo"], 1), winner)

    def test_same_create_key_replayed_once(self):
        clients = self.client_pair()
        key = uuid4()
        body = payload_for(self.source)
        replies = self.race(*[lambda i=i: self.post(clients[i], key, body, ready=True) for i in range(2)])
        self.assertEqual(sorted(r.status_code for r in replies), [200, 201])
        self.assertEqual(len({r.json()["voucher"]["id"] for r in replies}), 1)
        self.assertEqual(DynamicVoucher.objects.filter(book=self.book).count(), 1)
        self.assertEqual(DynamicVoucherLine.objects.filter(voucher__book=self.book).count(), 4)

    def test_distinct_keys_same_number_one_rejected(self):
        clients = self.client_pair()
        replies = self.race(*[lambda i=i: self.post(clients[i], uuid4(), payload_for(self.source), ready=True)
                              for i in range(2)])
        self.assertIn(201, [r.status_code for r in replies])
        failed = next(r for r in replies if r.status_code != 201)
        self.assertIn(failed.status_code, (400, 409, 422), failed.content)
        self.assertEqual(self.book.vouchers.count(), 1)
        self.assertEqual(DynamicVoucherLine.objects.filter(voucher__book=self.book).count(), 4)

    def test_confirm_vs_discard_has_no_torn_state(self):
        original = vouchers.create_voucher(self.owner, self.book.pk, uuid4(), payload_for(self.source))
        clients = self.client_pair()
        a, b = self.race(
            lambda: self.edit(clients[0], original["id"], payload_for(self.source), ready=True),
            lambda: clients[1].post(f"{self.path}{original['id']}/discard/", {"expected_revision": 0},
                                    content_type="application/json"),
        )
        self.assertEqual(sum(r.status_code == 200 for r in (a, b)), 1, (a.content, b.content))
        if a.status_code == 200:
            self.assertEqual(b.status_code, 409)
            self.assertEqual(self.check_stored(original["id"], original["memo"], 1).status, "ready")
            self.assertFalse(DiscardedVoucherRequest.objects.filter(book=self.book).exists())
        else:
            self.assertEqual(a.status_code, 404)
            self.assertFalse(self.book.vouchers.exists())
            self.assertFalse(DynamicVoucherLine.objects.filter(voucher_id=original["id"]).exists())
            self.assertEqual(DiscardedVoucherRequest.objects.filter(book=self.book).count(), 1)

    def test_failed_line_replacement_rolls_back_header_and_lines(self):
        original = vouchers.create_voucher(self.owner, self.book.pk, uuid4(), payload_for(self.source))
        old = vouchers.read_voucher(self.owner, self.book.pk, original["id"])
        real_replace = vouchers.replace_lines

        def fail_after_replace(voucher, lines):
            real_replace(voucher, lines)
            raise IntegrityError("synthetic post-insert failure")

        with patch.object(vouchers, "replace_lines", side_effect=fail_after_replace):
            with self.assertRaises(IntegrityError):
                vouchers.update_voucher(self.owner, self.book.pk, original["id"], 0,
                                        payload_for(self.source, memo="must rollback"))
        self.assertEqual(vouchers.read_voucher(self.owner, self.book.pk, original["id"]), old)

    def test_mysql_constraints_reject_duplicate_number_key_and_line(self):
        key = uuid4()
        original = vouchers.create_voucher(self.owner, self.book.pk, key, payload_for(self.source), ready=True)
        row = DynamicVoucher.objects.get(pk=original["id"])
        for request_key, number in ((key, "OTHER"), (uuid4(), row.number)):
            with self.assertRaises(IntegrityError), transaction.atomic():
                DynamicVoucher.objects.create(book=self.book, request_key=request_key, number=number)
        with self.assertRaises(IntegrityError), transaction.atomic():
            DynamicVoucherLine.objects.create(voucher=row, position=1, debit=Decimal("1"))
        self.assertEqual(row.lines.count(), 4)
        self.assertEqual(self.book.vouchers.count(), 1)

    def test_practice_concurrent_start_and_version_claim(self):
        a, b = self.race(lambda: start_attempt(self.student, self.case).pk,
                         lambda: start_attempt(self.student, self.case).pk)
        self.assertEqual(a, b)

        def save(value):
            try:
                save_attempt(a, self.student, {"memo": value}, 0, submit=False)
                return value
            except DraftConflict:
                return None

        outcomes = self.race(lambda: save("first"), lambda: save("second"))
        winner, = [v for v in outcomes if v is not None]
        row = PracticeAttempt.objects.get(pk=a)
        self.assertEqual((row.revision, row.vouchers), (1, {"memo": winner}))
        self.assertEqual(PracticeAttempt.objects.filter(student=self.student, case=self.case).count(), 1)

    def test_submit_races_autosave_and_grade_matches_only_winning_payload(self):
        attempt = start_attempt(self.student, self.case)
        final = {code: {"memo": "final", "debit_account": debit, "credit_account": credit,
                        "debit_amount": str(amount), "credit_amount": str(amount)}
                 for code, (debit, credit, amount) in REFERENCE.items()}
        draft = {**final, next(iter(final)): {**next(iter(final.values())), "memo": "draft"}}

        def mutate(payload, submit):
            try:
                save_attempt(attempt.pk, self.student, payload, 0, submit=submit)
                return True
            except DraftConflict:
                return False

        saved, submitted = self.race(lambda: mutate(draft, False), lambda: mutate(final, True))
        self.assertNotEqual(saved, submitted)
        attempt.refresh_from_db()
        self.assertEqual(attempt.revision, 1)
        if submitted:
            self.assertIsNotNone(attempt.completed_at)
            self.assertEqual(attempt.vouchers, final)
            self.assertEqual(attempt.grading, grade_a01(final, attempt.opening_balances))
            self.assertEqual(attempt.score, attempt.grading["score"])
        else:
            self.assertIsNone(attempt.completed_at)
            self.assertIsNone(attempt.score)
            self.assertEqual(attempt.vouchers, draft)

    def test_practice_grade_failure_rolls_back_revision_and_content(self):
        attempt = start_attempt(self.student, self.case)
        before = attempt.vouchers
        with patch("practice.services.grade_a01", side_effect=RuntimeError("synthetic grading failure")):
            with self.assertRaises(RuntimeError):
                save_attempt(attempt.pk, self.student, {"new": {}}, 0, submit=True)
        attempt.refresh_from_db()
        self.assertEqual((attempt.revision, attempt.vouchers), (0, before))
        self.assertIsNone(attempt.completed_at)
        self.assertIsNone(attempt.score)

    def test_practice_commands_for_two_students_do_not_lock_shared_case(self):
        attempts = [start_attempt(user, self.case) for user in (self.student, self.peer)]
        bodies = []
        for _ in attempts:
            forms = practice_forms({}, {}, submitting=False)
            self.assertTrue(all(f.is_valid() for _, f in forms))
            bodies.append(vouchers_from(forms))
        held, release = Event(), Event()

        def first():
            try:
                with transaction.atomic():
                    commands_queue.execute(self.student, "practice", attempts[0].pk, "save",
                                           {"revision": 0, "vouchers": bodies[0]})
                    held.set()
                    if not release.wait(20):
                        raise TimeoutError("test lock not released")
            finally:
                connections.close_all()

        def second():
            try:
                with transaction.atomic():
                    commands_queue.execute(self.peer, "practice", attempts[1].pk, "save",
                                           {"revision": 0, "vouchers": bodies[1]})
            finally:
                connections.close_all()

        with ThreadPoolExecutor(2) as pool:
            a = pool.submit(first)
            try:
                self.assertTrue(held.wait(10))
                b = pool.submit(second)
                b.result(timeout=10)  # must complete while first transaction is held
            finally:
                release.set()
            a.result(timeout=10)
        self.assertEqual(list(PracticeAttempt.objects.order_by("pk").values_list("revision", flat=True)), [1, 1])

    def test_reproduce_legacy_join_lock_and_verify_scoped_lock(self):
        first = start_attempt(self.student, self.case)
        second = start_attempt(self.peer, self.case)
        held, release = Event(), Event()

        def lock_legacy():
            try:
                with transaction.atomic():
                    # The exact pre-fix query shape: joined Case is also locked.
                    owned_attempts(self.student).select_for_update().get(pk=first.pk)
                    held.set()
                    if not release.wait(20):
                        raise TimeoutError("test lock not released")
            finally:
                connections.close_all()

        def probe():
            try:
                with self.assertRaises(OperationalError) as error, transaction.atomic():
                    owned_attempts(self.peer).select_for_update(nowait=True).get(pk=second.pk)
                self.assertEqual(error.exception.args[0], 3572)  # ER_LOCK_NOWAIT
                with transaction.atomic():
                    scoped = owned_attempts(self.peer).select_for_update(of=("self",), nowait=True).get(pk=second.pk)
                    self.assertEqual(scoped.pk, second.pk)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(2) as pool:
            a = pool.submit(lock_legacy)
            try:
                self.assertTrue(held.wait(10))
                pool.submit(probe).result(timeout=10)
            finally:
                release.set()
            a.result(timeout=10)

    def classroom_task(self):
        room = Classroom.objects.create(name="A5", teacher=self.owner)
        Enrollment.objects.create(classroom=room, student=self.student)
        publish_tasks(room, self.case, uuid4())
        return Task.objects.get(student=self.student)

    def test_a01_competing_save_and_submit(self):
        task = self.classroom_task()
        save_workbook(task.pk, self.student, {"old": {}}, 0, 0, False)

        def write(submit):
            try:
                save_workbook(task.pk, self.student, {"winning": submit}, 0, 1, submit)
                return True
            except ValidationError:
                return False

        saved, submitted = self.race(lambda: write(False), lambda: write(True))
        self.assertNotEqual(saved, submitted)
        task.refresh_from_db()
        if submitted:
            self.assertEqual((task.status, task.revision), (Task.Status.SUBMITTED, 1))
            self.assertFalse(VoucherDraft.objects.filter(task=task).exists())
            self.assertEqual(VoucherSubmission.objects.get(event__task=task).vouchers, {"winning": True})
        else:
            self.assertEqual((task.status, task.revision), (Task.Status.PENDING, 0))
            self.assertEqual(VoucherDraft.objects.get(task=task).version, 2)
            self.assertFalse(VoucherSubmission.objects.filter(event__task=task).exists())

    def test_a01_submission_failure_rolls_back_event_status_and_draft(self):
        task = self.classroom_task()
        save_workbook(task.pk, self.student, {"old": {}}, 0, 0, False)
        with patch.object(VoucherSubmission.objects, "create", side_effect=IntegrityError("synthetic failure")):
            with self.assertRaises(IntegrityError):
                save_workbook(task.pk, self.student, {"new": {}}, 0, 1, True)
        task.refresh_from_db()
        self.assertEqual((task.status, task.revision), (Task.Status.PENDING, 0))
        self.assertFalse(task.events.exists())
        draft = VoucherDraft.objects.get(task=task)
        self.assertEqual((draft.version, draft.vouchers), (1, {"old": {}}))

    def test_real_separate_processes_compete_for_guarded_http_revision(self):
        original = vouchers.create_voucher(self.owner, self.book.pk, uuid4(), payload_for(self.source))
        # Child settings target only the test schema already created by Django.
        env = dict(os.environ, ACCOUNTING_MYSQL_DATABASE=connection.settings_dict["NAME"],
                   DJANGO_SETTINGS_MODULE="platform_config.settings_mysql", ACCOUNTING_DRAFT_KAFKA="0")
        self.assertTrue(env["ACCOUNTING_MYSQL_DATABASE"].startswith("test_"))
        program = """
import django, json, os, sys, time
from pathlib import Path
django.setup()
from django.contrib.auth import get_user_model
from django.db import connection, connections
from django.test import Client
root, index = Path(sys.argv[1]), sys.argv[2]
data = json.loads((root / (index + ".input")).read_text())
client = Client(HTTP_HOST="127.0.0.1")
client.force_login(get_user_model().objects.get(username=data["owner"]))
with connection.cursor() as cur:
    cur.execute("SELECT CONNECTION_ID()")
    cid = cur.fetchone()[0]
(root / (index + ".ready")).touch()
end = time.monotonic() + 20
while not (root / "go").exists():
    if time.monotonic() > end: raise TimeoutError("barrier")
    time.sleep(.025)
response = client.patch(data["path"], data["payload"], content_type="application/json")
print(json.dumps({"pid":os.getpid(),"cid":cid,"status":response.status_code,"body":response.json()}), flush=True)
connections.close_all()
"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            children = []
            try:
                for i in range(2):
                    (root / f"{i}.input").write_text(json.dumps({
                        "owner": self.owner.username, "path": f"{self.path}{original['id']}/",
                        "payload": {**self.competing_payload(i, "process"), "expected_revision": 0},
                    }), encoding="utf-8")
                    child = subprocess.Popen([sys.executable, "-c", program, temp, str(i)],
                                             env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    children.append(child)
                deadline = time.monotonic() + 15
                while not all((root / f"{i}.ready").exists() for i in range(2)):
                    if time.monotonic() >= deadline or any(c.poll() is not None for c in children):
                        self.fail("child process failed to reach SQL connection barrier")
                    time.sleep(.025)
                (root / "go").touch()
                outcomes = []
                for child in children:
                    out, err = child.communicate(timeout=30)
                    self.assertEqual(child.returncode, 0, err.decode(errors="replace"))
                    outcomes.append(json.loads(out))
            finally:
                (root / "go").touch()
                for child in children:
                    if child.poll() is None:
                        child.terminate()
                        child.wait(10)
        self.assertEqual(len({r["pid"] for r in outcomes}), 2)
        self.assertEqual(len({r["cid"] for r in outcomes}), 2)
        self.assertEqual(sorted(r["status"] for r in outcomes), [200, 409])
        winner = next(r["body"]["voucher"] for r in outcomes if r["status"] == 200)
        self.assert_winning_lines(self.check_stored(original["id"], winner["memo"], 1), winner)
