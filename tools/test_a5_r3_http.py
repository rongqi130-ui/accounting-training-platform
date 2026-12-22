"""No-network tests: fake clock, fake HTTP transport, no live fixtures."""
import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from uuid import UUID

from tools.a5_r3_http import (ActorLoad, HttpSession, ProtocolError, MARKER, collect,
                              decode_command_ticket, fingerprint, main, submission, validate_manifest)


def manifest():
    return {"namespace": "a507r3_0123456789ab", "host": "127.0.0.1", "port": 29005, "marker": "a" * 32,
            "case_id": 1, "foreign_attempt_id": 9999,
            "actors": [{"actor_id": i, "session": f"{i:032d}", "csrf": "C" * 32} for i in range(1, 101)]}


def ticket(aid, actor=1):
    encoded = base64.urlsafe_b64encode(json.dumps([str(UUID(int=aid)), actor, f"/practice/{aid}/result/"]).encode())
    return encoded.decode().rstrip("=") + ":fake-time:fake-signature"


class Clock:
    def __init__(self):
        self.now = 0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeTransport:
    def __init__(self, clock, *, timeout_draft=False, late_saved=False):
        self.clock = clock
        self.aid = 0
        self.polls = {}
        self.calls = []
        self.closed = False
        self.timeout_draft = timeout_draft
        self.late_saved = late_saved

    def close(self):
        self.closed = True

    def request(self, path, data=None, timeout=12):
        self.calls.append((path, data, timeout, self.clock()))
        self.clock.sleep(.1)
        if path.endswith("/start/"):
            self.aid += 1
            return 302, b"", f"/practice/{self.aid}/edit/"
        if path.endswith("/autosave/"):
            if data["A01-01-memo"] == "stale":
                return 409, b'{"status":"conflict"}', None
            return 202, b'{"status":"queued","ticket":"draft-secret-token"}', None
        if path.endswith("/autosave/status/") or path == "/commands/receipt/":
            key = (self.aid, path)
            self.polls[key] = self.polls.get(key, 0) + 1
            if path.endswith("/autosave/status/") and self.timeout_draft:
                return 202, b'{"status":"queued"}', None
            if self.polls[key] == 1:
                return 202, b'{"status":"queued"}', None
            if path.endswith("/autosave/status/"):
                if self.late_saved:
                    self.clock.sleep(21)
                return 200, b'{"status":"saved","revision":1}', None
            return 200, json.dumps({"status": "saved", "url": f"/practice/{self.aid}/result/"}).encode(), None
        if path.endswith("/edit/") and data is not None:
            return 202, f'<div data-ticket="{ticket(self.aid)}">'.encode(), None
        if path.endswith("9999/edit/"):
            return 404, b"", None
        if path.endswith("/history/"):
            return 200, f'<a href="/practice/{self.aid}/result/">result</a>'.encode(), None
        return 200, b"", None


