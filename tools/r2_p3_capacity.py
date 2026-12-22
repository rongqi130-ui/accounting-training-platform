"""DATA-08-R2-NGINX-PROD P3: isolated capacity benchmark.

Compares two topologies on identical synthetic data:
  * single : one Waitress (4 threads) addressed directly on 127.0.0.1:<backend1>
  * dual   : Nginx 8444-equivalent reverse proxy -> two Waitress (4 threads each)
             using the same directives as deploy/linux/prod/nginx-campus.conf

Workloads: login, task query, voucher save, autosave (Kafka queue), submit/grade
(Kafka command), mixed. Concurrency levels default to 10/30/60/100/200.
No production data, service or configuration is touched.

Usage:
    python tools/r2_p3_capacity.py <evidence-dir> [--smoke]
"""
import argparse
import ctypes
import http.client
import json
import math
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r2_nginx_verify as r2

LEVELS = [10, 30, 60, 100, 200]
WORKLOADS = ["login", "task_query", "voucher_save", "autosave", "submit_grade", "mixed"]
SOURCE_CODES = ("A01-01", "A01-02", "A01-03")
DB_STATUS_KEYS = (
    "Threads_connected", "Threads_running", "Innodb_row_lock_waits",
    "Innodb_row_lock_current_waits", "Innodb_row_lock_time", "Innodb_deadlocks",
    "Handler_rollback", "Handler_commit", "Questions", "Aborted_connects",
    "Max_used_connections", "Com_commit", "Com_rollback",
)

# ------------------------------------------------------------------ Windows process sampling
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_psapi = ctypes.WinDLL("psapi", use_last_error=True)
_PROCESS_QUERY_INFORMATION = 0x0400
_PROCESS_VM_READ = 0x0010
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_TH32CS_SNAPPROCESS = 0x00000002


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
    ]


class _PROCESSENTRY32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_char * 260),
    ]


_k32.OpenProcess.restype = wintypes.HANDLE
_k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k32.CloseHandle.restype = wintypes.BOOL
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.GetProcessTimes.restype = wintypes.BOOL
_k32.GetProcessTimes.argtypes = [wintypes.HANDLE, ctypes.POINTER(_FILETIME),
                                 ctypes.POINTER(_FILETIME), ctypes.POINTER(_FILETIME),
                                 ctypes.POINTER(_FILETIME)]
_k32.GetSystemTimes.restype = wintypes.BOOL
_k32.GetSystemTimes.argtypes = [ctypes.POINTER(_FILETIME), ctypes.POINTER(_FILETIME),
                                ctypes.POINTER(_FILETIME)]
_k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
_k32.Process32First.restype = wintypes.BOOL
_k32.Process32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32)]
_k32.Process32Next.restype = wintypes.BOOL
_k32.Process32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32)]
_psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
_psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESS_MEMORY_COUNTERS),
                                        wintypes.DWORD]


def _ft(value):
    return (value.dwHighDateTime << 32) | value.dwLowDateTime


def child_processes(parent_pid):
    snapshot = _k32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if snapshot in (0, wintypes.HANDLE(-1).value):
        return []
    children = []
    try:
        entry = _PROCESSENTRY32()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32)
        if _k32.Process32First(snapshot, ctypes.byref(entry)):
            while True:
                if entry.th32ParentProcessID == parent_pid:
                    children.append((entry.th32ProcessID,
                                     entry.szExeFile.decode("ascii", "replace")))
                if not _k32.Process32Next(snapshot, ctypes.byref(entry)):
                    break
    finally:
        _k32.CloseHandle(snapshot)
    return children


def process_times(pid):
    """Return (cpu_seconds_total, rss_bytes) or None when the process is gone."""
    handle = _k32.OpenProcess(_PROCESS_QUERY_INFORMATION | _PROCESS_VM_READ, False, int(pid))
    if not handle:
        handle = _k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return None
    try:
        creation, exit_, kernel, user = _FILETIME(), _FILETIME(), _FILETIME(), _FILETIME()
        if not _k32.GetProcessTimes(handle, ctypes.byref(creation), ctypes.byref(exit_),
                                    ctypes.byref(kernel), ctypes.byref(user)):
            return None
        cpu = (_ft(kernel) + _ft(user)) / 1e7
        counters = _PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
        rss = 0
        if _psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            rss = counters.WorkingSetSize
        return cpu, rss
    finally:
        _k32.CloseHandle(handle)


def system_cpu_times():
    idle, kernel, user = _FILETIME(), _FILETIME(), _FILETIME()
    if not _k32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        return None
    # kernel includes idle time on Windows.
    return _ft(idle), _ft(kernel) + _ft(user)


# ------------------------------------------------------------------ HTTP keep-alive client
class KeepAliveClient:
    """One persistent HTTP/1.1 connection owned by a single thread."""

    def __init__(self, port, cookie_header, timeout=60):
        self.port = port
        self.cookie = cookie_header
        self.timeout = timeout
        self.csrf = None
        match = re.search(r"csrftoken=([^;]+)", cookie_header or "")
        if match:
            self.csrf = match.group(1)
        self.conn = None

    def close(self):
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None

    def request(self, method, path, *, form=None, json_body=None, headers=None):
        body = None
        hdrs = {"Host": f"127.0.0.1:{self.port}", "Connection": "keep-alive"}
        if form is not None:
            body = urllib.parse.urlencode(form).encode()
            hdrs["Content-Type"] = "application/x-www-form-urlencoded"
        elif json_body is not None:
            body = json.dumps(json_body, ensure_ascii=False).encode()
            hdrs["Content-Type"] = "application/json"
        if self.cookie:
            hdrs["Cookie"] = self.cookie
        if self.csrf and method not in ("GET", "HEAD"):
            hdrs["X-CSRFToken"] = self.csrf
        hdrs.update(headers or {})
        started = time.monotonic()
        try:
            if self.conn is None:
                self.conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=self.timeout)
            self.conn.request(method, path, body=body, headers=hdrs)
            response = self.conn.getresponse()
            data = response.read()
            status = response.status
            resp_headers = dict(response.getheaders())
            if response.will_close:
                self.close()
        except Exception as exc:
            self.close()
            return r2.Response(0, {}, repr(exc).encode(), time.monotonic() - started)
        return r2.Response(status, resp_headers, data, time.monotonic() - started)


