"""W2 initialization service concurrency with separate SQLite connections."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import connection, connections
from django.test import TransactionTestCase

from . import accounting_books as books
from .models import AccountingBook, CaseAssessment, CaseContent, CaseDocumentAttachment
from .test_accounting_books import source_case, teacher


class BookCreationResultTests(TransactionTestCase):
    def setUp(self):
        self.owner = teacher("w2-owner")
        self.other = teacher("w2-other")
        self.first, self.source = source_case(self.owner, "W2-FIRST")
        self.second, _ = source_case(self.owner, "W2-SECOND")
        self.third, _ = source_case(self.other, "W2-THIRD")

    def concurrent(self, other, resource):
        key = uuid4()
        source_read = Event()
        writer_attempt = Event()
        release = Event()
        read_source = books.read_source_content

        def hold_source(query):
            if not source_read.is_set():
                source_read.set()
                if not release.wait(15):
                    raise RuntimeError("Second connection did not attempt initialization.")
            return read_source(query)

        def call(actor, target, *, second=False):
            def observe(execute, sql, params, many, context):
                if sql == "BEGIN IMMEDIATE":
                    writer_attempt.set()
                return execute(sql, params, many, context)

            try:
                if second:
                    with connection.execute_wrapper(observe):
                        book, created = books.initialize_book_with_result(actor, target.pk, key, draft_revision=4)
                else:
                    book, created = books.initialize_book_with_result(actor, target.pk, key, draft_revision=4)
                return book.pk, created
            except ValidationError as exc:
                return exc.code
            finally:
                connections.close_all()

        with patch.object(books, "read_source_content", side_effect=hold_source), ThreadPoolExecutor(2) as pool:
            first = pool.submit(call, self.owner, self.first)
            try:
                self.assertTrue(source_read.wait(15))
                second = pool.submit(call, other, resource, second=True)
                self.assertTrue(writer_attempt.wait(15))
            finally:
                release.set()
            return key, first.result(timeout=15), second.result(timeout=15)

    def assert_complete(self, count):
        self.assertEqual(AccountingBook.objects.count(), count)
        self.assertEqual(CaseContent.objects.filter(book__isnull=False).count(), count)
        self.assertEqual(CaseAssessment.objects.filter(content__book__isnull=False).count(), count)
        self.assertEqual(CaseDocumentAttachment.objects.filter(content__book__isnull=False).count(), count)

    def test_same_teacher_key_and_source_reports_one_creation(self):
        key, first, second = self.concurrent(self.owner, self.first)
        self.assertEqual(first[0], second[0])
        self.assertEqual((first[1], second[1]), (True, False))
        self.assert_complete(1)
        book, created = books.initialize_book_with_result(self.owner, self.first.pk, key, draft_revision=4)
        self.assertEqual((book.pk, created), second)
        existing = books.initialize_book(self.owner, self.first.pk, key, draft_revision=4)
        self.assertIsInstance(existing, AccountingBook)
        self.assertEqual(existing.pk, book.pk)

    def test_same_teacher_and_key_conflicts_on_other_source(self):
        _, first, second = self.concurrent(self.owner, self.second)
        self.assertIs(first[1], True)
        self.assertEqual(second, "book_request_conflict")
        self.assert_complete(1)

    def test_different_teachers_can_use_same_key(self):
        _, first, second = self.concurrent(self.other, self.third)
        self.assertNotEqual(first[0], second[0])
        self.assertEqual((first[1], second[1]), (True, True))
        self.assert_complete(2)
