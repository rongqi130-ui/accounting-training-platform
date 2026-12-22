"""Check the migrated platform in a rollback-only database transaction."""
import re
import secrets
from http.client import HTTPConnection
from threading import Thread
from wsgiref.simple_server import make_server

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.core.wsgi import get_wsgi_application
from django.db import connection, transaction
from django.test import Client
from django.urls import reverse

from teaching.batches import BATCH_SIZE
from teaching.models import Classroom, Task


def require(condition, message):
    if not condition:
        raise CommandError(message)


def verify_pages():
    User = get_user_model()
    client = Client(enforce_csrf_checks=True, HTTP_HOST="127.0.0.1")
    username = "check_" + secrets.token_hex(12)
    password = secrets.token_urlsafe(32)
    with transaction.atomic():
        # A negative explicit id does not move the MySQL AUTO_INCREMENT counter.
        User.objects.create_user(
            username, password=password, is_superuser=True, id=-secrets.randbelow(2**30) - 1,
        )
        login = reverse("login")
        response = client.get(login)
        require(response.status_code == 200 and "csrftoken" in client.cookies, "Login form or CSRF missing")
        response = client.post(login, {
            "username": username, "password": password, "role": "admin",
            "csrfmiddlewaretoken": client.cookies["csrftoken"].value,
        }, follow=True)
        require(response.status_code == 200 and response.request["PATH_INFO"] == reverse("admin_home")
                and response.wsgi_request.user.get_username() == username, "Administrator login failed")
        for path in (reverse("admin_stats"), reverse("accounts", args=["student"])):
            require(client.get(path).status_code == 200, f"Failed to load {path}")
        current = Classroom.objects.filter(archived_at__isnull=True).count()
        seen = set()
        for number in (1, 2):
            expected = min(BATCH_SIZE, max(0, current - len(seen)))
            if not expected and number > 1:
                break
            response = client.get(reverse("manage_classes"), {"section": "rooms", "page": number})
            ids = set(re.findall(rb'data-record="([0-9]+)"', response.content))
            require(response.status_code == 200 and len(ids) == expected and seen.isdisjoint(ids),
                    f"Unexpected classroom batch {number}")
            seen.update(ids)
        response = client.post(reverse("logout"), {"csrfmiddlewaretoken": client.cookies["csrftoken"].value})
        require(response.status_code == 302 and client.get(reverse("admin_home")).status_code == 302,
                "Logout did not end the session")
        transaction.set_rollback(True)
    require(not User.objects.filter(username=username).exists(), "Probe rollback failed")
    return len(seen)


def check_http():
    """Exercise a real loopback listener without binding a campus-facing address."""
    with make_server("127.0.0.1", 0, get_wsgi_application()) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        thread.start()
        client = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        try:
            client.request("GET", reverse("login"))
            response = client.getresponse()
            require(response.status == 200 and b"csrfmiddlewaretoken" in response.read(),
                    "HTTP login page missing or invalid")
        except OSError as exc:
            raise CommandError(f"HTTP loopback failed: {exc}") from exc
        finally:
            client.close()
            server.shutdown()
            thread.join(timeout=5)


class Command(BaseCommand):
    help = "Check MySQL identity, login, admin views, paging, logout and rollback."

    def add_arguments(self, parser):
        parser.add_argument("--http", action="store_true", help="Also test the HTTP login page over loopback.")

    def handle(self, *args, **options):
        require(connection.vendor == "mysql", "This check requires the MySQL profile.")
        with connection.cursor() as cursor:
            cursor.execute("SELECT DATABASE(), VERSION()")
            db, version = cursor.fetchone()
            require(db == connection.settings_dict["NAME"], "Unexpected database")
            cursor.execute("SELECT COUNT(*) FROM information_schema.tables "
                           "WHERE table_schema=DATABASE() AND table_type='BASE TABLE' AND engine!='InnoDB'")
            require(cursor.fetchone()[0] == 0, "InnoDB is required for rollback")
            expected = {
                ("teaching_casecategory", "unique_teacher_case_category"),
                ("teaching_caseresource", "unique_builtin_case_resource_code"),
                ("teaching_dynamicvoucher", "unique_numbered_dynamic_voucher"),
                ("practice_practiceattempt", "one_open_practice_per_case"),
            }
            cursor.execute("SELECT table_name, index_name FROM information_schema.statistics "
                           "WHERE table_schema=DATABASE() AND non_unique=0 AND expression IS NOT NULL")
            missing = expected.difference(cursor.fetchall())
            require(not missing, f"Missing MySQL unique expression indexes: {sorted(missing)}")
        checked = verify_pages()
        self.stdout.write(self.style.SUCCESS(
            f"MySQL {version} / {db}: 4 unique indexes, login, session, admin, logout, rollback OK. "
            f"Users={get_user_model().objects.count()}, tasks={Task.objects.count()}, "
            f"classrooms checked={checked}."
        ))
        if options["http"]:
            check_http()
            self.stdout.write(self.style.SUCCESS("HTTP login page OK."))
