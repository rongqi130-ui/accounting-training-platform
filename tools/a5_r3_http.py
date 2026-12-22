"""Future approved R3 HTTP load collector; never starts any service.

Only a reserved loopback Nginx fixture with a unique response marker is accepted.
Output is a client-side fragment, NOT a completed real-stack acceptance bundle.
The actual MySQL rows, Kafka offsets and monitor samples must be joined separately.
Do not execute until the outstanding environment/diagnostic approval is resolved.
"""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import html
import http.client
import json
from pathlib import Path
import re
import threading
import time
from urllib.parse import urlencode
from uuid import UUID


ROOT = Path(__file__).resolve().parents[1]
LEVELS = (20, 50, 100)
MARKER = "X-A5-R3-Fixture"
MAX_BODY = 2 * 1024 * 1024
ENTRIES = (("A01-01", "6602", "1002", "600.00"), ("A01-02", "1002", "6001", "2000.00"),
           ("A01-03", "1001", "1002", "500.00"))


class ProtocolError(RuntimeError):
    pass


class ConfirmationTimeout(TimeoutError):
    pass


def require(condition, message):
    if not condition:
        raise ProtocolError(message)


def positive_int(n):
    return type(n) is int and n > 0


def validate_manifest(m):
    require(isinstance(m, dict), "invalid fixture manifest")
    namespace = m.get("namespace")
    require(isinstance(namespace, str) and re.fullmatch(r"a507r3_[a-f0-9]{12}", namespace), "invalid fixture namespace")
    require(m.get("host") == "127.0.0.1" and positive_int(m.get("port")) and 29000 <= m["port"] < 29100,
            "reserved loopback port required")
    require(isinstance(m.get("marker"), str) and re.fullmatch(r"[a-f0-9]{32}", m["marker"]), "invalid fixture marker")
    require(positive_int(m.get("case_id")) and positive_int(m.get("foreign_attempt_id")), "invalid synthetic identifiers")
    actors = m.get("actors")
    require(isinstance(actors, list) and len(actors) == 100, "100 synthetic actor sessions required")
    seen = set()
    sessions = set()
    for actor in actors:
        require(isinstance(actor, dict) and positive_int(actor.get("actor_id")), "invalid synthetic actor")
        aid, session, csrf = actor["actor_id"], actor.get("session"), actor.get("csrf")
        require(isinstance(session, str) and re.fullmatch(r"[a-z0-9]{32}", session), "invalid session cookie")
        require(isinstance(csrf, str) and re.fullmatch(r"[a-zA-Z0-9]{32}", csrf), "invalid CSRF cookie")
        require(aid not in seen and session not in sessions, "duplicate actor or session")
        seen.add(aid); sessions.add(session)
    return m


class HttpSession:
    """One persistent direct HTTP connection per synthetic browser; no redirects/retries."""
    def __init__(self, manifest, actor):
        self.marker = manifest["marker"]
        self.port = manifest["port"]
        self.actor = actor
        self.conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=12)
        self.verified = False

    def close(self):
        self.conn.close()
        self.verified = False

    def exchange(self, path, data, timeout, *, authenticated):
        require(isinstance(path, str) and path.startswith("/") and not path.startswith("//")
                and "\r" not in path and "\n" not in path, "invalid relative HTTP path")
        self.conn.timeout = timeout
        if self.conn.sock is not None:
            self.conn.sock.settimeout(timeout)
        headers = {"Accept": "text/html,application/json", "Accept-Encoding": "identity"}
        if authenticated:
            headers.update(Cookie=f"sessionid={self.actor['session']}; csrftoken={self.actor['csrf']}",
                           Origin=f"http://127.0.0.1:{self.port}", **{"X-CSRFToken": self.actor["csrf"]})
        if data is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        body = urlencode(data).encode() if data is not None else None
        try:
            self.conn.request("POST" if data is not None else "GET", path, body=body, headers=headers)
            response = self.conn.getresponse()
            require(response.headers.get_all(MARKER) == [self.marker], "fixture response marker mismatch")
            payload = response.read(MAX_BODY + 1)
            require(len(payload) <= MAX_BODY, "oversize response")
            return response.status, payload, response.getheader("Location")
        except Exception:
            # Never resend a request after an ambiguous failure.
            self.close()
            raise

    def verify(self, timeout=12):
        status, _, _ = self.exchange("/login/", None, timeout, authenticated=False)
        require(status == 200, "fixture login readiness failed")
        self.verified = True

    def request(self, path, data=None, timeout=12):
        require(self.verified, "fixture must be verified before sending any session or write")
        # A disconnected keepalive socket must establish fixture identity again
        # before a cookie or business mutation is sent to the new connection.
        if self.conn.sock is None:
            started = time.perf_counter()
            self.verify(timeout)
            require(self.conn.sock is not None, "fixture did not retain verified connection")
            timeout -= time.perf_counter() - started
            if timeout <= 0:
                raise TimeoutError("fixture revalidation consumed request deadline")
        return self.exchange(path, data, timeout, authenticated=True)


