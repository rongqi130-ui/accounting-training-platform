from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from teaching.models import Classroom


class Command(BaseCommand):
    help = "Move restored historical classrooms into the history tab by marking them archived."

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply", action="store_true",
            help="Write changes. Without this flag the command only reports what would be archived.",
        )
        parser.add_argument(
            "--expected", type=int, default=None,
            help="Refuse to continue unless the number of unarchived classrooms equals this value.",
        )

    def handle(self, *args, **options):
        rooms = Classroom.objects.filter(archived_at__isnull=True).select_related("teacher")
        total = rooms.count()
        expected = options["expected"]
        if expected is not None and total != expected:
            raise CommandError(
                f"Expected {expected} unarchived classrooms, found {total}. Nothing changed."
            )
        names = list(rooms.order_by("pk").values_list("name", flat=True)[:5])
        preview = "、".join(names) + ("…" if total > len(names) else "")
        if not options["apply"]:
            self.stdout.write(
                f"DRY-RUN: {total} unarchived classroom(s) would be archived. First: {preview}"
            )
            return
        if total == 0:
            self.stdout.write("No unarchived classrooms to archive.")
            return
        admin = get_user_model().objects.filter(is_superuser=True, is_active=True).order_by("pk").first()
        if admin is None:
            raise CommandError("An active superuser is required to record the archive operator.")
        with transaction.atomic():
            updated = rooms.update(
                archived_at=timezone.now(),
                archived_by=admin,
                archive_requested_at=None,
            )
        self.stdout.write(
            f"Archived {updated} classroom(s) by {admin.get_username()}. First: {preview}"
        )
