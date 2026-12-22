"""Compile actual A5-R2 ORM query shapes with the MySQL 8.0.23 dialect.

No database connection, broker, service or load generator is created. This
proves SQL generation only, not server execution, query plans or row locking.
"""
from unittest.mock import Mock, patch
from uuid import uuid4

from django.contrib.auth.models import User
from django.core import signing
from django.db.models import QuerySet
from django.db.models.sql import UpdateQuery
from django.test import RequestFactory, SimpleTestCase
from django.utils import timezone

from teaching import commands_queue
from . import services, views
from .models import PracticeAttempt


class CapturedQuery(Exception):
    pass


class MysqlSqlShapeTests(SimpleTestCase):
    def setUp(self):
        import pymysql
        pymysql.install_as_MySQLdb()
        from django.db.backends.mysql.base import DatabaseWrapper

        self.db = DatabaseWrapper({"ENGINE": "django.db.backends.mysql", "NAME": "unused",
                                   "HOST": "127.0.0.1", "PORT": "1", "TIME_ZONE": None,
                                   "OPTIONS": {}, "AUTOCOMMIT": True}, alias="compiler_only")
        self.db.mysql_server_data = {"version": "8.0.23", "sql_mode": "STRICT_TRANS_TABLES",
                                     "default_storage_engine": "InnoDB", "sql_auto_is_null": False,
                                     "lower_case_table_names": True, "has_zoneinfo_database": True}
        self.db.ensure_connection = Mock(side_effect=AssertionError("No live connection allowed"))
        self.db.get_autocommit = Mock(return_value=False)
        self.user = User(pk=101, username="synthetic")
        self.factory = RequestFactory()
        self.sql = None

    def tearDown(self):
        self.db.ensure_connection.assert_not_called()

    def compile(self, query):
        sql, params = query.get_compiler(connection=self.db).as_sql()
        self.sql = sql
        self.params = params
        print(f"{self._testMethodName}: {sql}")
        return sql

    def capture_get(self, queryset, *args, **kwargs):
        self.compile(queryset.filter(*args, **kwargs).query)
        raise CapturedQuery

    def capture_first(self, queryset):
        self.compile(queryset.order_by("pk")[:1].query)
        raise CapturedQuery

    def test_mysql_conditional_update(self):
        def capture_update(queryset, **values):
            query = queryset.query.chain(UpdateQuery)
            query.add_update_values(values)
            self.compile(query)
            return 1

        with patch.object(QuerySet, "update", autospec=True, side_effect=capture_update):
            changed = services._claim_revision(PracticeAttempt.objects.filter(pk=301, student=101),
                                               {"A01-01": {"memo": "synthetic"}}, 7, timezone.now())
        self.assertEqual(changed, 1)
        self.assertTrue(self.sql.startswith("UPDATE `practice_practiceattempt`"))
        self.assertIn("`completed_at` IS NULL", self.sql)
        self.assertIn("`revision` + %s", self.sql)
        for field in ("student_id", "id", "revision"):
            self.assertIn(f"`{field}` = %s", self.sql.split(" WHERE ")[1])
        self.assertNotIn("JOIN", self.sql)

    def test_mysql_submit_lock_targets_only_attempt(self):
        with patch("practice.access.can_practice", return_value=True), patch.object(
            QuerySet, "get", autospec=True, side_effect=self.capture_get
        ), self.assertRaises(CapturedQuery):
            commands_queue.execute(self.user, "practice", 301, "submit", {"revision": 7})
        self.assertIn("FOR UPDATE OF `practice_practiceattempt`", self.sql)
        self.assertNotIn("JOIN", self.sql)
        for omitted in ("`vouchers`", "`grading`", "`opening_balances`"):
            self.assertNotIn(omitted, self.sql)
        self.assertIn("`student_id` = %s", self.sql)
        self.assertIn("`id` = %s", self.sql)

    def test_mysql_draft_confirmation_projection(self):
        request = self.factory.post("/practice/301/autosave/status/", {"ticket": "synthetic"})
        request.user = self.user
        with patch("practice.access.can_practice", return_value=True), patch.object(
            QuerySet, "get", autospec=True, side_effect=self.capture_get
        ), self.assertRaises(CapturedQuery):
            views.autosave_status(request, 301)
        for col in ("vouchers", "revision", "completed_at", "student_id"):
            self.assertIn(f"`{col}`", self.sql)
        for col in ("grading", "opening_balances"):
            self.assertNotIn(f"`{col}`", self.sql)
        self.assertIn("`student_id` = %s", self.sql)
        self.assertIn("`id` = %s", self.sql)
        self.assertNotIn("FOR UPDATE", self.sql)

    def test_mysql_command_confirmation_projection(self):
        ticket = signing.dumps([str(uuid4()), self.user.pk, "/practice/history/"], salt=commands_queue.SALT)
        request = self.factory.post("/commands/receipt/", {"ticket": ticket})
        request.user = self.user
        with patch.object(QuerySet, "first", autospec=True, side_effect=self.capture_first), self.assertRaises(CapturedQuery):
            commands_queue.receipt(request)
        self.assertIn("`error`", self.sql)
        self.assertIn("`actor_id` = %s", self.sql)
        self.assertIn("`command_id` = %s", self.sql)
        self.assertNotIn("`payload_fingerprint`", self.sql)
        self.assertNotIn("`created_at`", self.sql)
        self.assertNotIn("JOIN", self.sql)
