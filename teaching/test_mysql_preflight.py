from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase

from .management.commands.check_platform_mysql import verify_pages
from .models import Classroom


class MySQLPreflightTests(TestCase):
    def test_check_does_not_change_accounts_or_sessions(self):
        teacher = get_user_model().objects.create_user("test_teacher")
        Classroom.objects.bulk_create([Classroom(teacher=teacher, name=str(i)) for i in range(41)])
        self.assertEqual(verify_pages(), 40)
        self.assertEqual(list(get_user_model().objects.values_list("username", flat=True)), ["test_teacher"])
        self.assertFalse(Session.objects.exists())

    def test_failure_rolls_back(self):
        with patch("teaching.management.commands.check_platform_mysql.Client.post",
                   side_effect=RuntimeError("test failure")):
            with self.assertRaises(RuntimeError):
                verify_pages()
        self.assertFalse(get_user_model().objects.exists())

    def test_wrong_profile_fails(self):
        if connection.vendor != "mysql":
            with self.assertRaises(CommandError):
                call_command("check_platform_mysql")