def submission(memo):
    fields = {"action": "submit", "revision": 1}
    vouchers = {}
    for code, debit, credit, amount in ENTRIES:
        row = dict(memo=memo + "-" + code, debit_account=debit, credit_account=credit,
                   debit_amount=amount, credit_amount=amount)
        vouchers[code] = row
        fields.update({f"{code}-{key}": value for key, value in row.items()})
    return fields, vouchers


def decode_command_ticket(token, actor_id, result_path):
    # Peek at the unsigned data solely to calculate an expected fingerprint.
    # The real server must authenticate the ticket when the receipt is polled.
    try:
        encoded, _, _ = token.split(":")
        require(re.fullmatch(r"[a-zA-Z0-9_-]+", encoded), "unsupported ticket format")
        value = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
        require(isinstance(value, list) and len(value) == 3 and value[1:] == [actor_id, result_path], "command ticket identity mismatch")
        command = str(UUID(value[0]))
        require(command == value[0], "non-canonical command identifier")
        return command
    except (ValueError, TypeError, AttributeError) as exc:
        raise ProtocolError("invalid command ticket") from exc


def fingerprint(command, actor, attempt, vouchers):
    event = dict(schema=2, command=command, actor=actor, kind="practice", pk=attempt,
                 action="submit", data=dict(revision=1, vouchers=vouchers))
    return hashlib.sha256(json.dumps(event, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":")).encode()).hexdigest()


class ActorLoad:
    def __init__(self, manifest, actor, transport, start, *, clock=time.perf_counter, sleep=time.sleep):
        self.manifest, self.actor, self.transport = manifest, actor, transport
        self.start, self.clock, self.sleep = start, clock, sleep
        self.rows, self.expected, self.seen = [], [], set()
        self.attempt = None

    def request(self, op, path, data=None, *, allowed=(200,), timeout=12):
        started = self.clock()
        status = None
        row = {"operation": op, "actor_id": self.actor["actor_id"], "attempt_id": self.attempt,
               "start_ms": round((started - self.start) * 1000, 3)}
        try:
            status, body, location = self.transport.request(path, data, timeout=timeout)
            require(status in allowed, f"unexpected {op} status")
            if op == "attempt_start":
                match = re.fullmatch(r"/practice/([1-9][0-9]*)/edit/", location or "")
                require(match is not None, "invalid start redirect")
                aid = int(match[1])
                require(aid != self.manifest["foreign_attempt_id"] and aid not in self.seen, "reused attempt or sentinel")
                self.attempt = aid
                self.seen.add(aid)
                row["attempt_id"] = aid
            return status, body
        finally:
            row.update(status=status, elapsed_ms=round((self.clock() - started) * 1000, 3))
            self.rows.append(row)

    def confirm(self, op, path, ticket, initial_delay):
        deadline = self.clock() + 20
        delay = initial_delay
        while self.clock() < deadline:
            self.sleep(min(delay, max(0, deadline - self.clock())))
            remaining = deadline - self.clock()
            if remaining <= 0:
                break
            try:
                code, payload = self.request(op, path, {"ticket": ticket}, allowed=(200, 202), timeout=remaining)
            except TimeoutError as exc:
                raise ConfirmationTimeout(op) from exc
            if self.clock() >= deadline:
                break
            reply = json.loads(payload)
            if code == 200:
                require(reply.get("status") == "saved", "false persistence acknowledgement")
                return reply
            require(reply.get("status") == "queued", "unexpected receipt state")
            delay = min(delay * 2, 2)
        raise ConfirmationTimeout(op)

    def cycle(self):
        self.attempt = None
        self.request("attempt_start", f"/practice/cases/{self.manifest['case_id']}/start/", {}, allowed=(302,))
        aid, actor = self.attempt, self.actor["actor_id"]
        base = f"/practice/{aid}/"
        memo = f"{self.manifest['namespace']}-{aid}-actor{actor}"
        self.request("dashboard", "/")
        self.request("edit_read", base + "edit/")
        _, body = self.request("autosave_enqueue", base + "autosave/", {"revision": 0, "A01-01-memo": memo}, allowed=(202,))
        reply = json.loads(body)
        require(reply.get("status") == "queued" and isinstance(reply.get("ticket"), str), "missing draft acknowledgement")
        saved = self.confirm("autosave_poll", base + "autosave/status/", reply["ticket"], .35)
        require(saved.get("revision") == 1, "wrong saved revision")
        _, body = self.request("expected_stale", base + "autosave/", {"revision": 0, "A01-01-memo": "stale"}, allowed=(409,))
        require(json.loads(body).get("status") == "conflict", "stale write not rejected")
        fields, vouchers = submission(memo)
        _, body = self.request("submit_enqueue", base + "edit/", fields, allowed=(202,))
        ticket = re.search(rb'data-ticket="([^"]+)"', body)
        require(ticket is not None, "missing command ticket")
        token = html.unescape(ticket[1].decode())
        result_path = base + "result/"
        command = decode_command_ticket(token, actor, result_path)
        # Persist only non-secret identity and expected business data, never the ticket.
        self.expected.append(dict(attempt_id=aid, actor_id=actor, command_id=command,
                                  expected_memo=vouchers["A01-01"]["memo"],
                                  expected_fingerprint=fingerprint(command, actor, aid, vouchers)))
        saved = self.confirm("submit_poll", "/commands/receipt/", token, .30)
        require(saved.get("url") == result_path, "wrong result URL")
        self.request("result_read", result_path)
        _, history = self.request("history_read", "/practice/history/")
        require(result_path.encode() in history, "attempt absent in history")
        self.request("expected_foreign", f"/practice/{self.manifest['foreign_attempt_id']}/edit/", allowed=(404,))

    def run(self, window):
        errors = []
        timeouts = 0
        try:
            while self.clock() < self.start + window:
                require(len(self.seen) < 100, "bounded cycle limit exceeded")
                self.cycle()
            require(bool(self.seen), "no lifecycle started in measurement window")
        except ConfirmationTimeout as exc:
            timeouts += 1
            errors.append({"actor_id": self.actor["actor_id"], "attempt_id": self.attempt,
                           "type": "ConfirmationTimeout", "operation": exc.args[0]})
        except Exception as exc:
            # Exception messages may contain ticket or response data; omit them.
            errors.append({"actor_id": self.actor["actor_id"], "attempt_id": self.attempt, "type": type(exc).__name__})
        finally:
            self.transport.close()
        return self.rows, self.expected, errors, timeouts