class CollectorTests(unittest.TestCase):
    def test_strict_fixture_boundary(self):
        self.assertEqual(validate_manifest(manifest())["port"], 29005)
        for field, value in (("host", "example.test"), ("port", 18080), ("namespace", "kuaiji_platform"), ("marker", "bad")):
            m = manifest(); m[field] = value
            factory = Mock()
            with self.assertRaises(ProtocolError):
                collect(m, 20, 1, transport_factory=factory)
            factory.assert_not_called()
        m = manifest(); m["actors"][1]["session"] = m["actors"][0]["session"]
        with self.assertRaises(ProtocolError):
            validate_manifest(m)

    def test_http_marker_precedes_authenticated_request(self):
        m = manifest()
        conn = Mock(sock=None)
        conn.request.side_effect = lambda *a, **k: setattr(conn, "sock", Mock())
        conn.close.side_effect = lambda: setattr(conn, "sock", None)
        response = conn.getresponse.return_value
        response.status = 200
        response.read.return_value = b""
        response.headers.get_all.return_value = ["wrong-marker"]
        with patch("http.client.HTTPConnection", return_value=conn):
            client = HttpSession(m, m["actors"][0])
            with self.assertRaises(ProtocolError):
                client.request("/practice/cases/1/start/", {})
            conn.request.assert_not_called()
            with self.assertRaises(ProtocolError):
                client.verify()
            self.assertNotIn("Cookie", conn.request.call_args.kwargs["headers"])
            response.headers.get_all.return_value = [m["marker"]]
            client.verify()
            client.request("/practice/cases/1/start/", {})
            self.assertIn("Cookie", conn.request.call_args.kwargs["headers"])
            self.assertEqual(conn.request.call_args.args[0], "POST")
            response.headers.get_all.assert_called_with(MARKER)

    def test_workload_repeats_until_window_and_strips_tokens(self):
        m = manifest(); clock = Clock(); transport = FakeTransport(clock)
        worker = ActorLoad(m, m["actors"][0], transport, 0, clock=clock, sleep=clock.sleep)
        rows, expected, errors, timeouts = worker.run(30)
        self.assertFalse(errors)
        self.assertEqual(timeouts, 0)
        self.assertGreater(len(expected), 1)
        self.assertEqual(len(expected), len({item["attempt_id"] for item in expected}))
        self.assertEqual(len(expected), sum(row["operation"] == "attempt_start" for row in rows))
        self.assertGreaterEqual(max(row["start_ms"] + row["elapsed_ms"] for row in rows), 30000)
        self.assertTrue(transport.closed)
        serialized = json.dumps([rows, expected, errors])
        for secret in ("draft-secret-token", "fake-signature", m["actors"][0]["session"], m["actors"][0]["csrf"]):
            self.assertNotIn(secret, serialized)
        for path, min_delay in (("/practice/1/autosave/status/", .35), ("/commands/receipt/", .3)):
            calls = [call for call in transport.calls if call[0] == path][:2]
            self.assertEqual(len(calls), 2)
            self.assertGreaterEqual(calls[1][3] - calls[0][3], 2 * min_delay)

    def test_pending_and_late_receipt_are_timeout_without_submit(self):
        for option in ({"timeout_draft": True}, {"late_saved": True}):
            with self.subTest(option=option):
                m = manifest(); clock = Clock(); transport = FakeTransport(clock, **option)
                worker = ActorLoad(m, m["actors"][0], transport, 0, clock=clock, sleep=clock.sleep)
                rows, expected, errors, timeouts = worker.run(30)
                self.assertEqual(timeouts, 1)
                self.assertEqual(errors[0]["type"], "ConfirmationTimeout")
                self.assertFalse(expected)
                self.assertNotIn("submit_enqueue", [row["operation"] for row in rows])
                self.assertTrue(transport.closed)

    def test_ticket_identity_and_redirect_mismatch(self):
        self.assertEqual(decode_command_ticket(ticket(1), 1, "/practice/1/result/"), str(UUID(int=1)))
        for actor, path in ((2, "/practice/1/result/"), (1, "/practice/2/result/")):
            with self.assertRaises(ProtocolError):
                decode_command_ticket(ticket(1), actor, path)
        m = manifest(); clock = Clock(); transport = Mock()
        transport.request.return_value = (302, b"", "http://example.test/practice/1/edit/")
        worker = ActorLoad(m, m["actors"][0], transport, 0, clock=clock, sleep=clock.sleep)
        rows, expected, errors, timeouts = worker.run(30)
        self.assertEqual(len(rows), 1)
        self.assertTrue(errors)
        self.assertFalse(expected)
        transport.request.assert_called_once()

    def test_expected_fingerprint_matches_actual_django_command_encoding(self):
        from basic_accounting.forms import voucher_forms
        from practice.views import vouchers_from
        from practice.draft_queue import fingerprint as server_fingerprint
        fields, expected = submission("a507r3_0123456789ab-1-actor1")
        rows = voucher_forms(fields, {}, submitting=True)
        self.assertTrue(all(form.is_valid() for _, form in rows))
        actual = vouchers_from(rows)
        self.assertEqual(expected, actual)
        command = str(UUID(int=1))
        event = dict(schema=2, command=command, actor=1, kind="practice", pk=1,
                     action="submit", data=dict(revision=1, vouchers=actual))
        self.assertEqual(fingerprint(command, 1, 1, expected), server_fingerprint(event))

    def test_preflight_failure_written_once_without_secret_exception(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            m = manifest()
            root = base / "repo"
            fixture = root / ".local-state" / m["namespace"] / "fixture.json"
            fixture.parent.mkdir(parents=True)
            fixture.write_text(json.dumps(m), encoding="utf-8")
            evidence = base / "DATA-evidence" / "DATA-07" / "A5" / "A5-07-R3-04"
            evidence.mkdir(parents=True)
            out = evidence / "failed.json"
            args = ["--manifest", str(fixture), "--out", str(out), "--users", "20", "--rep", "1"]
            with patch("tools.a5_r3_http.ROOT", root), patch("tools.a5_r3_http.collect", side_effect=RuntimeError("SECRET")) as runner:
                self.assertEqual(main(args), 1)
                text = out.read_text(encoding="utf-8")
                self.assertNotIn("SECRET", text)
                self.assertEqual(json.loads(text)["unexpected_errors"], 1)
                with self.assertRaises(FileExistsError):
                    main(args)
                runner.assert_called_once()
                self.assertEqual(out.read_text(encoding="utf-8"), text)
