"""A5-07 offline WSGI + real MySQL + in-process QUEUE benchmark.

No HTTP listeners or Kafka broker. All requests pass the actual WSGI middleware;
the producer transport alone is replaced. Only a fresh a507_* loopback DB is
accepted. The output is a fixed-workload correctness/latency baseline, NOT a
Waitress/Nginx deployment capacity result.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import io
import json
import math
import os
from pathlib import Path
import re
import statistics
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlencode
from wsgiref.util import setup_testing_defaults

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))


def percentile(values, p):
    values = sorted(values)
    return round(values[max(0, math.ceil(len(values) * p / 100) - 1)], 3) if values else None


def metrics(values):
    return dict(count=len(values), p50_ms=percentile(values, 50),
                p95_ms=percentile(values, 95), p99_ms=percentile(values, 99))


class MemoryQueue:
    """One partition of immutable messages, monotonic simulated committed position."""
    def __init__(self):
        self.lock = threading.Condition()
        self.items = []
        self.committed = 0
        self.peak = 0
        self.commit_ms = []
        self.last_publish = None
        self.last_commit = None
        self.error = None

    def publish(self, event, *, destination=None, key=None):
        from practice import draft_queue
        topic = destination or draft_queue.topic()
        assert topic == draft_queue.topic(), "Unexpected synthetic topic"
        data = draft_queue.encode(event)
        key = key or str(event["attempt"]).encode()
        with self.lock:
            if self.error:
                raise RuntimeError("Synthetic consumer stopped")
            now = time.perf_counter()
            index = len(self.items)
            self.items.append((SimpleNamespace(error=lambda: None, topic=lambda: topic,
                key=lambda: key, value=lambda: data, offset=lambda: index, partition=lambda: 0), now))
            self.last_publish = now
            self.peak = max(self.peak, len(self.items) - self.committed)
            self.lock.notify_all()

    def consume(self, num_messages, timeout):
        with self.lock:
            if self.committed == len(self.items):
                self.lock.wait(min(timeout, .05))
            return [record for record, _ in self.items[self.committed:self.committed + num_messages]]

    def commit(self, *, offsets, asynchronous):
        from practice import draft_queue
        assert not asynchronous and len(offsets) == 1
        part = offsets[0]
        with self.lock:
            assert part.topic == draft_queue.topic() and part.partition == 0
            assert self.committed < part.offset <= len(self.items)
            now = time.perf_counter()
            self.commit_ms.extend((now - stamp) * 1000 for _, stamp in self.items[self.committed:part.offset])
            self.committed = part.offset
            self.last_commit = now
            self.lock.notify_all()
        return offsets

    def snapshot(self):
        with self.lock:
            return dict(published=len(self.items), committed=self.committed,
                        lag=len(self.items) - self.committed, peak_lag=self.peak,
                        publish_to_db_and_simulated_commit=metrics(self.commit_ms),
                        last_publish_to_final_commit_ms=round((self.last_commit - self.last_publish) * 1000, 3)
                        if self.last_commit is not None and self.last_publish is not None else None,
                        error=self.error)

    def writer(self, stop):
        from django.db import connections
        from practice.draft_queue import consume_batch
        try:
            while not stop.is_set() or self.snapshot()["lag"]:
                consume_batch(self)
        except Exception as exc:
            with self.lock:
                self.error = type(exc).__name__
                self.lock.notify_all()
        finally:
            connections.close_all()


class WsgiSession:
    def __init__(self, app, session, csrf):
        self.app, self.session, self.csrf = app, session, csrf

    def request(self, path, data=None):
        from django.conf import settings
        env = {}
        setup_testing_defaults(env)
        payload = b"" if data is None else urlencode(data).encode()
        env.update(REQUEST_METHOD="GET" if data is None else "POST", PATH_INFO=path,
                   SERVER_NAME="127.0.0.1", SERVER_PORT="80", HTTP_HOST="127.0.0.1",
                   HTTP_COOKIE=f"{settings.SESSION_COOKIE_NAME}={self.session}; {settings.CSRF_COOKIE_NAME}={self.csrf}",
                   HTTP_X_CSRFTOKEN=self.csrf, HTTP_ORIGIN="http://127.0.0.1",
                   CONTENT_TYPE="application/x-www-form-urlencoded", CONTENT_LENGTH=str(len(payload)))
        env["wsgi.input"] = io.BytesIO(payload)
        env["wsgi.multithread"] = True
        status = []
        response = self.app(env, lambda text, headers, exc_info=None: status.append(int(text.split()[0])))
        try:
            body = b"".join(response)
        finally:
            response.close()
        assert len(status) == 1
        return status[0], body


def completed_payload(tag):
    result = {"action": "submit", "revision": 1}
    for code, debit, credit, amount in (("A01-01", "6602", "1002", "600.00"),
                                       ("A01-02", "1002", "6001", "2000.00"),
                                       ("A01-03", "1001", "1002", "500.00")):
        for field, value in (("memo", f"{tag}-{code}"), ("debit_account", debit),
                             ("credit_account", credit), ("debit_amount", amount), ("credit_amount", amount)):
            result[f"{code}-{field}"] = value
    return result


def user_workload(app, session, csrf, attempt, foreign, tag, barrier, round_id, poll_profile):
    from django.db import connections
    from django.urls import reverse
    transport = WsgiSession(app, session, csrf)
    rows = []
    error = None

    def request(kind, path, data=None, allowed=(200,)):
        started = time.perf_counter()
        code = None
        try:
            code, body = transport.request(path, data)
            if code not in allowed:
                raise RuntimeError(f"{kind} returned {code}, expected {allowed}")
            return code, body
        finally:
            rows.append(dict(round=round_id, user=tag, operation=kind, status=code,
                             elapsed_ms=round((time.perf_counter() - started) * 1000, 3), expected=code in allowed))

    def wait_receipt(kind, path, ticket):
        browser = poll_profile == "browser"
        end = time.monotonic() + (20 if browser else 30)
        delay = (.35 if kind == "autosave_poll" else .3) if browser else .15
        while time.monotonic() < end:
            if browser:
                time.sleep(min(delay, max(0, end - time.monotonic())))
                if time.monotonic() >= end:
                    break
            code, body = request(kind, path, {"ticket": ticket}, allowed=(200, 202))
            if browser and time.monotonic() >= end:
                break
            data = json.loads(body)
            if code == 200:
                assert data["status"] == "saved"
                return data
            assert data["status"] == "queued"
            if browser:
                delay = min(delay * 2, 2)
            else:
                time.sleep(delay)
        raise TimeoutError(f"{kind} persistence confirmation timed out")

    try:
        # All synthetic users begin the measured wave together.
        barrier.wait(30)
        edit = reverse("practice:edit", args=[attempt])
        autosave = reverse("practice:autosave", args=[attempt])
        request("dashboard", reverse("dashboard"))
        request("edit_read", edit)
        _, body = request("autosave_enqueue", autosave, {"revision": 0, "A01-01-memo": tag}, allowed=(202,))
        receipt = wait_receipt("autosave_poll", reverse("practice:autosave_status", args=[attempt]), json.loads(body)["ticket"])
        assert receipt["revision"] == 1
        _, body = request("expected_stale", autosave, {"revision": 0, "A01-01-memo": "stale"}, allowed=(409,))
        assert json.loads(body)["status"] == "conflict"
        _, body = request("submit_enqueue", edit, completed_payload(tag), allowed=(202,))
        ticket = re.search(rb'data-ticket="([^"]+)"', body)
        assert ticket, "missing command ticket"
        receipt = wait_receipt("submit_poll", reverse("command_receipt"), ticket.group(1).decode())
        result = reverse("practice:result", args=[attempt])
        assert receipt["url"] == result
        request("result_read", result)
        _, body = request("history_read", reverse("practice:history"))
        assert result.encode() in body
        request("expected_foreign", reverse("practice:edit", args=[foreign]), allowed=(404,))
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        connections.close_all()
    return rows, error


def mysql_status(db):
    keys = ("Threads_connected", "Innodb_row_lock_waits", "Innodb_row_lock_time", "Innodb_deadlocks")
    with db.cursor() as cur:
        cur.execute("SHOW GLOBAL STATUS WHERE Variable_name IN (%s,%s,%s,%s)", keys)
        result = {key: int(value) for key, value in cur.fetchall()}
        if "Innodb_deadlocks" not in result:
            cur.execute("SELECT COUNT, STATUS FROM information_schema.INNODB_METRICS WHERE NAME=%s", ("lock_deadlocks",))
            row = cur.fetchone()
            if row and row[1].lower() == "enabled":
                result["Innodb_deadlocks"] = int(row[0])
        return result


def own_working_set():
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
            (name, ctypes.c_size_t) for name in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
            "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
    data = Counters()
    data.cb = ctypes.sizeof(data)
    ctypes.windll.kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    ctypes.windll.psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(data), data.cb):
        return round(data.WorkingSetSize / (1024 * 1024), 2)
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--levels", default="20,50,100")
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--poll-profile", choices=("aggressive", "browser"), default="aggressive")
    args = parser.parse_args(argv)
    levels = [int(level) for level in args.levels.split(",")]
    assert levels and all(2 <= n <= 100 for n in levels) and 1 <= args.reps <= 3
    # Fail before touching any database except a fresh, reserved synthetic instance.
    dbname = os.environ.get("ACCOUNTING_MYSQL_DATABASE", "")
    assert re.fullmatch(r"a507_[0-9a-f]{12}", dbname)
    assert os.environ.get("ACCOUNTING_MYSQL_HOST") == "127.0.0.1"
    assert 28900 <= int(os.environ.get("ACCOUNTING_MYSQL_PORT", "0")) < 29000
    assert os.environ.get("ACCOUNTING_DRAFT_KAFKA") == "1"
    assert os.environ.get("ACCOUNTING_KAFKA_SERVERS") == "127.0.0.1:1"
    assert os.environ.get("DJANGO_SETTINGS_MODULE") == "platform_config.settings_mysql"
    assert os.environ.get("ACCOUNTING_KAFKA_NAMESPACE") == dbname

    import django
    import pymysql
    from django.core.wsgi import get_wsgi_application
    app = get_wsgi_application()
    from django.contrib.auth.models import User
    from django.conf import settings
    from django.db import connection, connections
    from django.middleware.csrf import _get_new_csrf_string
    from django.test import Client
    from teaching.models import Case, CommandReceipt, RejectedMessage
    from practice import draft_queue
    from practice.models import PracticeAttempt
    from basic_accounting.case_a01 import OPENING, SOURCES
    assert connection.vendor == "mysql" and settings.DATABASES["default"]["NAME"] == dbname
    assert not User.objects.exists() and not PracticeAttempt.objects.exists()
    assert not CommandReceipt.objects.exists() and not RejectedMessage.objects.exists()
    args.out.mkdir(parents=True, exist_ok=True)
    case = Case.objects.get(code="A01", version=1)
    User.objects.bulk_create([User(username=f"a507_{i:03d}", password="!") for i in range(100)])
    users = list(User.objects.order_by("username"))
    sessions = []
    for user in users:
        client = Client()
        client.force_login(user)
        sessions.append((client.cookies[settings.SESSION_COOKIE_NAME].value, _get_new_csrf_string()))

    def observe_db(samples, stop, errors):
        db = None
        try:
            db = pymysql.connect(host="127.0.0.1", port=int(os.environ["ACCOUNTING_MYSQL_PORT"]),
                user=os.environ.get("ACCOUNTING_A507_MONITOR_USER", os.environ["ACCOUNTING_MYSQL_USER"]),
                password=os.environ.get("ACCOUNTING_A507_MONITOR_PASSWORD", os.environ["ACCOUNTING_MYSQL_PASSWORD"]),
                autocommit=True, connect_timeout=3)
            while True:
                samples.append({**mysql_status(db), "working_set_mib": own_working_set()})
                if stop.wait(.2):
                    samples.append({**mysql_status(db), "working_set_mib": own_working_set()})
                    return
        except Exception as event:
            errors.append(type(event).__name__)
        finally:
            if db is not None:
                db.close()

    results = []
    raw_path = args.out / "requests.jsonl"
    with raw_path.open("w", encoding="utf-8") as raw:
        for rep in range(1, args.reps + 1):
            for n in levels:
                # Reset only the synthetic fixture in this uniquely named DB.
                PracticeAttempt.objects.filter(student_id__in=[u.pk for u in users]).delete()
                CommandReceipt.objects.filter(actor_id__in=[u.pk for u in users]).delete()
                PracticeAttempt.objects.bulk_create([PracticeAttempt(student=u, case=case,
                    opening_balances={code: format(amount, ".2f") for code, amount in OPENING.items()},
                    vouchers={source.code: {} for source in SOURCES}) for u in users])
                attempts = {row.student_id: row.pk for row in PracticeAttempt.objects.all()}
                mem = MemoryQueue()
                stop, monitor_stop = threading.Event(), threading.Event()
                samples, observe_errors = [], []
                writer = threading.Thread(target=mem.writer, args=(stop,), daemon=True)
                monitor = threading.Thread(target=observe_db, args=(samples, monitor_stop, observe_errors), daemon=True)
                barrier = threading.Barrier(n + 1)
                round_id = f"r{rep}-n{n}"
                rows, errors = [], []
                with patch.object(draft_queue, "publish", side_effect=mem.publish):
                    writer.start(); monitor.start()
                    try:
                        with ThreadPoolExecutor(max_workers=n) as pool:
                            futures = [pool.submit(user_workload, app, *sessions[i], attempts[users[i].pk],
                                attempts[users[(i + 1) % 100].pk], f"{round_id}-{i:03d}", barrier, round_id, args.poll_profile)
                                for i in range(n)]
                            start, cpu = time.perf_counter(), time.process_time()
                            barrier.wait(30)
                            for i, future in enumerate(futures):
                                observed, problem = future.result(timeout=90)
                                rows.extend(observed)
                                if problem:
                                    errors.append(dict(user=i, error=problem))
                            elapsed, cpu_seconds = time.perf_counter() - start, time.process_time() - cpu
                    finally:
                        stop.set(); writer.join(45)
                        monitor_stop.set(); monitor.join(5)
                queue_stat = mem.snapshot()
                saved = list(PracticeAttempt.objects.filter(pk__in=[attempts[u.pk] for u in users[:n]]))
                expected_memos = {attempts[users[i].pk]: f"{round_id}-{i:03d}-A01-01" for i in range(n)}
                correct = sum(row.revision == 2 and row.score == 100 and row.completed_at is not None and
                    row.vouchers.get("A01-01", {}).get("memo") == expected_memos[row.pk] for row in saved)
                expected_receipts = {}
                for msg, _ in mem.items:
                    event = json.loads(msg.value())
                    if event["schema"] == 2:
                        expected_receipts[event["command"]] = (event["actor"], draft_queue.fingerprint(event), "")
                actual_receipts = {str(r.command_id): (r.actor_id, r.payload_fingerprint, r.error)
                                   for r in CommandReceipt.objects.all()}
                inactive_unchanged = PracticeAttempt.objects.filter(student_id__in=[u.pk for u in users[n:]])
                inactive_ok = inactive_unchanged.count() == 100 - n and not inactive_unchanged.exclude(revision=0).exists()
                status_counts = Counter(str(r["status"]) for r in rows)
                by_op = defaultdict(list)
                for row in rows:
                    by_op[row["operation"]].append(row["elapsed_ms"])
                    raw.write(json.dumps(row, ensure_ascii=False) + "\n")
                raw.flush()
                db_delta = {key: samples[-1][key] - samples[0][key] for key in
                    ("Innodb_row_lock_waits", "Innodb_row_lock_time", "Innodb_deadlocks")
                    if samples and key in samples[0] and key in samples[-1]}
                wm = [s["working_set_mib"] for s in samples if s.get("working_set_mib") is not None]
                result = dict(round=round_id, users=n, poll_profile=args.poll_profile, elapsed_s=round(elapsed, 3),
                    requests=len(rows), rps=round(len(rows)/elapsed, 3), status_counts=dict(status_counts),
                    latency=metrics([r["elapsed_ms"] for r in rows]), operations={k: metrics(v) for k,v in by_op.items()},
                    unexpected_responses=sum(not r["expected"] for r in rows), errors=errors,
                    correct_attempts=correct, expected_attempts=n, receipt_count=len(actual_receipts),
                    receipts_exact=actual_receipts == expected_receipts and len(actual_receipts) == n,
                    inactive_unchanged=inactive_ok, rejected=RejectedMessage.objects.count(),
                    expected_conflicts=status_counts.get("409", 0), expected_foreign=status_counts.get("404", 0),
                    synthetic_queue=queue_stat, writer_stopped=not writer.is_alive(),
                    process_cpu_core_equivalent=round(cpu_seconds/elapsed, 3), process_working_set_peak_mib=max(wm, default=None),
                    mysql_sampled_connections_peak=max((s.get("Threads_connected", 0) for s in samples), default=None),
                    mysql_status_delta=db_delta, monitor_errors=observe_errors)
                result["correctness_pass"] = (not errors and not result["unexpected_responses"] and correct == n and
                    result["receipts_exact"] and inactive_ok and not result["rejected"] and
                    result["expected_conflicts"] == n and result["expected_foreign"] == n and
                    queue_stat["published"] == queue_stat["committed"] == 2*n and not queue_stat["error"] and not writer.is_alive())
                result["monitoring_pass"] = bool(samples and not observe_errors and not monitor.is_alive()
                    and result["mysql_sampled_connections_peak"] is not None
                    and result["process_working_set_peak_mib"] is not None
                    and len(db_delta) == 3)
                results.append(result)
                (args.out / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
                print(round_id, "requests", len(rows), "P95", result["latency"]["p95_ms"], "RPS", result["rps"],
                      "queue", queue_stat["committed"], "correct", correct, "/", n,
                      "status", status_counts, "errors", len(errors), flush=True)
                if not result["correctness_pass"]:
                    raise RuntimeError(f"{round_id} correctness failed; see results.json")
    summary = {}
    for n in levels:
        rounds = [r for r in results if r["users"] == n]
        summary[n] = dict(reps=len(rounds), p95_median=statistics.median(r["latency"]["p95_ms"] for r in rounds),
            p99_median=statistics.median(r["latency"]["p99_ms"] for r in rounds),
            rps_median=statistics.median(r["rps"] for r in rounds),
            queue_p95_median=statistics.median(r["synthetic_queue"]["publish_to_db_and_simulated_commit"]["p95_ms"] for r in rounds),
            correct_attempts=sum(r["correct_attempts"] for r in rounds),
            monitoring_pass=all(r["monitoring_pass"] for r in rounds),
            max_connections=max((r["mysql_sampled_connections_peak"] for r in rounds
                                 if r["mysql_sampled_connections_peak"] is not None), default=None))
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    connections.close_all()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