def collect(manifest, users, rep, *, window=30, transport_factory=HttpSession):
    validate_manifest(manifest)
    require(users in LEVELS and type(rep) is int and 1 <= rep <= 3 and type(window) in (int, float) and 30 <= window <= 600,
            "invalid load bounds")
    transports = []
    try:
        # Verify the nonce before sending credentials, not during measured traffic.
        for actor in manifest["actors"][:users]:
            transport = transport_factory(manifest, actor)
            transports.append(transport)
            transport.verify()
        origin = []
        gate = threading.Barrier(users + 1, action=lambda: origin.append(time.perf_counter()), timeout=30)

        def worker(actor, transport):
            gate.wait()
            return ActorLoad(manifest, actor, transport, origin[0]).run(window)

        with ThreadPoolExecutor(max_workers=users) as pool:
            futures = [pool.submit(worker, actor, transport) for actor, transport in zip(manifest["actors"][:users], transports)]
            gate.wait()
            pieces = [future.result() for future in futures]
        rows, expected, errors, timeouts = [], [], [], 0
        for sample, identities, problems, count in pieces:
            rows.extend(sample); expected.extend(identities); errors.extend(problems); timeouts += count
        return dict(kind="client-fragment-not-acceptance", namespace=manifest["namespace"], users=users, rep=rep,
                    monotonic_origin_s=origin[0],
                    steady_window_s=window, poll_profile="browser", confirmation_deadline_s=20,
                    requests=sorted(rows, key=lambda row: row["start_ms"]), expected_attempts=expected,
                    errors=errors, confirmation_timeouts=timeouts, unexpected_errors=len(errors)-timeouts)
    finally:
        for transport in transports:
            transport.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--users", type=int, choices=LEVELS, required=True)
    parser.add_argument("--rep", type=int, choices=(1, 2, 3), required=True)
    args = parser.parse_args(argv)
    # Keep session tokens in the ignored state tree, never the evidence folder.
    manifest_path = args.manifest.resolve(strict=True)
    state = (ROOT / ".local-state").resolve()
    require(manifest_path.is_relative_to(state), "manifest must be in ignored local state")
    manifest = validate_manifest(json.loads(manifest_path.read_text(encoding="utf-8")))
    require(manifest_path.parent.name == manifest["namespace"], "wrong fixture state directory")
    evidence = (ROOT.parent / "DATA-evidence" / "DATA-07" / "A5" / "A5-07-R3-04").resolve()
    output = args.out.resolve()
    require(output.is_relative_to(evidence) and output.suffix == ".json" and output.parent.is_dir(),
            "existing R3 evidence directory and JSON filename required")
    # Reserve the output before any service is accessed. A hard interruption
    # leaves an explicitly incomplete fragment rather than silently losing it.
    with output.open("x", encoding="utf-8") as file:
        json.dump({"kind": "client-fragment-not-acceptance", "state": "incomplete",
                   "namespace": manifest["namespace"], "users": args.users, "rep": args.rep}, file)
        file.flush()
    try:
        result = collect(manifest, args.users, args.rep)
    except Exception as exc:
        result = dict(kind="client-fragment-not-acceptance", namespace=manifest["namespace"], users=args.users,
                      rep=args.rep, requests=[], expected_attempts=[], confirmation_timeouts=0, unexpected_errors=1,
                      errors=[{"type": type(exc).__name__, "phase": "preflight-or-worker-start"}])
    temporary = output.with_suffix(".json.pending")
    with temporary.open("x", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
    temporary.replace(output)
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
