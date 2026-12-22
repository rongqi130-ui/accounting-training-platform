"""A5-03 MySQL consistency-boundary regressions with independent connections."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, connection, connections, transaction
from django.db.models.query import QuerySet
from django.test import Client, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from . import dynamic_training as training
from .models import AccountingBook, Classroom, DynamicSubmission, Enrollment, Task
from .teaching_publish import assign_case, initialize_student_book, publish_case
from .test_accounting_books import source_case
from .test_dynamic_training import calculated_amounts, fixture, post_voucher
from .test_teaching_publish import settings


@skipUnless(connection.vendor == "mysql", "requires InnoDB row-lock semantics")
class ScoringConsistencyBoundaryTests(TransactionTestCase):
    def setUp(self):
        self.owner, _, self.student, other, self.classroom = fixture()
        # A single target task ensures archive rejection is not explained by
        # an unrelated classmate's still-pending task.
        Enrollment.objects.filter(classroom=self.classroom, student=other).delete()
        resource, _ = source_case(self.owner, "A5-03")
        case = publish_case(self.owner, resource.pk, resource.revision)
        self.assignment = assign_case(self.owner, self.classroom, case, uuid4(),
                                      **{**settings(), "attempt_limit": 2})
        self.task = self.assignment.publication.tasks.get(student=self.student)
        self.assertEqual(self.assignment.publication.tasks.count(), 1)
        self.book, _ = initialize_student_book(self.student, self.task.pk)
        self.voucher = post_voucher(self.student, self.book, case.content_snapshot.transactions[0], "A5-1")
        self.amounts = calculated_amounts(self.student, self.book)
        self.revision = training.save_report(self.student, self.task.pk, self.task.revision, self.amounts)

    def test_deadline_crossed_while_waiting_for_book_prevents_new_submission(self):
        waiting, expired = Event(), Event()
        start = self.assignment.starts_at + timedelta(seconds=1)
        end = self.assignment.ends_at + timedelta(seconds=1)
        key = uuid4()

        def clock():
            return end if expired.is_set() else start

        def capture(execute, sql, params, many, context):
            if "FOR UPDATE" in sql.upper() and "teaching_accountingbook" in sql.lower():
                waiting.set()
            return execute(sql, params, many, context)

        def send():
            try:
                with connections["default"].execute_wrapper(capture):
                    return training.submit(self.student, self.task.pk, self.revision, key)
            finally:
                connections.close_all()

        with patch("teaching.student_access.now", side_effect=clock):
            with ThreadPoolExecutor(1) as pool:
                with transaction.atomic():
                    # Mimic a voucher transaction that holds the book row.
                    AccountingBook.objects.select_for_update().get(pk=self.book.pk)
                    result = pool.submit(send)
                    self.assertTrue(waiting.wait(10), "submit did not reach book lock")
                    expired.set()
                with self.assertRaises(ValidationError) as error:
                    result.result(timeout=15)
        self.assertEqual(error.exception.error_dict["status"][0].code, "task_locked")
        self.task.refresh_from_db()
        self.assertEqual((self.task.status, self.task.revision), (Task.Status.PENDING, self.revision))
        self.assertFalse(self.task.dynamic_submissions.exists())
        self.assertFalse(self.task.events.exists())
        self.assertEqual(self.task.report_draft.amounts, self.amounts)

    def test_expired_same_request_replay_returns_original_frozen_result(self):
        key = uuid4()
        original = training.submit(self.student, self.task.pk, self.revision, key)
        self.assertEqual(original.score, 100)
        with patch("teaching.student_access.now", return_value=self.assignment.ends_at + timedelta(seconds=1)):
            replay = training.submit(self.student, self.task.pk, self.revision, key)
            with self.assertRaises(ValidationError):
                training.submit(self.student, self.task.pk, self.revision, uuid4())
        self.assertEqual((replay.pk, replay.snapshot, replay.grading), (original.pk, original.snapshot, original.grading))
        self.assertEqual(self.task.dynamic_submissions.count(), 1)
        self.assertEqual(self.task.events.count(), 1)

    def test_archive_cannot_finalize_class_during_scoring_or_after_submission(self):
        admin = get_user_model().objects.create_superuser("a503_admin", password="test-only")
        client = Client()
        client.force_login(admin)
        # A stale archive request must still recheck all tasks at approval.
        Classroom.objects.filter(pk=self.classroom.pk).update(archive_requested_at=timezone.now())
        path = reverse("class_archive", args=[self.classroom.pk])
        scoring, release = Event(), Event()
        original = training.grade_submission

        def hold(*args, **kwargs):
            scoring.set()
            if not release.wait(20):
                raise TimeoutError("test release not signalled")
            return original(*args, **kwargs)

        def send():
            try:
                return training.submit(self.student, self.task.pk, self.revision, uuid4())
            finally:
                connections.close_all()

        with patch.object(training, "grade_submission", side_effect=hold):
            with ThreadPoolExecutor(1) as pool:
                future = pool.submit(send)
                try:
                    self.assertTrue(scoring.wait(10))
                    response = client.post(path, {"action": "archive"})
                    self.assertEqual(response.status_code, 302)
                    self.classroom.refresh_from_db()
                    self.assertIsNone(self.classroom.archived_at)
                finally:
                    release.set()
                result = future.result(timeout=15)
        self.assertEqual(result.score, 100)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, Task.Status.SUBMITTED)
        self.assertEqual(client.post(path, {"action": "archive"}).status_code, 302)
        self.classroom.refresh_from_db()
        self.assertIsNone(self.classroom.archived_at)
        original_snapshot = result.snapshot
        training.return_to_student(self.owner, self.task.pk, self.task.revision, "review again")
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, Task.Status.RETURNED)
        self.assertEqual(client.post(path, {"action": "archive"}).status_code, 302)
        self.classroom.refresh_from_db()
        self.assertIsNone(self.classroom.archived_at)
        self.assertEqual(DynamicSubmission.objects.get(pk=result.pk).snapshot, original_snapshot)

    def test_submission_creation_failure_rolls_back_event_score_and_task_revision(self):
        before = (self.task.dynamic_submissions.count(), self.task.events.count())
        real_create = QuerySet.create
        key = uuid4()

        def create(query, **kwargs):
            if query.model is DynamicSubmission:
                # The event INSERT already happened in this transaction.
                self.assertEqual(self.task.events.count(), before[1] + 1)
                raise IntegrityError("synthetic submission insert failure")
            return real_create(query, **kwargs)

        with patch.object(QuerySet, "create", create):
            with self.assertRaises(IntegrityError):
                training.submit(self.student, self.task.pk, self.revision, key)
        self.task.refresh_from_db()
        self.assertEqual((self.task.dynamic_submissions.count(), self.task.events.count()), before)
        self.assertEqual((self.task.status, self.task.revision), (Task.Status.PENDING, self.revision))
        self.assertEqual(self.task.report_draft.amounts, self.amounts)
        self.assertTrue(connection.get_autocommit())
        recovered = training.submit(self.student, self.task.pk, self.revision, key)
        self.assertEqual(recovered.score, 100)
        self.assertEqual(self.task.dynamic_submissions.count(), before[0] + 1)
        self.assertEqual(self.task.events.count(), before[1] + 1)

    def test_scoring_holds_only_its_task_and_book_while_another_book_completes(self):
        case = self.assignment.publication.case
        other_assignment = assign_case(
            self.owner, self.classroom, case, uuid4(), **{**settings(), "attempt_limit": 2})
        other_task = other_assignment.publication.tasks.get(student=self.student)
        other_book, _ = initialize_student_book(self.student, other_task.pk)
        post_voucher(self.student, other_book, case.content_snapshot.transactions[0], "A5-2")
        other_revision = training.save_report(self.student, other_task.pk, other_task.revision,
                                              calculated_amounts(self.student, other_book))
        scoring, release = Event(), Event()
        original = training.grade_submission

        def hold(user, book, task, snapshot):
            if task.pk == self.task.pk:
                scoring.set()
                if not release.wait(20):
                    raise TimeoutError("test release not signalled")
            return original(user, book, task, snapshot)

        def work():
            try:
                return training.submit(self.student, self.task.pk, self.revision, uuid4())
            finally:
                connections.close_all()

        with patch.object(training, "grade_submission", side_effect=hold):
            with ThreadPoolExecutor(1) as pool:
                first = pool.submit(work)
                try:
                    self.assertTrue(scoring.wait(10))
                    # NOWAIT detects the locks immediately without triggering
                    # a lock-wait timeout, deadlock, or external service.
                    for model, pk in ((Task, self.task.pk), (AccountingBook, self.book.pk)):
                        with self.assertRaises(OperationalError) as error, transaction.atomic():
                            model.objects.select_for_update(nowait=True).get(pk=pk)
                        self.assertEqual(error.exception.args[0], 3572)
                    self.assertTrue(connection.get_autocommit())
                    # The unrelated task/book must be independently writable.
                    with transaction.atomic():
                        Task.objects.select_for_update(nowait=True).get(pk=other_task.pk)
                        AccountingBook.objects.select_for_update(nowait=True).get(pk=other_book.pk)
                        second = training.submit(self.student, other_task.pk, other_revision, uuid4())
                        self.assertEqual(second.score, 100)
                    self.assertFalse(first.done())
                finally:
                    release.set()
                primary = first.result(timeout=15)
        self.assertEqual(primary.score, 100)
        self.assertEqual(primary.snapshot["book_id"], str(self.book.pk))
        self.assertEqual(second.snapshot["book_id"], str(other_book.pk))

