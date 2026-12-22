from io import StringIO

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from teaching.models import Classroom
from teaching.services import TEACHER_GROUP


class ArchiveLegacyClassroomsCommandTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("manager", password="example")
        cls.teacher = User.objects.create_user("teacher")
        cls.teacher.groups.add(Group.objects.create(name=TEACHER_GROUP))
        cls.rooms = [
            Classroom.objects.create(teacher=cls.teacher, name=f"模拟会计实训 {i}")
            for i in range(3)
        ]

    def test_dry_run_does_not_change_data(self):
        output = StringIO()
        call_command("archive_legacy_classrooms", "--expected", "3", stdout=output)
        self.assertIn("DRY-RUN: 3", output.getvalue())
        self.assertEqual(Classroom.objects.filter(archived_at__isnull=True).count(), 3)

    def test_apply_archives_all_rooms_for_admin(self):
        output = StringIO()
        call_command("archive_legacy_classrooms", "--apply", "--expected", "3", stdout=output)
        self.assertIn("Archived 3 classroom(s) by manager", output.getvalue())
        self.assertEqual(Classroom.objects.filter(archived_at__isnull=True).count(), 0)
        for room in self.rooms:
            room.refresh_from_db()
            self.assertIsNotNone(room.archived_at)
            self.assertEqual(room.archived_by, self.admin)
            self.assertIsNone(room.archive_requested_at)

    def test_expected_count_mismatch_refuses(self):
        with self.assertRaises(CommandError):
            call_command("archive_legacy_classrooms", "--apply", "--expected", "168")
        self.assertEqual(Classroom.objects.filter(archived_at__isnull=True).count(), 3)