def role_cookie(port, username, password):
    client = r2.login(port, username, password)
    cookie = f"sessionid={client.cookie('sessionid')}; csrftoken={client.cookie('csrftoken')}"
    return cookie


# ------------------------------------------------------------------ monitor thread
class Monitor(threading.Thread):
    def __init__(self, stack, db, topics, interval=0.25):
        super().__init__(daemon=True)
        self.stack = stack
        self.db = db
        self.topics = topics
        self.interval = interval
        self.stop_event = threading.Event()
        self.samples = []
        self.lock = threading.Lock()
        self.targets = {}
        self.handles = {}
        self.prev_proc = {}
        self.prev_system = None
        self.probes = {}
        self.errors = []

    def set_targets(self, targets):
        self.targets = dict(targets)
        self.prev_proc = {}
        self.prev_system = None

    def _probe(self, topic):
        from confluent_kafka import Consumer
        probe = self.probes.get(topic)
        if probe is None:
            probe = Consumer({
                "bootstrap.servers": f"127.0.0.1:{self.stack.kafka_port}",
                "group.id": topic + ".writer", "enable.auto.commit": False,
            })
            self.probes[topic] = probe
        return probe

    def run(self):
        last_kafka = 0.0
        kafka_state = {}
        while not self.stop_event.is_set():
            now = time.monotonic()
            sample = {"t": time.time(), "procs": {}, "db": {}, "kafka": {}}
            try:
                system = system_cpu_times()
                if system is not None:
                    if self.prev_system is not None:
                        d_idle = system[0] - self.prev_system[0]
                        d_total = system[1] - self.prev_system[1]
                        if d_total > 0:
                            sample["system_cpu_pct"] = round(100.0 * (1.0 - d_idle / d_total), 1)
                    self.prev_system = system
                for pid, label in list(self.targets.items()):
                    values = process_times(pid)
                    if values is None:
                        continue
                    cpu_s, rss = values
                    entry = {"pid": pid, "cpu_s": round(cpu_s, 3), "rss_mb": round(rss / 1048576.0, 1)}
                    prev = self.prev_proc.get(pid)
                    if prev is not None and now > prev[0]:
                        entry["cpu_pct"] = round(100.0 * (cpu_s - prev[1]) / (now - prev[0]), 1)
                    self.prev_proc[pid] = (now, cpu_s)
                    sample["procs"][label] = entry
            except Exception as exc:
                self.errors.append("proc: " + repr(exc))
            try:
                status = {}
                for row in self.db.rows("SHOW GLOBAL STATUS"):
                    name = row["Variable_name"]
                    if name in DB_STATUS_KEYS:
                        status[name] = int(row["Value"])
                sample["db"] = {
                    "status": status,
                    "lock_wait_rows": int(self.db.scalar(
                        "SELECT COUNT(*) FROM performance_schema.data_lock_waits") or 0),
                    "trx": int(self.db.scalar(
                        "SELECT COUNT(*) FROM information_schema.innodb_trx") or 0),
                }
            except Exception as exc:
                self.errors.append("db: " + repr(exc))
            if now - last_kafka >= 1.0:
                last_kafka = now
                for topic in self.topics:
                    try:
                        from confluent_kafka import TopicPartition
                        probe = self._probe(topic)
                        part = TopicPartition(topic, 0)
                        committed = probe.committed([part], timeout=5)[0].offset
                        high = probe.get_watermark_offsets(part, timeout=5)[1]
                        lag = high if committed < 0 else max(0, high - committed)
                        kafka_state[topic] = {"committed": committed, "high": high, "lag": lag}
                    except Exception as exc:
                        kafka_state[topic] = {"error": repr(exc)[:160]}
                sample["kafka"] = {k: dict(v) for k, v in kafka_state.items()}
            with self.lock:
                self.samples.append(sample)
            self.stop_event.wait(self.interval)
        for probe in self.probes.values():
            try:
                probe.close()
            except Exception:
                pass

    def stop(self):
        self.stop_event.set()
        self.join(timeout=10)


