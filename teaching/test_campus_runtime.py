import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from platform_config.campus_runtime import parse_address, validate_threads
from tools import start_local_mysql


class CampusRuntimeTests(TestCase):
    def test_proxy_bind_must_be_loopback_and_public_address_must_be_valid(self):
        from platform_config.serve_campus import main
        with patch.dict(os.environ, {"ACCOUNTING_CAMPUS_ADDRESS": "192.168.10.2:8443"}):
            with self.assertRaises(SystemExit) as exc:
                main(["--bind-address", "192.168.10.2:8444"])
            self.assertEqual(exc.exception.code, 2)
        with patch.dict(os.environ, {"ACCOUNTING_CAMPUS_ADDRESS": "0.0.0.0:8443"}):
            with self.assertRaises(SystemExit) as exc:
                main(["--bind-address", "127.0.0.1:8444"])
            self.assertEqual(exc.exception.code, 2)

    def test_address(self):
        self.assertEqual(parse_address("127.0.0.1:8000"), ("127.0.0.1", 8000))
        self.assertEqual(parse_address("192.168.10.2:8443"), ("192.168.10.2", 8443))
        for address in ("0.0.0.0:8000", "224.1.1.1:80", "255.255.255.255:80",
                        "127.0.0.1:0", "127.0.0.1:65536", "127.0.0.1", "localhost:8000"):
            with self.subTest(address=address), self.assertRaises(ValueError):
                parse_address(address)
        for threads in (0, 65):
            with self.assertRaises(ValueError):
                validate_threads(threads)

    def test_secret_persists_and_isolated_by_database(self):
        args = SimpleNamespace(address="127.0.0.1:8020", threads=4,
                               kafka=True, check=False, upgrade_queue=False)
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(start_local_mysql, "STATE", Path(directory)), patch(
                "tools.start_local_mysql.importlib.util.find_spec", return_value=True
            ):
                first = start_local_mysql.campus_environment(args, "kuaiji_platform")
                second = start_local_mysql.campus_environment(args, "kuaiji_platform")
                demo = start_local_mysql.campus_environment(args, "kuaiji_demo")
                self.assertEqual(first, second)
                self.assertNotEqual(first["ACCOUNTING_SECRET_KEY"], demo["ACCOUNTING_SECRET_KEY"])
                self.assertEqual(first["DJANGO_SETTINGS_MODULE"], "platform_config.settings_campus_mysql")
                for flag in ("check", "upgrade_queue"):
                    setattr(args, flag, True)
                    with self.assertRaises(ValueError):
                        start_local_mysql.campus_environment(args, "kuaiji_platform")
                    setattr(args, flag, False)
                args.kafka = False
                with self.assertRaises(ValueError):
                    start_local_mysql.campus_environment(args, "kuaiji_platform")

    def test_campus_settings_and_http_without_database(self):
        env = dict(os.environ, DJANGO_SETTINGS_MODULE="platform_config.settings_campus_mysql",
                   ACCOUNTING_MYSQL_DATABASE="test_campus_config_only",
                   ACCOUNTING_MYSQL_USER="unused", ACCOUNTING_MYSQL_PASSWORD="unused",
                   ACCOUNTING_MYSQL_PORT="1", ACCOUNTING_DRAFT_KAFKA="1",
                   ACCOUNTING_KAFKA_NAMESPACE="test_campus_config_only",
                   ACCOUNTING_CAMPUS_ADDRESS="192.168.10.2:8443",
                   ACCOUNTING_SECRET_KEY="test-only-secret", ACCOUNTING_DEBUG="1")
        code = """
import django
django.setup()
from django.conf import settings
from django.test import Client
from django.db import connection
assert settings.DEBUG is False
assert settings.SECURE_SSL_REDIRECT is False
assert settings.SESSION_COOKIE_SECURE is False
assert settings.CSRF_COOKIE_SECURE is False
assert settings.DRAFT_KAFKA_ENABLED
assert connection.vendor == "mysql"
client = Client(HTTP_HOST="192.168.10.2:8443")
assert client.get("/login/").status_code == 200
response = client.get("/login/calculator.png")
assert response.status_code == 200
assert b"".join(response.streaming_content).startswith(b"\\x89PNG")
response.close()
assert client.get("/login/", HTTP_HOST="wrong.example").status_code == 400
assert connection.connection is None
"""
        result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        for key, value in (("ACCOUNTING_DRAFT_KAFKA", "0"),
                           ("ACCOUNTING_KAFKA_NAMESPACE", "wrong-db"),
                           ("ACCOUNTING_SECRET_KEY", ""),
                           ("ACCOUNTING_CAMPUS_ADDRESS", "0.0.0.0:8443")):
            result = subprocess.run(
                [sys.executable, "-c", "import django; django.setup()"],
                env={**env, key: value}, capture_output=True, timeout=30,
            )
            self.assertNotEqual(result.returncode, 0, key)
            self.assertIn(b"ImproperlyConfigured", result.stderr)
