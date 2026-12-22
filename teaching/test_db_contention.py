"""Contention handling added for the dual-Waitress/Nginx consistency review."""
import json
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import OperationalError
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase

from platform_config.db_busy import DatabaseBusyMiddleware
from teaching.book_api import guarded_view

from .services import retry_sqlite_write


def fake_request(path="/tasks/"):
    return RequestFactory().get(path)


class RetryDeadlockTests(SimpleTestCase):
    def test_mysql_deadlock_retries_complete_transaction(self):
        attempts = []

        def operation():
            attempts.append(1)
            if len(attempts) < 3:
                raise OperationalError(1213, "Deadlock found when trying to get lock")
            return "committed"

        with patch("teaching.services.connection") as service_connection, \
                patch("platform_config.db_errors.connection") as error_connection:
            service_connection.vendor = "mysql"
            service_connection.in_atomic_block = False
            error_connection.vendor = "mysql"
            result = retry_sqlite_write(operation, busy=ValidationError("busy", code="db_busy"))
        self.assertEqual(result, "committed")
        self.assertEqual(len(attempts), 3)

    def test_exhausted_deadlock_raises_clear_busy_error(self):
        def operation():
            raise OperationalError(1213, "Deadlock found when trying to get lock")

        with patch("teaching.services.connection") as service_connection, \
                patch("platform_config.db_errors.connection") as error_connection:
            service_connection.vendor = "mysql"
            service_connection.in_atomic_block = False
            error_connection.vendor = "mysql"
            with self.assertRaises(ValidationError) as failure:
                retry_sqlite_write(operation, busy=ValidationError("busy", code="db_busy"))
        self.assertEqual(failure.exception.error_list[0].code, "db_busy")

    def test_mysql_lock_wait_timeout_is_not_retried(self):
        attempts = []

        def operation():
            attempts.append(1)
            raise OperationalError(1205, "Lock wait timeout exceeded")

        with patch("teaching.services.connection") as service_connection, \
                patch("platform_config.db_errors.connection") as error_connection:
            service_connection.vendor = "mysql"
            service_connection.in_atomic_block = False
            error_connection.vendor = "mysql"
            with self.assertRaises(OperationalError):
                retry_sqlite_write(operation, busy=ValidationError("busy", code="db_busy"))
        self.assertEqual(len(attempts), 1)


class BusyBoundaryTests(SimpleTestCase):
    def middleware(self):
        return DatabaseBusyMiddleware(lambda request: HttpResponse("ok"))

    def test_middleware_maps_lock_timeout_and_deadlock_to_503(self):
        for code in (1205, 1213):
            with self.subTest(code=code), \
                    patch("platform_config.db_errors.connection") as error_connection:
                error_connection.vendor = "mysql"
                response = self.middleware().process_exception(
                    fake_request(), OperationalError(code, "contention"))
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response["Retry-After"], "1")
                self.assertIn("系统繁忙", response.content.decode())

    def test_middleware_returns_json_for_api_paths(self):
        with patch("platform_config.db_errors.connection") as error_connection:
            error_connection.vendor = "mysql"
            response = self.middleware().process_exception(
                fake_request("/api/books/"), OperationalError(1213, "deadlock"))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response["Content-Type"], "application/json")
        self.assertEqual(json.loads(response.content)["error"]["code"], "db_busy")

    def test_middleware_ignores_unrelated_errors(self):
        with patch("platform_config.db_errors.connection") as error_connection:
            error_connection.vendor = "mysql"
            self.assertIsNone(self.middleware().process_exception(
                fake_request(), OperationalError(2006, "server gone away")))
            self.assertIsNone(self.middleware().process_exception(
                fake_request(), ValueError("unrelated")))

    def test_book_api_maps_uncaught_contention_to_503(self):
        def failing(request):
            raise OperationalError(1213, "deadlock")

        view = guarded_view(failing)
        with patch("platform_config.db_errors.connection") as error_connection:
            error_connection.vendor = "mysql"
            response = view(fake_request("/api/books/"))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(json.loads(response.content)["error"]["code"], "book_busy")
