"""Bounded SQL/semantic regression tests; no broker, load test or live service."""
from uuid import uuid4

from django.contrib.auth.models import User
from django.core import signing
from django.db import connection, transaction
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from basic_accounting.forms import voucher_forms
from teaching import commands_queue
from teaching.models import Case, CommandReceipt
from . import draft_queue
from .models import PracticeAttempt
from .services import save_attempt, save_queued_draft, start_attempt
from .views import practice_forms, vouchers_from


@override_settings(DRAFT_KAFKA_NAMESPACE="a507r2_test", DRAFT_KAFKA_ENABLED=True)
class CapacityOptimizationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("a507r2_student")
        self.other = User.objects.create_user("a507r2_other")
        case, _ = Case.objects.get_or_create(code="A01", version=1, defaults={
            "title": "A01", "instructions": "", "mode": Case.Mode.INDIVIDUAL,
        })
        self.attempt = start_attempt(self.user, case)
        self.client.force_login(self.user)
        self.vouchers = self.canonical("first")

    def canonical(self, memo):
        rows = voucher_forms({"A01-01-memo": memo}, {}, submitting=False)
        self.assertTrue(all(form.is_valid() for _, form in rows))
        return vouchers_from(rows)

    def statements(self, capture, table, verb):
        return [q["sql"].lower() for q in capture.captured_queries
                if q["sql"].lstrip().lower().startswith(verb) and table in q["sql"].lower()]

    def test_winning_draft_removes_readback(self):
        with CaptureQueriesContext(connection) as old:
            save_attempt(self.attempt.pk, self.user, self.vouchers, 0, submit=False)
        with CaptureQueriesContext(connection) as new:
            self.assertTrue(save_queued_draft(self.attempt.pk, self.user.pk, self.canonical("second"), 1))
        self.assertEqual(len(self.statements(old, "practice_practiceattempt", "update")), 1)
        self.assertEqual(len(self.statements(old, "practice_practiceattempt", "select")), 1)
        self.assertEqual(len(self.statements(new, "practice_practiceattempt", "update")), 1)
        self.assertEqual(len(self.statements(new, "practice_practiceattempt", "select")), 0)
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.revision, 2)
        self.assertEqual(self.attempt.vouchers, self.canonical("second"))

    def test_replay_conflict_ownership_completion_and_missing(self):
        pk = self.attempt.pk
        self.assertTrue(save_queued_draft(pk, self.user.pk, self.vouchers, 0))
        with CaptureQueriesContext(connection) as queries:
            self.assertTrue(save_queued_draft(pk, self.user.pk, self.vouchers, 0))
        selects = self.statements(queries, "practice_practiceattempt", "select")
        self.assertEqual(len(selects), 1)
        self.assertNotIn("opening_balances", selects[0])
        self.assertNotIn("grading", selects[0])
        self.assertFalse(save_queued_draft(pk, self.user.pk, self.canonical("conflict"), 0))
        self.assertFalse(save_queued_draft(pk, self.other.pk, self.vouchers, 1))
        self.assertTrue(save_queued_draft(pk, self.user.pk, self.canonical("new"), 1))
        self.assertFalse(save_queued_draft(pk, self.user.pk, self.vouchers, 0))
        PracticeAttempt.objects.filter(pk=pk).update(completed_at=timezone.now(), score=100)
        self.assertFalse(save_queued_draft(pk, self.user.pk, self.canonical("new"), 1))
        self.assertFalse(save_queued_draft(pk, self.user.pk, self.vouchers, 2))
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.revision, 2)
        self.assertEqual(self.attempt.vouchers, self.canonical("new"))
        self.attempt.delete()
        self.assertFalse(save_queued_draft(pk, self.user.pk, self.vouchers, 2))

    def test_queued_write_still_rolls_back_with_outer_batch(self):
        with self.assertRaisesRegex(RuntimeError, "later failure"):
            with transaction.atomic():
                self.assertTrue(save_queued_draft(self.attempt.pk, self.user.pk, self.vouchers, 0))
                raise RuntimeError("later failure")
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.revision, 0)
        self.assertNotEqual(self.attempt.vouchers, self.vouchers)

    def test_draft_confirmation_projected_single_snapshot(self):
        url = reverse("practice:autosave_status", args=[self.attempt.pk])
        event = draft_queue.event_for(self.attempt, 0, self.vouchers)
        ticket = {"ticket": draft_queue.ticket(event)}
        for expected in ("queued", "saved", "conflict", "completed"):
            if expected == "saved":
                save_queued_draft(self.attempt.pk, self.user.pk, self.vouchers, 0)
            if expected == "conflict":
                save_queued_draft(self.attempt.pk, self.user.pk, self.canonical("next"), 1)
            if expected == "completed":
                PracticeAttempt.objects.filter(pk=self.attempt.pk).update(completed_at=timezone.now(), score=100)
            with CaptureQueriesContext(connection) as queries:
                response = self.client.post(url, ticket)
            self.assertEqual(response.status_code, {"queued": 202, "saved": 200}.get(expected, 409))
            self.assertEqual(response.json()["status"], expected)
            selects = self.statements(queries, "practice_practiceattempt", "select")
            self.assertEqual(len(selects), 1)
            self.assertIn("vouchers", selects[0])
            self.assertNotIn("opening_balances", selects[0])
            self.assertNotIn("grading", selects[0])
        self.assertEqual(self.client.post(url, {"ticket": "bad"}).status_code, 400)
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(url, ticket).status_code, 404)

    def test_command_receipt_only_reads_status(self):
        url = reverse("command_receipt")
        cid = uuid4()
        ticket = {"ticket": signing.dumps([str(cid), self.user.pk, "/result/"], salt=commands_queue.SALT)}
        for expected in (202, 200, 409):
            if expected == 200:
                CommandReceipt.objects.create(command_id=cid, actor_id=self.user.pk, payload_fingerprint="a" * 64)
            if expected == 409:
                CommandReceipt.objects.filter(command_id=cid).update(error="conflict")
            with CaptureQueriesContext(connection) as queries:
                response = self.client.post(url, ticket)
            self.assertEqual(response.status_code, expected)
            selects = self.statements(queries, "teaching_commandreceipt", "select")
            self.assertEqual(len(selects), 1)
            self.assertNotIn("payload_fingerprint", selects[0])
            self.assertNotIn("created_at", selects[0])
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(url, ticket).status_code, 400)

    def test_consumer_form_validation_matches_browser_forms(self):
        for data in ({"A01-01-memo": "memo"}, {"A01-01-debit_amount": "12.50"},
                     {"A01-01-debit_amount": "invalid"}, {"A01-01-debit_amount": "-1"},
                     {"A01-01-debit_account": "bad"}, {"A01-01-memo": "x" * 121}):
            for submit in (False, True):
                ui = practice_forms(data, {}, submitting=submit)
                worker = voucher_forms(data, {}, submitting=submit)
                self.assertEqual([f.is_valid() for _, f in ui], [f.is_valid() for _, f in worker])
                self.assertEqual(vouchers_from(ui), vouchers_from(worker))
                self.assertEqual([f.errors.as_data().keys() for _, f in ui],
                                 [f.errors.as_data().keys() for _, f in worker])

    def test_submit_lock_projection_and_full_score(self):
        fields = {}
        for code, debit, credit, amount in (("A01-01", "6602", "1002", "600.00"),
                                             ("A01-02", "1002", "6001", "2000.00"),
                                             ("A01-03", "1001", "1002", "500.00")):
            for name, value in (("memo", code), ("debit_account", debit), ("credit_account", credit),
                                ("debit_amount", amount), ("credit_amount", amount)):
                fields[f"{code}-{name}"] = value
        rows = practice_forms(fields, {}, submitting=True)
        self.assertTrue(all(form.is_valid() for _, form in rows))
        vouchers = vouchers_from(rows)
        with CaptureQueriesContext(connection) as queries:
            commands_queue.execute(self.user, "practice", self.attempt.pk, "submit",
                                   {"revision": 0, "vouchers": vouchers})
        selects = self.statements(queries, "practice_practiceattempt", "select")
        self.assertEqual(len(selects), 2)
        # First query is the lock acquisition / revision check, second is the
        # existing save_attempt read used to calculate the complete grading.
        self.assertNotIn("teaching_case", selects[0])
        for field in ("opening_balances", "grading", "vouchers"):
            self.assertNotIn(field, selects[0])
        self.assertIn("opening_balances", selects[1])
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.score, 100)
        self.assertEqual(self.attempt.revision, 1)
        self.assertEqual(self.attempt.vouchers, vouchers)
        self.assertIsNotNone(self.attempt.completed_at)