def window_summary(samples, start_epoch, end_epoch):
    window = [s for s in samples if start_epoch <= s["t"] <= end_epoch]
    procs = {}
    for sample in window:
        for label, entry in sample["procs"].items():
            bucket = procs.setdefault(label, {"pid": entry["pid"], "cpu_pct": [], "rss_mb": []})
            if entry.get("cpu_pct") is not None:
                bucket["cpu_pct"].append(entry["cpu_pct"])
            bucket["rss_mb"].append(entry["rss_mb"])
    proc_summary = {}
    for label, bucket in procs.items():
        proc_summary[label] = {
            "pid": bucket["pid"],
            "cpu_pct_avg": round(sum(bucket["cpu_pct"]) / len(bucket["cpu_pct"]), 1)
            if bucket["cpu_pct"] else 0.0,
            "cpu_pct_peak": round(max(bucket["cpu_pct"]), 1) if bucket["cpu_pct"] else 0.0,
            "rss_mb_peak": round(max(bucket["rss_mb"]), 1) if bucket["rss_mb"] else 0.0,
        }
    system = [s["system_cpu_pct"] for s in window if "system_cpu_pct" in s]
    db_summary = {}
    for key in ("Threads_connected", "Threads_running", "Innodb_row_lock_current_waits",
                "Max_used_connections"):
        values = [s["db"]["status"].get(key) for s in window if s.get("db", {}).get("status")]
        values = [v for v in values if v is not None]
        db_summary[f"{key}_peak"] = max(values) if values else None
    for key in ("lock_wait_rows", "trx"):
        values = [s["db"].get(key) for s in window if s.get("db")]
        values = [v for v in values if v is not None]
        db_summary[f"{key}_peak"] = max(values) if values else None
    kafka_summary = {}
    for topic in {t for s in window for t in s.get("kafka", {})}:
        entries = [s["kafka"][topic] for s in window if topic in s.get("kafka", {})]
        lags = [e["lag"] for e in entries if "lag" in e]
        kafka_summary[topic] = {
            "max_lag": max(lags) if lags else None,
            "last": entries[-1] if entries else None,
        }
    return {
        "samples": len(window),
        "system_cpu_pct_avg": round(sum(system) / len(system), 1) if system else None,
        "system_cpu_pct_peak": round(max(system), 1) if system else None,
        "processes": proc_summary,
        "db": db_summary,
        "kafka": kafka_summary,
    }


# ------------------------------------------------------------------ database / kafka helpers
def db_status_snapshot(db):
    status = {}
    for row in db.rows("SHOW GLOBAL STATUS"):
        if row["Variable_name"] in DB_STATUS_KEYS:
            status[row["Variable_name"]] = int(row["Value"])
    return status


def status_delta(before, after):
    return {key: after.get(key, 0) - before.get(key, 0)
            for key in DB_STATUS_KEYS if key != "Max_used_connections"}


def kafka_offsets(kafka_port, topic):
    from confluent_kafka import Consumer, TopicPartition
    probe = Consumer({"bootstrap.servers": f"127.0.0.1:{kafka_port}",
                      "group.id": topic + ".writer", "enable.auto.commit": False})
    try:
        part = TopicPartition(topic, 0)
        committed = probe.committed([part], timeout=10)[0].offset
        high = probe.get_watermark_offsets(part, timeout=10)[1]
        return {"committed": committed, "high": high}
    finally:
        probe.close()


