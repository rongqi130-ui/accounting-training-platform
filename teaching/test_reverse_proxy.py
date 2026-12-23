"""Reverse-proxy trust handling, health probes and Linux Waitress CLI options."""
from unittest.mock import patch

from django.db import OperationalError
from django.test import Client, SimpleTestCase, TestCase

from platform_config.proxy_trust import (
    is_trusted_proxy,
    parse_trusted_proxies,
    trusted_proxy_middleware,
)
from platform_config.serve_linux import format_listen, parse_args


class TrustedProxyParsingTests(SimpleTestCase):
    def test_parses_single_address_cidr_and_list(self):
        networks = parse_trusted_proxies("127.0.0.1, 10.42.0.0/16,::1")
        self.assertEqual(len(networks), 3)
        self.assertTrue(is_trusted_proxy("127.0.0.1", networks))
        self.assertTrue(is_trusted_proxy("10.42.255.7", networks))
        self.assertTrue(is_trusted_proxy("::1", networks))
        self.assertFalse(is_trusted_proxy("10.43.0.1", networks))
        self.assertFalse(is_trusted_proxy("192.168.25.252", networks))
        self.assertFalse(is_trusted_proxy("not-an-ip", networks))
        self.assertFalse(is_trusted_proxy("", networks))

    def test_ipv4_mapped_ipv6_peer_matches_ipv4_network(self):
        networks = parse_trusted_proxies("127.0.0.1")
        self.assertTrue(is_trusted_proxy("::ffff:127.0.0.1", networks))
        self.assertFalse(is_trusted_proxy("::ffff:10.0.0.1", networks))

    def test_rejects_empty_or_invalid_entries(self):
        for value in ("", "  ", "127.0.0.1,", "127.0.0.1,not-an-ip", "10.0.0.0/33"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_trusted_proxies(value)
        with self.assertRaises(ValueError):
            parse_trusted_proxies(None)


class TrustedProxyMiddlewareTests(SimpleTestCase):
    def run_middleware(self, trusted, environ):
        captured = {}
        statuses = []

        def app(env, start_response):
            captured.update(env)
            start_response("200 OK", [("Content-Type", "text/plain")])
            return [b"ok"]

        wrapped = trusted_proxy_middleware(app, parse_trusted_proxies(trusted))
        body = b"".join(wrapped(environ, lambda status, headers: statuses.append(status)))
        return captured, statuses, body

    def test_trusted_peer_proto_header_is_honoured_and_other_proxy_headers_removed(self):
        environ = {
            "REMOTE_ADDR": "10.42.1.9",
            "wsgi.url_scheme": "http",
            "HTTP_X_FORWARDED_PROTO": "https",
            "HTTP_X_FORWARDED_FOR": "203.0.113.5",
            "HTTP_X_FORWARDED_HOST": "evil.example",
        }
        captured, status, _ = self.run_middleware("127.0.0.1,10.42.0.0/16", environ)
        self.assertEqual(status, ["200 OK"])
        self.assertEqual(captured["wsgi.url_scheme"], "https")
        self.assertEqual(captured["HTTP_X_FORWARDED_PROTO"], "https")
        self.assertNotIn("HTTP_X_FORWARDED_FOR", captured)
        self.assertNotIn("HTTP_X_FORWARDED_HOST", captured)

    def test_untrusted_peer_proxy_headers_are_cleared(self):
        environ = {
            "REMOTE_ADDR": "10.42.1.9",
            "wsgi.url_scheme": "http",
            "HTTP_X_FORWARDED_PROTO": "https",
            "HTTP_X_FORWARDED_FOR": "203.0.113.5",
        }
        captured, status, _ = self.run_middleware("127.0.0.1", environ)
        self.assertEqual(status, ["200 OK"])
        self.assertEqual(captured["wsgi.url_scheme"], "http")
        self.assertNotIn("HTTP_X_FORWARDED_PROTO", captured)
        self.assertNotIn("HTTP_X_FORWARDED_FOR", captured)

    def test_malformed_proto_header_from_trusted_peer_is_rejected(self):
        environ = {
            "REMOTE_ADDR": "127.0.0.1",
            "wsgi.url_scheme": "http",
            "HTTP_X_FORWARDED_PROTO": "https,http",
        }
        captured, status, _ = self.run_middleware("127.0.0.1", environ)
        self.assertEqual(captured, {})
        self.assertEqual(status, ["400 Bad Request"])

    def test_malformed_proto_header_from_untrusted_peer_is_ignored(self):
        environ = {
            "REMOTE_ADDR": "10.0.0.5",
            "wsgi.url_scheme": "http",
            "HTTP_X_FORWARDED_PROTO": "https,http",
        }
        captured, status, _ = self.run_middleware("127.0.0.1", environ)
        self.assertEqual(status, ["200 OK"])
        self.assertEqual(captured["wsgi.url_scheme"], "http")


class ServeLinuxArgumentTests(SimpleTestCase):
    def test_defaults_match_existing_production_contract(self):
        args = parse_args(["--port", "8001"])
        self.assertEqual(args.host, "127.0.0.1")
        self.assertEqual(args.port, 8001)
        self.assertEqual(args.threads, 4)
        self.assertEqual(args.trusted_proxy, "127.0.0.1")
        self.assertTrue(is_trusted_proxy("127.0.0.1", args.trusted_networks))
        self.assertFalse(is_trusted_proxy("10.42.0.1", args.trusted_networks))

    def test_accepts_container_host_and_proxy_networks(self):
        args = parse_args([
            "--host", "0.0.0.0", "--port", "8001", "--threads", "8",
            "--trusted-proxy", "127.0.0.1,10.42.0.0/16",
        ])
        self.assertEqual(args.host, "0.0.0.0")
        self.assertEqual(args.threads, 8)
        self.assertTrue(is_trusted_proxy("10.42.5.4", args.trusted_networks))
        self.assertTrue(is_trusted_proxy("127.0.0.1", args.trusted_networks))

    def test_rejects_invalid_arguments(self):
        cases = (
            ["--port", "0"],
            ["--port", "70000"],
            ["--port", "8001", "--threads", "0"],
            ["--port", "8001", "--threads", "65"],
            ["--port", "8001", "--host", "localhost"],
            ["--port", "8001", "--host", "0.0.0.0:8001"],
            ["--port", "8001", "--trusted-proxy", "not-an-ip"],
            ["--port", "8001", "--trusted-proxy", "127.0.0.1,"],
        )
        for argv in cases:
            with self.subTest(argv=argv), self.assertRaises(SystemExit) as exc:
                parse_args(argv)
            self.assertEqual(exc.exception.code, 2)

    def test_format_listen_brackets_ipv6(self):
        self.assertEqual(format_listen("127.0.0.1", 8001), "127.0.0.1:8001")
        self.assertEqual(format_listen("0.0.0.0", 8001), "0.0.0.0:8001")
        self.assertEqual(format_listen("::1", 8001), "[::1]:8001")


class HealthEndpointTests(TestCase):
    def test_healthz_is_anonymous_plain_text_without_database(self):
        client = Client()
        with patch("platform_config.health.connection") as db:
            db.cursor.side_effect = OperationalError("database down")
            response = client.get("/healthz", HTTP_HOST="127.0.0.1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"ok\n")
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertNotIn("sessionid", response.cookies)

    def test_healthz_accepts_head_and_rejects_post(self):
        client = Client()
        self.assertEqual(client.head("/healthz", HTTP_HOST="127.0.0.1").status_code, 200)
        self.assertEqual(client.post("/healthz", HTTP_HOST="127.0.0.1").status_code, 405)
        self.assertEqual(client.get("/healthz/", HTTP_HOST="127.0.0.1").status_code, 200)

    def test_readyz_returns_200_when_database_answers(self):
        response = Client().get("/readyz", HTTP_HOST="127.0.0.1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"ready\n")
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_readyz_returns_503_when_database_fails(self):
        with patch("platform_config.health.connection") as db:
            db.cursor.side_effect = OperationalError("connection refused")
            response = Client().get("/readyz", HTTP_HOST="127.0.0.1")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.content, b"unavailable\n")

    def test_readyz_accepts_head_and_rejects_post(self):
        client = Client()
        self.assertEqual(client.head("/readyz", HTTP_HOST="127.0.0.1").status_code, 200)
        self.assertEqual(client.post("/readyz", HTTP_HOST="127.0.0.1").status_code, 405)