# ------------------------------------------------------------------ nginx (production-like)
def start_nginx_prod(stack, evidence):
    root = stack.state / "nginx-p3"
    for sub in ("conf", "logs", "temp/client_body", "temp/proxy", "temp/fastcgi",
                "temp/uwsgi", "temp/scgi"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    shutil.copy(r2.NGINX_HOME / "conf" / "mime.types", root / "conf" / "mime.types")
    conf = f"""worker_processes 1;
error_log logs/error.log warn;
pid logs/nginx.pid;
events {{ worker_connections 1024; }}
http {{
    include mime.types;
    default_type application/octet-stream;
    log_format main '$remote_addr [$time_local] "$request" $status $body_bytes_sent '
                    'up=$upstream_addr urt=$upstream_response_time rt=$request_time';
    access_log logs/access.log main;
    sendfile on;
    keepalive_timeout 65;
    client_max_body_size 3m;
    client_body_temp_path temp/client_body;
    proxy_temp_path temp/proxy;
    fastcgi_temp_path temp/fastcgi;
    uwsgi_temp_path temp/uwsgi;
    scgi_temp_path temp/scgi;
    upstream accounting_v030_backend {{
        server 127.0.0.1:{stack.backend1} max_fails=1 fail_timeout=5s;
        server 127.0.0.1:{stack.backend2} max_fails=1 fail_timeout=5s;
        keepalive 32;
    }}
    server {{
        listen 127.0.0.1:{stack.nginx_port};
        server_name 127.0.0.1;
        location / {{
            proxy_pass http://accounting_v030_backend;
            proxy_http_version 1.1;
            # Same directives as deploy/linux/prod/nginx-campus.conf:
            # non_idempotent deliberately omitted.
            proxy_next_upstream error timeout;
            proxy_connect_timeout 5s;
            proxy_send_timeout 65s;
            proxy_read_timeout 65s;
            proxy_set_header Host $http_host;
            proxy_set_header X-Forwarded-Proto $scheme;
            proxy_set_header X-Forwarded-For "";
            proxy_set_header Connection "";
        }}
    }}
}}
"""
    (root / "conf" / "nginx.conf").write_text(conf, encoding="ascii")
    (evidence / "nginx-p3.conf").write_text(conf, encoding="ascii")
    stack.nginx_root = root
    test = subprocess.run([str(r2.NGINX_HOME / "nginx.exe"), "-p", str(root) + "\\",
                           "-c", "conf/nginx.conf", "-t"], capture_output=True, text=True, timeout=30)
    if test.returncode != 0:
        raise RuntimeError("nginx config test failed: " + (test.stderr or test.stdout))
    stack.nginx_proc = subprocess.Popen(
        [str(r2.NGINX_HOME / "nginx.exe"), "-p", str(root) + "\\", "-c", "conf/nginx.conf"],
        cwd=r2.NGINX_HOME, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if not r2.wait_port(stack.nginx_port, 30):
        raise RuntimeError("nginx did not start")
    return root


# ------------------------------------------------------------------ consumer
def start_consumer(stack, evidence, kafka_env):
    stop_file = stack.state / "p3-consumer.stop"
    ready_file = stack.state / "p3-consumer.ready"
    stop_file.unlink(missing_ok=True)
    ready_file.unlink(missing_ok=True)
    env = dict(stack.base_env)
    env.update(kafka_env)
    log = (evidence / "consumer.log").open("ab")
    proc = subprocess.Popen(
        [str(r2.PYTHON), "manage.py", "kafka_consumer", "--stop-file", str(stop_file),
         "--ready-file", str(ready_file)],
        cwd=r2.BASE, env=env, stdout=log, stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NO_WINDOW)
    deadline = time.monotonic() + 90
    while not ready_file.exists() and time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("kafka consumer exited early")
        time.sleep(0.2)
    if not ready_file.exists():
        raise RuntimeError("kafka consumer not ready")
    return proc, stop_file


def stop_consumer(proc, stop_file):
    if proc is None:
        return
    try:
        stop_file.touch()
    except Exception:
        pass
    try:
        proc.wait(20)
    except subprocess.TimeoutExpired:
        proc.kill()


# ------------------------------------------------------------------ request building
def submit_form(attempt_id, memo_prefix):
    form = {"action": "submit", "revision": "0"}
    for code in SOURCE_CODES:
        form.update({
            f"{code}-memo": f"{memo_prefix}-{code}",
            f"{code}-debit_account": "1002", f"{code}-debit_amount": "100.00",
            f"{code}-credit_account": "4001", f"{code}-credit_amount": "100.00",
        })
    return form


def autosave_form(revision, memo):
    return {
        "revision": str(revision), "A01-01-memo": memo,
        "A01-01-debit_account": "1002", "A01-01-debit_amount": "100.00",
        "A01-01-credit_account": "4001", "A01-01-credit_amount": "100.00",
    }


def outcome_of(status, expected=(200,)):
    if status in expected:
        return "ok"
    if status == 409:
        return "conflict"
    if status == 0 or status >= 500:
        return "http_error"
    return "other"


def record(op, status, elapsed_s, outcome, *, http_s=None, e2e_s=None,
           http_requests=1, error=None):
    latency = (e2e_s if e2e_s is not None else elapsed_s) * 1000
    return {
        "op": op, "status": int(status), "outcome": outcome,
        "latency_ms": round(latency, 2),
        "http_ms": round((http_s if http_s is not None else elapsed_s) * 1000, 2),
        "e2e_ms": round(e2e_s * 1000, 2) if e2e_s is not None else None,
        "http_requests": http_requests, "error": error,
    }


def error_text(response, limit=160):
    data = response.json()
    code = None
    if isinstance(data, dict):
        error = data.get("error")
        if isinstance(error, dict):
            code = error.get("code")
        if data.get("status"):
            code = data.get("status")
    text = response.text(limit) if response is not None else ""
    return {"code": code, "body": text[:limit] if code is None else None}


# ------------------------------------------------------------------ context and virtual users
class Context:
    def __init__(self, stack, fixture, p3, target_port, db, topology):
        self.stack = stack
        self.fixture = fixture
        self.p3 = p3
        self.port = target_port
        self.db = db
        self.topology = topology
        self.password = fixture["password"]
        self.task_a = fixture["tasks"]["student_a"]
        self.cookies = {
            "teacher": role_cookie(target_port, "r2_teacher", self.password),
            "student": role_cookie(target_port, "r2_student_a", self.password),
            "practice": role_cookie(target_port, "r2_practice", self.password),
            "login": role_cookie(target_port, "r2_student_b", self.password),
        }
        self.csrf = {}
        for role, cookie in self.cookies.items():
            match = re.search(r"csrftoken=([^;]+)", cookie)
            self.csrf[role] = match.group(1) if match else None
        self.voucher_runtime = {}
        for index in range(max(LEVELS)):
            book_key = ("teacher1", "teacher2", "teacher3")[index % 3]
            slot = index // 3
            entry = p3["vouchers"][book_key][slot]
            row = db.one("SELECT revision, memo FROM teaching_dynamicvoucher WHERE id=%s",
                         (r2.db_id(entry["id"]),))
            self.voucher_runtime[index] = {
                "index": index, "book_key": book_key,
                "book_id": fixture["books"][book_key],
                "voucher_id": entry["id"], "number": entry["number"],
                "rev": row["revision"], "memo": row["memo"],
                "variant": 0, "seq": 0,
            }
        self.attempt_runtime = {}
        for index in range(max(LEVELS)):
            attempt_id = p3["autosave_attempts"][index]
            row = db.one("SELECT revision FROM practice_practiceattempt WHERE id=%s", (attempt_id,))
            self.attempt_runtime[index] = {
                "index": index, "attempt_id": attempt_id,
                "rev": row["revision"], "seq": 0, "memo": None,
            }
        self.submit_pool = list(p3["submit_attempts"])
        self.submit_cursor = 0
        self.submit_lock = threading.Lock()
        self.submitted = []

    def pop_submit(self):
        with self.submit_lock:
            if self.submit_cursor >= len(self.submit_pool):
                return None
            value = self.submit_pool[self.submit_cursor]
            self.submit_cursor += 1
            return value

    def client(self, role):
        return RoleClient(self, role)


class RoleClient:
    """Role cookie/CSRF view over one persistent connection per virtual user."""

    def __init__(self, vu, role):
        self.vu = vu
        self.role = role

    def request(self, method, path, *, form=None, json_body=None, headers=None):
        merged = dict(headers or {})
        merged["Cookie"] = self.vu.ctx.cookies[self.role]
        token = self.vu.ctx.csrf.get(self.role)
        if token and method not in ("GET", "HEAD"):
            merged["X-CSRFToken"] = token
        return self.vu.connection().request(method, path, form=form, json_body=json_body,
                                            headers=merged)


class VirtualUser:
    def __init__(self, index, ctx):
        self.i = index
        self.ctx = ctx
        self._connection = None
        self._clients = {}

    def connection(self):
        if self._connection is None:
            self._connection = KeepAliveClient(self.ctx.port, "")
        return self._connection

    def client(self, role):
        client = self._clients.get(role)
        if client is None:
            client = RoleClient(self, role)
            self._clients[role] = client
        return client

    def close(self):
        if self._connection is not None:
            self._connection.close()

    # ---------------------------------------------------------- operations
    def op_voucher_save(self):
        st = self.ctx.voucher_runtime[self.i]
        variant = (st["seq"] % 2) + 1
        memo = f"P3-保存-{self.i}-{st['seq']}"
        body = r2.update_body(self.ctx.fixture, st["rev"], st["number"], memo,
                              ready=False, variant=variant)
        response = self.client("teacher").request(
            "PATCH", f"/api/books/{st['book_id']}/vouchers/{st['voucher_id']}/", json_body=body)
        outcome = outcome_of(response.status, (200,))
        error = None
        if outcome == "ok":
            st["rev"] += 1
            st["seq"] += 1
            st["memo"] = memo
            st["variant"] = variant
        else:
            error = error_text(response)
        return record("voucher_save", response.status, response.elapsed, outcome, error=error)

    def op_autosave(self):
        st = self.ctx.attempt_runtime[self.i]
        memo = f"P3-自动-{self.i}-{st['seq']}"
        started = time.monotonic()
        response = self.client("practice").request(
            "POST", f"/practice/{st['attempt_id']}/autosave/",
            form=autosave_form(st["rev"], memo))
        http_s = response.elapsed
        http_requests = 1
        if response.status == 202:
            data = response.json() or {}
            ticket = data.get("ticket")
            if not ticket:
                return record("autosave", response.status, http_s, "other", http_s=http_s,
                              error={"code": "missing_ticket"})
            delay = 0.05
            deadline = time.monotonic() + 30
            saved = False
            while time.monotonic() < deadline:
                time.sleep(delay)
                delay = min(1.0, delay * 1.5)
                poll = self.client("practice").request(
                    "POST", f"/practice/{st['attempt_id']}/autosave/status/",
                    form={"ticket": ticket})
                http_requests += 1
                if poll.status == 200 and (poll.json() or {}).get("status") == "saved":
                    saved = True
                    break
                if poll.status == 409:
                    break
            e2e_s = time.monotonic() - started
            if saved:
                st["rev"] += 1
                st["seq"] += 1
                st["memo"] = memo
                return record("autosave", 202, http_s, "ok", http_s=http_s, e2e_s=e2e_s,
                              http_requests=http_requests)
            return record("autosave", 409, http_s, "conflict", http_s=http_s, e2e_s=e2e_s,
                          http_requests=http_requests, error={"code": "autosave_not_confirmed"})
        outcome = outcome_of(response.status, (200,))
        return record("autosave", response.status, http_s, outcome, http_s=http_s,
                      error=error_text(response) if outcome != "ok" else None)

    def op_submit_grade(self):
        attempt_id = self.ctx.pop_submit()
        if attempt_id is None:
            return None
        started = time.monotonic()
        response = self.client("practice").request(
            "POST", f"/practice/{attempt_id}/edit/",
            form=submit_form(attempt_id, f"P3提交{attempt_id}"))
        http_s = response.elapsed
        http_requests = 1
        if response.status == 202:
            text = response.body.decode("utf-8", "replace")
            match = re.search(r'data-ticket="([^"]+)"', text)
            ticket = match.group(1) if match else None
            if not ticket:
                return record("submit_grade", 202, http_s, "other", http_s=http_s,
                              error={"code": "missing_ticket"})
            delay = 0.05
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                time.sleep(delay)
                delay = min(1.0, delay * 1.5)
                poll = self.client("practice").request(
                    "POST", "/commands/receipt/", form={"ticket": ticket})
                http_requests += 1
                data = poll.json() or {}
                if poll.status == 200 and data.get("status") == "saved":
                    e2e_s = time.monotonic() - started
                    with self.ctx.submit_lock:
                        self.ctx.submitted.append(attempt_id)
                    return record("submit_grade", 202, http_s, "ok", http_s=http_s, e2e_s=e2e_s,
                                  http_requests=http_requests)
                if poll.status == 409:
                    e2e_s = time.monotonic() - started
                    return record("submit_grade", 409, http_s, "conflict", http_s=http_s,
                                  e2e_s=e2e_s, http_requests=http_requests,
                                  error={"code": data.get("status"), "body": str(data.get("message"))[:160]})
            e2e_s = time.monotonic() - started
            return record("submit_grade", 202, http_s, "other", http_s=http_s, e2e_s=e2e_s,
                          http_requests=http_requests, error={"code": "receipt_timeout"})
        outcome = outcome_of(response.status, (200, 302))
        return record("submit_grade", response.status, http_s, outcome, http_s=http_s,
                      error=error_text(response) if outcome != "ok" else None)

    def op_task_query(self):
        response = self.client("student").request("GET", f"/tasks/{self.ctx.task_a}/")
        outcome = outcome_of(response.status, (200,))
        return record("task_query", response.status, response.elapsed, outcome,
                      error=error_text(response) if outcome != "ok" else None)

    def op_books_list(self):
        response = self.client("teacher").request("GET", "/api/books/")
        outcome = outcome_of(response.status, (200,))
        return record("books_list", response.status, response.elapsed, outcome,
                      error=error_text(response) if outcome != "ok" else None)

    def op_login(self):
        client = r2.Client(self.ctx.port)
        started = time.monotonic()
        client.request("GET", "/login/", timeout=60)
        token = client.cookie("csrftoken")
        response = client.request("POST", "/login/", form={
            "username": "r2_student_b", "password": self.ctx.password,
            "csrfmiddlewaretoken": token, "role": "",
        }, timeout=60)
        elapsed = time.monotonic() - started
        ok = bool(client.cookie("sessionid")) and response.status in (200, 302)
        if ok:
            return record("login", response.status, elapsed, "ok", http_requests=2)
        outcome = "http_error" if response.status == 0 or response.status >= 500 else "other"
        return record("login", response.status, elapsed, outcome, http_requests=2,
                      error=error_text(response))

    def op_by_name(self, name):
        return {
            "task_query": self.op_task_query,
            "books_list": self.op_books_list,
            "voucher_save": self.op_voucher_save,
            "autosave": self.op_autosave,
            "submit_grade": self.op_submit_grade,
            "login": self.op_login,
        }[name]()


MIXED_CHOICES = (
    ("task_query", 20), ("books_list", 10), ("voucher_save", 25),
    ("autosave", 25), ("submit_grade", 20),
)


def mixed_op(rng):
    roll = rng.randrange(100)
    cumulative = 0
    for name, weight in MIXED_CHOICES:
        cumulative += weight
        if roll < cumulative:
            return name
    return MIXED_CHOICES[-1][0]


# ------------------------------------------------------------------ run / aggregation
def run_load(ctx, workload, concurrency, ops_total, seed):
    barrier = threading.Barrier(concurrency + 1)
    results = []
    results_lock = threading.Lock()

    def worker(index, count):
        vu = VirtualUser(index, ctx)
        rng = random.Random(seed * 1000 + index)
        local = []
        try:
            barrier.wait(timeout=180)
            for _ in range(count):
                if workload == "mixed":
                    item = vu.op_by_name(mixed_op(rng))
                else:
                    item = vu.op_by_name(workload)
                if item is None:
                    continue
                item["vu"] = index
                local.append(item)
        except Exception as exc:
            local.append({"op": workload, "vu": index, "status": 0, "outcome": "http_error",
                          "latency_ms": 0.0, "http_ms": 0.0, "e2e_ms": None, "http_requests": 0,
                          "error": {"code": "client_exception", "body": repr(exc)[:160]}})
        finally:
            vu.close()
            with results_lock:
                results.extend(local)

    counts = [ops_total // concurrency + (1 if index < ops_total % concurrency else 0)
              for index in range(concurrency)]
    threads = [threading.Thread(target=worker, args=(index, counts[index]), daemon=True)
               for index in range(concurrency)]
    for thread in threads:
        thread.start()
    barrier.wait(timeout=300)
    started = time.monotonic()
    for thread in threads:
        thread.join()
    wall = time.monotonic() - started
    return results, wall


def percentile(sorted_values, p):
    if not sorted_values:
        return None
    rank = max(0, min(len(sorted_values) - 1, math.ceil(p / 100.0 * len(sorted_values)) - 1))
    return sorted_values[rank]


def latency_stats(values):
    if not values:
        return {"count": 0}
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "avg_ms": round(sum(ordered) / len(ordered), 1),
        "p50_ms": round(percentile(ordered, 50), 1),
        "p95_ms": round(percentile(ordered, 95), 1),
        "p99_ms": round(percentile(ordered, 99), 1),
        "max_ms": round(ordered[-1], 1),
    }


def aggregate(records, wall):
    total = len(records)
    ok = sum(1 for r in records if r["outcome"] == "ok")
    conflict = sum(1 for r in records if r["outcome"] == "conflict")
    http_error = sum(1 for r in records if r["outcome"] == "http_error")
    other = total - ok - conflict - http_error
    http_requests = sum(r.get("http_requests", 1) for r in records)
    latencies = [r["latency_ms"] for r in records]
    summary = {
        "ops": total,
        "ok": ok,
        "conflict": conflict,
        "http_error": http_error,
        "other_error": other,
        "success_rate": round(ok / total, 4) if total else 0.0,
        "conflict_rate": round(conflict / total, 4) if total else 0.0,
        "http_error_rate": round(http_error / total, 4) if total else 0.0,
        "http_requests": http_requests,
        "wall_s": round(wall, 3),
        "throughput_ops_s": round(total / wall, 2) if wall > 0 else None,
        "success_ops_s": round(ok / wall, 2) if wall > 0 else None,
        "http_requests_s": round(http_requests / wall, 2) if wall > 0 else None,
        "latency": latency_stats(latencies),
        "http_latency": latency_stats([r["http_ms"] for r in records]),
        "e2e_latency": latency_stats([r["e2e_ms"] for r in records if r["e2e_ms"] is not None]),
    }
    errors = [r for r in records if r["outcome"] != "ok"][:8]
    if errors:
        summary["error_samples"] = errors
    ops = sorted({r["op"] for r in records})
    if len(ops) > 1:
        summary["by_op"] = {
            name: aggregate([r for r in records if r["op"] == name], wall)
            for name in ops
        }
    return summary


# ------------------------------------------------------------------ consistency
def final_consistency(ctx):
    db = ctx.db
    checks = {}
    voucher_mismatches = []
    for index, st in ctx.voucher_runtime.items():
        row = db.one("SELECT revision, memo FROM teaching_dynamicvoucher WHERE id=%s",
                     (r2.db_id(st["voucher_id"]),))
        lines = r2.actual_lines(db, st["voucher_id"])
        expected = r2.expected_lines(ctx.fixture, st["variant"])
        if row is None or row["revision"] != st["rev"] or row["memo"] != st["memo"] or lines != expected:
            voucher_mismatches.append({
                "index": index, "expected": {"revision": st["rev"], "memo": st["memo"],
                                             "variant": st["variant"]},
                "db": row, "lines_match": lines == expected, "lines": lines[:4],
            })
    checks["vouchers_200_exact"] = not voucher_mismatches
    if voucher_mismatches:
        checks["voucher_mismatches"] = voucher_mismatches[:5]

    attempt_mismatches = []
    for index, st in ctx.attempt_runtime.items():
        row = db.one("SELECT revision, vouchers, completed_at FROM practice_practiceattempt WHERE id=%s",
                     (st["attempt_id"],))
        vouchers = row["vouchers"] if isinstance(row["vouchers"], dict) else json.loads(row["vouchers"])
        memo = (vouchers.get("A01-01") or {}).get("memo")
        if row["revision"] != st["rev"] or (st["memo"] is not None and memo != st["memo"]) \
                or row["completed_at"] is not None:
            attempt_mismatches.append({"index": index, "expected": {"revision": st["rev"], "memo": st["memo"]},
                                       "db": {"revision": row["revision"], "memo": memo,
                                              "completed_at": str(row["completed_at"])}})
    checks["autosave_200_exact"] = not attempt_mismatches
    if attempt_mismatches:
        checks["attempt_mismatches"] = attempt_mismatches[:5]

    submitted = list(ctx.submitted)
    completed = db.scalar("SELECT COUNT(*) FROM practice_practiceattempt WHERE completed_at IS NOT NULL")
    scored = db.scalar("SELECT COUNT(*) FROM practice_practiceattempt "
                       "WHERE completed_at IS NOT NULL AND score IS NOT NULL")
    receipts = db.scalar("SELECT COUNT(*) FROM teaching_commandreceipt")
    duplicate_receipts = db.scalar(
        "SELECT COUNT(*) - COUNT(DISTINCT command_id) FROM teaching_commandreceipt")
    rejected = db.scalar("SELECT COUNT(*) FROM teaching_rejectedmessage")
    checks["submitted_count_matches"] = (completed == len(submitted) and scored == len(submitted))
    checks["receipts_match_submits"] = receipts == len(submitted)
    checks["no_duplicate_receipts"] = duplicate_receipts == 0
    checks["no_rejected_messages"] = rejected == 0
    details = {
        "submitted_ops": len(submitted), "completed_attempts": completed,
        "scored_attempts": scored, "command_receipts": receipts,
        "duplicate_receipts": duplicate_receipts, "rejected_messages": rejected,
        "voucher_slots": len(ctx.voucher_runtime), "autosave_slots": len(ctx.attempt_runtime),
        "submit_pool_used": ctx.submit_cursor,
    }
    return {"passed": all(checks.values()), "checks": checks, "details": details}


# ------------------------------------------------------------------ topology runner
def ops_for(workload, concurrency, smoke):
    if smoke:
        return max(concurrency, 20)
    if workload == "login":
        return max(concurrency, 20)
    return max(concurrency, 100)


def warmup(ctx):
    vu = VirtualUser(max(LEVELS) - 1, ctx)
    try:
        for _ in range(2):
            vu.op_task_query()
            vu.op_books_list()
        vu.op_voucher_save()
        vu.op_autosave()
        vu.op_submit_grade()
    finally:
        vu.close()


def run_topology(topology, evidence_root, levels, smoke, report):
    evidence = evidence_root / topology
    evidence.mkdir(parents=True, exist_ok=True)
    stack = r2.Stack(evidence)
    report_topology = {"topology": topology, "token": stack.token, "runs": [],
                       "started_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    report["topologies"][topology] = report_topology
    consumer_proc = None
    consumer_stop = None
    monitor = None
    db = None
    try:
        stack.start_mysql()
        report_topology["mysql_port"] = stack.mysql_port
        fixture = stack.migrate_and_seed()
        p3_path = evidence / "p3-fixture.json"
        with (evidence / "p3-seed.log").open("wb") as log:
            seeded = subprocess.run(
                [str(r2.PYTHON), str(r2.BASE / "tools" / "r2_p3_seed.py"),
                 str(evidence / "fixture.json"), str(p3_path)],
                cwd=r2.BASE, env=stack.base_env, stdout=log, stderr=subprocess.STDOUT, timeout=900)
        if seeded.returncode != 0:
            raise RuntimeError("p3 seed failed")
        p3 = json.loads(p3_path.read_text(encoding="utf-8"))
        stack.start_kafka()
        report_topology["kafka_port"] = stack.kafka_port
        time.sleep(3)
        kafka_env = {
            "ACCOUNTING_DRAFT_KAFKA": "1",
            "ACCOUNTING_KAFKA_SERVERS": f"127.0.0.1:{stack.kafka_port}",
            "ACCOUNTING_KAFKA_NAMESPACE": stack.db_name,
        }
        consumer_proc, consumer_stop = start_consumer(stack, evidence, kafka_env)
        stack.backends[stack.backend1] = stack.start_backend(stack.backend1, kafka_env)
        if topology == "dual":
            stack.backends[stack.backend2] = stack.start_backend(stack.backend2, kafka_env)
            start_nginx_prod(stack, evidence)
            target_port = stack.nginx_port
        else:
            target_port = stack.backend1
        report_topology["ports"] = {
            "backend1": stack.backend1, "backend2": stack.backend2 if topology == "dual" else None,
            "nginx": stack.nginx_port if topology == "dual" else None, "target": target_port,
        }
        db = stack.admin_db()
        topics = [f"accounting.{stack.db_name}.practice.draft.v1",
                  f"accounting.{stack.db_name}.teaching.task.v1"]
        practice_topic = topics[0]
        targets = {}
        ports = [stack.backend1] + ([stack.backend2] if topology == "dual" else [])
        for port in ports:
            text = (evidence / f"waitress-{port}.log").read_text(encoding="utf-8", errors="replace")
            pids = re.findall(r"pid=(\d+)", text)
            if pids:
                targets[int(pids[-1])] = f"waitress_{port}"
            targets[stack.backends[port].pid] = f"waitress_{port}_launcher"

        def add_tree(pid, label):
            children = child_processes(pid)
            if children:
                targets[pid] = label + "_launcher"
                for child_pid, _name in children:
                    targets[child_pid] = label
            else:
                targets[pid] = label

        add_tree(stack.mysql_proc.pid, "mysqld")
        add_tree(stack.kafka_proc.pid, "kafka")
        add_tree(consumer_proc.pid, "consumer")
        if topology == "dual":
            pid_file = stack.nginx_root / "logs" / "nginx.pid"
            if pid_file.exists():
                master = int(pid_file.read_text().strip())
                targets[master] = "nginx_master"
                for pid, _name in child_processes(master):
                    targets[pid] = "nginx_worker"
        report_topology["process_targets"] = {label: pid for pid, label in targets.items()}

        ctx = Context(stack, fixture, p3, target_port, db, topology)
        monitor = Monitor(stack, stack.admin_db(), topics)
        monitor.set_targets(targets)
        monitor.start()
        warmup(ctx)

        for concurrency in levels:
            for workload in WORKLOADS:
                ops_total = ops_for(workload, concurrency, smoke)
                before_status = db_status_snapshot(db)
                offsets_before = {topic: kafka_offsets(stack.kafka_port, topic) for topic in topics}
                started_epoch = time.time()
                results, wall = run_load(ctx, workload, concurrency, ops_total,
                                         seed=concurrency * 10 + WORKLOADS.index(workload))
                finished_epoch = time.time()
                # Wait for any queued Kafka work to drain before closing the run window.
                drain_started = time.monotonic()
                drain_deadline = drain_started + 60
                final_offsets = None
                while time.monotonic() < drain_deadline:
                    final_offsets = {topic: kafka_offsets(stack.kafka_port, topic) for topic in topics}
                    practice = final_offsets[practice_topic]
                    if practice["high"] == 0 or practice["committed"] == practice["high"]:
                        break
                    time.sleep(0.2)
                drain_s = time.monotonic() - drain_started
                after_status = db_status_snapshot(db)
                time.sleep(0.55)
                window = window_summary(monitor.samples, started_epoch, time.time())
                summary = aggregate(results, wall)
                summary.update({
                    "concurrency": concurrency, "ops_total": ops_total,
                    "db_status_delta": status_delta(before_status, after_status),
                    "resources": window,
                    "kafka_offsets_before": offsets_before,
                    "kafka_offsets_after": final_offsets,
                    "kafka_drain_s": round(drain_s, 3),
                })
                report_topology["runs"].append({"workload": workload, **summary})
                print(f"[{topology}] {workload:12s} c={concurrency:3d} ops={ops_total:4d} "
                      f"ok={summary['ok']} conflict={summary['conflict']} "
                      f"http_err={summary['http_error']} wall={summary['wall_s']}s "
                      f"tput={summary['throughput_ops_s']}/s "
                      f"p95={summary['latency'].get('p95_ms')}ms", flush=True)
                (evidence_root / "capacity.json").write_text(
                    json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

        # final consistency and kafka drain
        drain_started = time.monotonic()
        while time.monotonic() < drain_started + 60:
            offsets = kafka_offsets(stack.kafka_port, practice_topic)
            if offsets["high"] == 0 or offsets["committed"] == offsets["high"]:
                break
            time.sleep(0.2)
        report_topology["final_kafka_offsets"] = {
            topic: kafka_offsets(stack.kafka_port, topic) for topic in topics}
        report_topology["consistency"] = final_consistency(ctx)
        report_topology["monitor_errors"] = monitor.errors[:10]
        report_topology["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        return report_topology
    finally:
        if monitor is not None:
            monitor.stop()
        stop_consumer(consumer_proc, consumer_stop)
        if db is not None:
            try:
                db.close()
            except Exception:
                pass
        stack.stop_all()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("evidence")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--levels", default="")
    parser.add_argument("--topologies", default="single,dual")
    args = parser.parse_args()
    evidence_root = Path(args.evidence)
    evidence_root.mkdir(parents=True, exist_ok=True)
    levels = [int(item) for item in args.levels.split(",") if item] if args.levels else LEVELS
    if args.smoke and not args.levels:
        levels = [10]
    report = {
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "smoke": args.smoke, "levels": levels,
        "workloads": WORKLOADS, "topologies": {},
    }
    for topology in [t for t in args.topologies.split(",") if t]:
        run_topology(topology, evidence_root, levels, args.smoke, report)
    report["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    (evidence_root / "capacity.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print("DONE", evidence_root / "capacity.json", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
