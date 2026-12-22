"""DATA-08-R2-NGINX isolated verification: real MySQL + two Waitress + Nginx + Kafka.

Usage:
    python tools/r2_nginx_verify.py <evidence-dir>

The script never touches production data or services. It creates a fresh
MySQL data directory, a fresh Kafka KRaft data directory, two Waitress
backends and an Nginx reverse proxy under .local-state/r2-nginx-<token>/.
"""
import http.cookiejar
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pymysql

BASE = Path(__file__).resolve().parents[1]
PYTHON = BASE / ".venv" / "Scripts" / "python.exe"
if not PYTHON.is_file():
    PYTHON = Path(r"E:\software\kuaiji\accounting-training-platform\.venv\Scripts\python.exe")
MYSQL_HOME = Path(r"D:\mysql-8.0.23-winx64")
JAVA = Path.home() / ".jdks" / "openjdk-17.0.2" / "bin" / "java.exe"
KAFKA_LIBS = BASE / ".local-state" / "kafka" / "kafka_2.13-4.1.2" / "libs"
NGINX_HOME = BASE / ".local-state" / "nginx" / "nginx-1.26.2"


def free_port(start, end):
    for port in range(start, end):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("no free port")


def wait_port(port, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def port_open(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


class Response:
    def __init__(self, status, headers, body, elapsed):
        self.status = status
        self.headers = headers
        self.body = body
        self.elapsed = elapsed

    def json(self):
        try:
            return json.loads(self.body.decode("utf-8"))
        except Exception:
            return None

    def text(self, limit=400):
        return self.body[:limit].decode("utf-8", errors="replace")

    def summary(self):
        data = self.json()
        return {
            "status": self.status, "elapsed_s": round(self.elapsed, 3),
            "error_code": (data or {}).get("error", {}).get("code") if isinstance(data, dict) else None,
            "body": self.text(240),
        }


class Client:
    def __init__(self, port):
        self.port = port
        self.base = f"http://127.0.0.1:{port}"
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar),
            urllib.request.ProxyHandler({}),
        )

    def cookie(self, name):
        for cookie in self.jar:
            if cookie.name == name:
                return cookie.value
        return None

    def request(self, method, path, *, form=None, json_body=None, headers=None, timeout=40):
        data = None
        hdrs = dict(headers or {})
        if form is not None:
            data = urllib.parse.urlencode(form, doseq=True).encode()
            hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")
        elif json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode()
            hdrs.setdefault("Content-Type", "application/json")
        token = self.cookie("csrftoken")
        if token and method not in ("GET", "HEAD"):
            hdrs.setdefault("X-CSRFToken", token)
        req = urllib.request.Request(self.base + path, data=data, headers=hdrs, method=method)
        started = time.monotonic()
        try:
            with self.opener.open(req, timeout=timeout) as response:
                return Response(response.status, dict(response.headers), response.read(),
                                time.monotonic() - started)
        except urllib.error.HTTPError as error:
            return Response(error.code, dict(error.headers), error.read(), time.monotonic() - started)
        except Exception as error:
            return Response(0, {}, repr(error).encode(), time.monotonic() - started)


def login(port, username, password):
    client = Client(port)
    client.request("GET", "/login/")
    token = client.cookie("csrftoken")
    client.request("POST", "/login/", form={
        "username": username, "password": password, "csrfmiddlewaretoken": token, "role": "",
    })
    if not client.cookie("sessionid"):
        raise RuntimeError(f"login failed for {username} via {port}")
    return client


class Database:
    def __init__(self, port, database, user="root", password=""):
        self.connection = pymysql.connect(
            host="127.0.0.1", port=port, user=user, password=password, database=database,
            autocommit=True, charset="utf8mb4", connect_timeout=5,
        )

    def rows(self, sql, params=None):
        with self.connection.cursor(pymysql.cursors.DictCursor) as cursor:
            if params:
                cursor.execute(sql, params)
            else:
                cursor.execute(sql)
            return cursor.fetchall()

    def one(self, sql, params=None):
        rows = self.rows(sql, params)
        return rows[0] if rows else None

    def scalar(self, sql, params=None):
        row = self.one(sql, params)
        return next(iter(row.values())) if row else None

    def close(self):
        self.connection.close()


class Stack:
    def __init__(self, evidence_dir):
        self.evidence = Path(evidence_dir)
        self.evidence.mkdir(parents=True, exist_ok=True)
        token = uuid4().hex[:10]
        self.token = token
        self.state = BASE / ".local-state" / ("r2-nginx-" + token)
        self.state.mkdir(parents=True)
        self.db_name = "r2_" + token
        self.db_password = uuid4().hex
        self.secret = uuid4().hex
        self.mysql_port = free_port(28900, 28980)
        self.kafka_port = free_port(29000, 29080)
        self.kafka_ctrl = free_port(29100, 29180)
        self.backend1 = free_port(18601, 18660)
        self.backend2 = free_port(18661, 18720)
        self.nginx_port = free_port(18721, 18780)
        self.mysql_proc = None
        self.kafka_proc = None
        self.nginx_proc = None
        self.backends = {}
        self.logs = {}
        self.base_env = {k: v for k, v in os.environ.items() if not k.startswith("ACCOUNTING_")}
        self.base_env.update({
            "DJANGO_SETTINGS_MODULE": "platform_config.settings_mysql",
            "ACCOUNTING_MYSQL_HOST": "127.0.0.1",
            "ACCOUNTING_MYSQL_PORT": str(self.mysql_port),
            "ACCOUNTING_MYSQL_DATABASE": self.db_name,
            "ACCOUNTING_MYSQL_USER": "r2_app",
            "ACCOUNTING_MYSQL_PASSWORD": self.db_password,
            "ACCOUNTING_DRAFT_KAFKA": "0",
            "ACCOUNTING_SECRET_KEY": self.secret,
            "ACCOUNTING_DB_CONN_MAX_AGE": "0",
            "PYTHONUNBUFFERED": "1",
            "PYTHONPATH": str(BASE),
        })

    # ------------------------------------------------------------ MySQL
    def start_mysql(self):
        data_dir = self.state / "mysql-data"
        cmd = [
            str(MYSQL_HOME / "bin" / "mysqld.exe"), "--no-defaults",
            "--basedir=" + str(MYSQL_HOME), "--datadir=" + str(data_dir),
            "--default-authentication-plugin=mysql_native_password",
        ]
        with (self.evidence / "mysql-init.log").open("wb") as log:
            subprocess.run(cmd + ["--initialize-insecure", "--console"], stdout=log,
                           stderr=subprocess.STDOUT, check=True, timeout=120)
        log = (self.evidence / "mysql.log").open("wb")
        self.mysql_proc = subprocess.Popen(
            cmd + ["--bind-address=127.0.0.1", f"--port={self.mysql_port}", "--mysqlx=OFF",
                   "--skip-log-bin", "--console"],
            stdout=log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if not wait_port(self.mysql_port, 60):
            raise RuntimeError("isolated MySQL did not start")
        admin = pymysql.connect(host="127.0.0.1", port=self.mysql_port, user="root",
                                password="", autocommit=True, connect_timeout=5)
        with admin.cursor() as cursor:
            cursor.execute(f"CREATE DATABASE `{self.db_name}`")
            cursor.execute("CREATE USER 'r2_app'@'127.0.0.1' IDENTIFIED BY %s", (self.db_password,))
            cursor.execute(f"GRANT ALL ON `{self.db_name}`.* TO 'r2_app'@'127.0.0.1'")
            cursor.execute(f"GRANT ALL ON `test_{self.db_name}`.* TO 'r2_app'@'127.0.0.1'")
            cursor.execute("SET GLOBAL innodb_lock_wait_timeout=50")
        admin.close()

    def admin_db(self):
        return Database(self.mysql_port, self.db_name)

    def run_manage(self, args, log_name, env_extra=None, timeout=240):
        env = dict(self.base_env)
        env.update(env_extra or {})
        with (self.evidence / log_name).open("wb") as log:
            result = subprocess.run([str(PYTHON), "manage.py", *args], cwd=BASE, env=env,
                                    stdout=log, stderr=subprocess.STDOUT, timeout=timeout)
        return result.returncode

    def migrate_and_seed(self):
        code = self.run_manage(["migrate", "--noinput", "--verbosity", "1"], "migrate.log")
        if code != 0:
            raise RuntimeError("migrate failed")
        fixture = self.evidence / "fixture.json"
        with (self.evidence / "seed.log").open("wb") as log:
            result = subprocess.run([str(PYTHON), str(BASE / "tools" / "r2_seed.py"), str(fixture)],
                                    cwd=BASE, env=self.base_env, stdout=log, stderr=subprocess.STDOUT,
                                    timeout=180)
        if result.returncode != 0:
            raise RuntimeError("seed failed")
        return json.loads(fixture.read_text(encoding="utf-8"))

    # ------------------------------------------------------------ Kafka
    def start_kafka(self):
        data_dir = self.state / "kafka-data"
        conf = self.state / "kafka.properties"
        conf.write_text(f"""process.roles=broker,controller
node.id=1
controller.quorum.bootstrap.servers=127.0.0.1:{self.kafka_ctrl}
listeners=PLAINTEXT://127.0.0.1:{self.kafka_port},CONTROLLER://127.0.0.1:{self.kafka_ctrl}
advertised.listeners=PLAINTEXT://127.0.0.1:{self.kafka_port}
controller.listener.names=CONTROLLER
inter.broker.listener.name=PLAINTEXT
listener.security.protocol.map=CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT
log.dirs={data_dir.as_posix()}
num.partitions=1
offsets.topic.replication.factor=1
transaction.state.log.replication.factor=1
transaction.state.log.min.isr=1
group.initial.rebalance.delay.ms=0
auto.create.topics.enable=false
""", encoding="ascii")
        format_result = subprocess.run([
            str(JAVA), "-cp", str(KAFKA_LIBS / "*"), "kafka.tools.StorageTool",
            "format", "--standalone", "--cluster-id", "r2-cluster-0001",
            "--config", str(conf), "--ignore-formatted",
        ], capture_output=True, text=True, timeout=120)
        if format_result.returncode != 0:
            raise RuntimeError("kafka format failed: " + format_result.stderr[-500:])
        log = (self.evidence / "kafka.log").open("wb")
        self.kafka_proc = subprocess.Popen([
            str(JAVA), "-Xms256m", "-Xmx768m",
            "-Dlog4j2.configurationFile=" + str(BASE / "tools" / "kafka-supervised-log4j2.properties"),
            "-cp", str(KAFKA_LIBS / "*"), "kafka.Kafka", str(conf),
        ], cwd=BASE, stdout=log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW)
        if not wait_port(self.kafka_port, 90):
            raise RuntimeError("isolated Kafka did not start")

    def stop_kafka(self):
        if self.kafka_proc and self.kafka_proc.poll() is None:
            self.kafka_proc.terminate()
            try:
                self.kafka_proc.wait(30)
            except subprocess.TimeoutExpired:
                self.kafka_proc.kill()

    # ------------------------------------------------------------ Waitress
    def start_backend(self, port, extra_env=None):
        env = dict(self.base_env)
        env.update(extra_env or {})
        log = (self.evidence / f"waitress-{port}.log").open("ab")
        proc = subprocess.Popen(
            [str(PYTHON), str(BASE / "tools" / "r2_waitress.py"), "--port", str(port), "--threads", "4"],
            cwd=BASE, env=env, stdout=log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if not wait_port(port, 60):
            raise RuntimeError(f"waitress {port} did not start")
        return proc

    def stop_backend(self, port):
        proc = self.backends.get(port)
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(15)
            except subprocess.TimeoutExpired:
                proc.kill()

    # ------------------------------------------------------------ Nginx
    def start_nginx(self):
        root = self.state / "nginx"
        for sub in ("conf", "logs", "temp/client_body", "temp/proxy", "temp/fastcgi",
                    "temp/uwsgi", "temp/scgi"):
            (root / sub).mkdir(parents=True, exist_ok=True)
        shutil.copy(NGINX_HOME / "conf" / "mime.types", root / "conf" / "mime.types")
        conf = f"""worker_processes 1;
error_log logs/error.log warn;
pid logs/nginx.pid;
events {{ worker_connections 1024; }}
http {{
    include mime.types;
    default_type application/octet-stream;
    log_format main '$remote_addr - $remote_user [$time_local] "$request" $status $body_bytes_sent '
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
        server 127.0.0.1:{self.backend1} max_fails=1 fail_timeout=5s;
        server 127.0.0.1:{self.backend2} max_fails=1 fail_timeout=5s;
    }}
    server {{
        listen 127.0.0.1:{self.nginx_port};
        server_name 127.0.0.1;
        location / {{
            proxy_pass http://accounting_v030_backend;
            proxy_http_version 1.1;
            # Same directive as deploy/linux/nginx-campus.conf.example:
            # non_idempotent is deliberately absent.
            proxy_next_upstream error timeout;
            proxy_set_header Host $http_host;
            proxy_set_header X-Forwarded-Proto $scheme;
            proxy_set_header X-Forwarded-For "";
            proxy_set_header Connection "";
        }}
    }}
}}
"""
        (root / "conf" / "nginx.conf").write_text(conf, encoding="ascii")
        (self.evidence / "nginx.conf").write_text(conf, encoding="ascii")
        self.nginx_root = root
        test = subprocess.run([str(NGINX_HOME / "nginx.exe"), "-p", str(root) + "\\",
                               "-c", "conf/nginx.conf", "-t"], capture_output=True, text=True, timeout=30)
        if test.returncode != 0:
            raise RuntimeError("nginx config test failed: " + (test.stderr or test.stdout))
        self.nginx_proc = subprocess.Popen(
            [str(NGINX_HOME / "nginx.exe"), "-p", str(root) + "\\", "-c", "conf/nginx.conf"],
            cwd=NGINX_HOME, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if not wait_port(self.nginx_port, 30):
            raise RuntimeError("nginx did not start")

    def stop_nginx(self):
        if getattr(self, "nginx_root", None) and port_open(self.nginx_port):
            subprocess.run([str(NGINX_HOME / "nginx.exe"), "-p", str(self.nginx_root) + "\\",
                            "-c", "conf/nginx.conf", "-s", "quit"], timeout=30, capture_output=True)

    def stop_all(self):
        for port in list(self.backends):
            self.stop_backend(port)
        self.stop_nginx()
        self.stop_kafka()
        if self.mysql_proc and self.mysql_proc.poll() is None:
            admin = None
            try:
                admin = pymysql.connect(host="127.0.0.1", port=self.mysql_port, user="root",
                                        password="", autocommit=True, connect_timeout=3)
                with admin.cursor() as cursor:
                    cursor.execute("SHUTDOWN")
            except Exception:
                pass
            finally:
                if admin:
                    admin.close()
            try:
                self.mysql_proc.wait(45)
            except subprocess.TimeoutExpired:
                self.mysql_proc.kill()


# ---------------------------------------------------------------- payloads
def voucher_payload(fixture, number, memo, *, ready=True, variant=0):
    debit, credit = fixture["source"]["debit_account"], fixture["source"]["credit_account"]
    if variant == 0:
        lines = [
            {"account": debit, "debit": "0.10"}, {"account": debit, "debit": "0.20"},
            {"account": credit, "credit": "0.01"}, {"account": credit, "credit": "0.29"},
        ]
    elif variant == 1:
        lines = [
            {"account": debit, "debit": "0.11"}, {"account": debit, "debit": "0.19"},
            {"account": credit, "credit": "0.02"}, {"account": credit, "credit": "0.28"},
        ]
    else:
        lines = [
            {"account": debit, "debit": "0.12"}, {"account": debit, "debit": "0.18"},
            {"account": credit, "credit": "0.03"}, {"account": credit, "credit": "0.27"},
        ]
    return {
        "number": number, "date": "2026-12-10", "business_id": fixture["source"]["business_id"],
        "memo": memo, "document_ids": [fixture["source"]["document_id"]],
        "lines": lines, "ready": ready,
    }


def create_body(fixture, key, number, memo, *, ready=True, variant=0):
    return {"request_key": str(key), **voucher_payload(fixture, number, memo, ready=ready, variant=variant)}


def update_body(fixture, expected_revision, number, memo, *, ready=True, variant=0):
    return {"expected_revision": expected_revision, "replay": False,
            **voucher_payload(fixture, number, memo, ready=ready, variant=variant)}


def db_id(value):
    """Django stores UUIDField as 32 hex chars without hyphens on MySQL."""
    return str(value).replace("-", "")


def voucher_lines(db, voucher_id):
    return db.rows(
        "SELECT position, account_code, debit, credit FROM teaching_dynamicvoucherline "
        "WHERE voucher_id=%s ORDER BY position", (db_id(voucher_id),),
    )


def expected_lines(fixture, variant=0):
    body = voucher_payload(fixture, "X", "X", variant=variant)
    return [(index + 1, line["account"], line.get("debit"), line.get("credit"))
            for index, line in enumerate(body["lines"])]


def actual_lines(db, voucher_id):
    rows = voucher_lines(db, voucher_id)
    return [(row["position"], row["account_code"],
             format(row["debit"], ".2f") if row["debit"] is not None else None,
             format(row["credit"], ".2f") if row["credit"] is not None else None) for row in rows]


def parallel(*functions):
    barrier = Barrier(len(functions))

    def run(fn):
        try:
            barrier.wait(10)
            return fn()
        finally:
            pass

    with ThreadPoolExecutor(max_workers=len(functions)) as pool:
        futures = [pool.submit(run, fn) for fn in functions]
        return [future.result(timeout=60) for future in futures]


def capture_lock_waits(db, duration=1.0):
    """Collect deterministic lock-wait samples while a request is blocked."""
    samples = []
    own_thread = db.scalar("SELECT CONNECTION_ID()")
    deadline = time.monotonic() + duration
    while time.monotonic() < deadline:
        waits = db.rows("""
            SELECT w.requesting_engine_transaction_id AS waiter_trx,
                   w.blocking_engine_transaction_id AS blocker_trx,
                   rl.lock_type AS waiter_lock_type,
                   rl.lock_mode AS waiter_lock_mode,
                   rl.lock_status AS waiter_lock_status,
                   rl.object_name AS waiter_object,
                   rl.lock_data AS waiter_lock_data,
                   bl.lock_type AS blocker_lock_type,
                   bl.lock_mode AS blocker_lock_mode,
                   bl.lock_status AS blocker_lock_status,
                   bl.object_name AS blocker_object,
                   bl.lock_data AS blocker_lock_data
            FROM performance_schema.data_lock_waits w
            JOIN performance_schema.data_locks rl
              ON rl.ENGINE_LOCK_ID = w.requesting_engine_lock_id
            JOIN performance_schema.data_locks bl
              ON bl.ENGINE_LOCK_ID = w.blocking_engine_lock_id
            LIMIT 20
        """)
        trx_rows = db.rows("""
            SELECT trx_id, trx_state, trx_mysql_thread_id, trx_query,
                   trx_wait_started, trx_rows_locked, trx_rows_modified
            FROM information_schema.innodb_trx
            LIMIT 50
        """)
        waiting_trx = [row for row in trx_rows
                       if str(row.get("trx_state") or "").upper() == "LOCK WAIT"]
        processlist = db.rows("""
            SELECT ID, USER, DB, COMMAND, TIME, STATE, LEFT(INFO, 300) AS info
            FROM information_schema.processlist
            LIMIT 100
        """)
        waiting_processlist = [
            row for row in processlist
            if str(row.get("ID")) != str(own_thread)
            and str(row.get("COMMAND") or "") != "Sleep"
            and str(row.get("USER") or "") not in ("event_scheduler", "system user")
            and "lock" in str(row.get("STATE") or "").lower()
        ]
        if waits or waiting_trx or waiting_processlist:
            samples.append({
                "data_lock_waits": [{k: str(v) for k, v in row.items()} for row in waits],
                "innodb_trx_lock_wait": [{k: str(v) for k, v in row.items()} for row in waiting_trx],
                "processlist_waiting": [{k: str(v) for k, v in row.items()} for row in waiting_processlist],
            })
        time.sleep(0.05)
    return samples


class Runner:
    def __init__(self, stack, fixture):
        self.stack = stack
        self.fixture = fixture
        self.db = stack.admin_db()
        self.results = []
        self.password = fixture["password"]
        self.teacher = fixture["users"]["r2_teacher"]
        self.book1 = fixture["books"]["teacher1"]
        self.book2 = fixture["books"]["teacher2"]
        self.book3 = fixture["books"]["teacher3"]

    def client(self, backend, user="r2_teacher"):
        return login(backend, user, self.password)

    def current_revision(self, voucher_id):
        return self.db.scalar("SELECT revision FROM teaching_dynamicvoucher WHERE id=%s", (db_id(voucher_id),))

    def run(self, number, name, function):
        print(f"[scenario {number}] {name}", flush=True)
        started = time.monotonic()
        record = {"id": number, "name": name}
        try:
            detail = function()
            record.update(detail)
            record["passed"] = bool(detail.get("passed"))
        except Exception as error:
            import traceback
            record.update({"passed": False, "error": repr(error),
                           "traceback": traceback.format_exc()})
        record["elapsed_s"] = round(time.monotonic() - started, 3)
        self.results.append(record)
        print(f"  -> passed={record['passed']} elapsed={record['elapsed_s']}s", flush=True)
        return record

    # 1. 同一账套并发修改（不同凭证）
    def scenario1(self):
        fx = self.fixture
        v1, v2 = fx["vouchers"]["v1"]["id"], fx["vouchers"]["v2"]["id"]
        r1, r2 = self.current_revision(v1), self.current_revision(v2)
        c1, c2 = self.client(self.stack.backend1), self.client(self.stack.backend2)
        a, b = parallel(
            lambda: c1.request("PATCH", f"/api/books/{self.book1}/vouchers/{v1}/",
                               json_body=update_body(fx, r1, "DZ-001", "S1-并发A", variant=1)),
            lambda: c2.request("PATCH", f"/api/books/{self.book1}/vouchers/{v2}/",
                               json_body=update_body(fx, r2, "DZ-002", "S1-并发B", variant=2)),
        )
        db1 = self.db.one("SELECT memo, revision FROM teaching_dynamicvoucher WHERE id=%s", (db_id(v1),))
        db2 = self.db.one("SELECT memo, revision FROM teaching_dynamicvoucher WHERE id=%s", (db_id(v2),))
        lines1, lines2 = actual_lines(self.db, v1), actual_lines(self.db, v2)
        passed = (a.status == 200 and b.status == 200
                  and db1["memo"] == "S1-并发A" and db1["revision"] == r1 + 1
                  and db2["memo"] == "S1-并发B" and db2["revision"] == r2 + 1
                  and lines1 == expected_lines(fx, 1) and lines2 == expected_lines(fx, 2))
        return {"passed": passed, "requests": [a.summary(), b.summary()],
                "db_final": {"v1": db1, "v2": db2, "v1_lines": lines1, "v2_lines": lines2}}

    # 2. 同一凭证并发保存
    def scenario2(self):
        fx = self.fixture
        v3 = fx["vouchers"]["v3"]["id"]
        rev = self.current_revision(v3)
        c1, c2 = self.client(self.stack.backend1), self.client(self.stack.backend2)
        a, b = parallel(
            lambda: c1.request("PATCH", f"/api/books/{self.book1}/vouchers/{v3}/",
                               json_body=update_body(fx, rev, "DZ-003", "S2-甲", variant=1)),
            lambda: c2.request("PATCH", f"/api/books/{self.book1}/vouchers/{v3}/",
                               json_body=update_body(fx, rev, "DZ-003", "S2-乙", variant=2)),
        )
        winner = a if a.status == 200 else b
        loser = b if a.status == 200 else a
        winner_variant = 1 if a.status == 200 else 2
        stored = self.db.one("SELECT memo, revision FROM teaching_dynamicvoucher WHERE id=%s", (db_id(v3),))
        lines = actual_lines(self.db, v3)
        loser_code = (loser.json() or {}).get("error", {}).get("code")
        passed = (sorted([a.status, b.status]) == [200, 409] and loser_code == "voucher_conflict"
                  and stored["memo"] == ("S2-甲" if winner_variant == 1 else "S2-乙")
                  and stored["revision"] == rev + 1 and lines == expected_lines(fx, winner_variant))
        return {"passed": passed, "requests": [a.summary(), b.summary()],
                "winner": winner_variant, "db_final": {**stored, "lines": lines}}

    # 3. 同一实训重复提交
    def scenario3(self):
        fx = self.fixture
        task_id = fx["tasks"]["student_a"]
        task = self.db.one("SELECT revision, status FROM teaching_task WHERE id=%s", (task_id,))
        c1 = self.client(self.stack.backend1, "r2_student_a")
        c2 = self.client(self.stack.backend2, "r2_student_a")
        key1, key2 = uuid4(), uuid4()
        a, b = parallel(
            lambda: c1.request("POST", f"/tasks/{task_id}/submit/", form={
                "request_key": str(key1), "revision": task["revision"],
                "csrfmiddlewaretoken": c1.cookie("csrftoken")}),
            lambda: c2.request("POST", f"/tasks/{task_id}/submit/", form={
                "request_key": str(key2), "revision": task["revision"],
                "csrfmiddlewaretoken": c2.cookie("csrftoken")}),
        )
        after = self.db.one("SELECT revision, status FROM teaching_task WHERE id=%s", (task_id,))
        submissions = self.db.scalar("SELECT COUNT(*) FROM teaching_dynamicsubmission WHERE task_id=%s", (task_id,))
        events = self.db.scalar("SELECT COUNT(*) FROM teaching_taskevent WHERE task_id=%s", (task_id,))
        passed = (after["status"] == "submitted" and after["revision"] == task["revision"] + 1
                  and submissions == 1 and events == 1
                  and all(r.status in (200, 302) for r in (a, b)))
        return {"passed": passed, "requests": [a.summary(), b.summary()],
                "db_final": {"task_before": task, "task_after": after,
                             "submissions": submissions, "events": events}}

    # 4. 评分与凭证修改并发
    def scenario4(self):
        fx = self.fixture
        task_id = fx["tasks"]["student_b"]
        book_b = fx["books"]["student_b"]
        voucher_b = fx["vouchers"]["student_b"]["id"]
        task = self.db.one("SELECT revision, status FROM teaching_task WHERE id=%s", (task_id,))
        rev = self.current_revision(voucher_b)
        marker = self.stack.grade_marker
        marker.unlink(missing_ok=True)
        self.stack.grade_control.write_text("1", encoding="utf-8")
        submitter = self.client(self.stack.backend2, "r2_student_b")
        editor = self.client(self.stack.backend1, "r2_student_b")
        submit_result = {}

        def do_submit():
            submit_result["response"] = submitter.request("POST", f"/tasks/{task_id}/submit/", form={
                "request_key": str(uuid4()), "revision": task["revision"],
                "csrfmiddlewaretoken": submitter.cookie("csrftoken")}, timeout=60)

        submit_thread = threading.Thread(target=do_submit)
        submit_thread.start()
        self.addCleanup = None
        deadline = time.monotonic() + 15
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        marker_seen = marker.exists()
        edit_result = {}
        wait_samples = []
        if marker_seen:
            edit_thread = threading.Thread(target=lambda: edit_result.update(response=editor.request(
                "PATCH", f"/api/student/books/{book_b}/vouchers/{voucher_b}/",
                json_body=update_body(fx, rev, "JZ-B1", "S4-并发修改", variant=1), timeout=60)))
            edit_thread.start()
            wait_samples = capture_lock_waits(self.db, 0.8)
            edit_thread.join(timeout=30)
            submit_thread.join(timeout=60)
        else:
            submit_thread.join(timeout=60)
        self.stack.grade_control.unlink(missing_ok=True)
        edit = edit_result.get("response")
        stored = self.db.one("SELECT memo, revision FROM teaching_dynamicvoucher WHERE id=%s", (db_id(voucher_b),))
        submission = self.db.one(
            "SELECT snapshot, score FROM teaching_dynamicsubmission WHERE task_id=%s ORDER BY id LIMIT 1",
            (task_id,))
        snapshot_memo = None
        if submission:
            snapshot = submission["snapshot"] if isinstance(submission["snapshot"], dict) else json.loads(submission["snapshot"])
            snapshot_memo = snapshot["vouchers"][0]["memo"] if snapshot.get("vouchers") else None
        code = (edit.json() or {}).get("error", {}).get("code") if edit else None
        passed = (marker_seen and edit is not None and edit.status == 409 and code == "task_locked"
                  and stored["memo"] != "S4-并发修改" and stored["revision"] == rev
                  and snapshot_memo == stored["memo"])
        return {"passed": passed, "marker_seen": marker_seen,
                "submit": submit_result.get("response").summary() if submit_result.get("response") else None,
                "edit": edit.summary() if edit else None,
                "lock_waits": wait_samples[:4],
                "db_final": {"voucher": stored, "submission_snapshot_memo": snapshot_memo,
                             "submission_score": submission["score"] if submission else None}}

    # 5. 删除与修改并发
    def scenario5(self):
        fx = self.fixture
        voucher = fx["vouchers"]["draft2"]["id"]
        rev = self.current_revision(voucher)
        request_key = self.db.scalar("SELECT request_key FROM teaching_dynamicvoucher WHERE id=%s", (db_id(voucher),))
        c1, c2 = self.client(self.stack.backend1), self.client(self.stack.backend2)
        discard, update = parallel(
            lambda: c1.request("POST", f"/api/books/{self.book1}/vouchers/{voucher}/discard/",
                               json_body={"expected_revision": rev}),
            lambda: c2.request("PATCH", f"/api/books/{self.book1}/vouchers/{voucher}/",
                               json_body=update_body(fx, rev, "DZ-006", "S5-并发修改", ready=False, variant=1)),
        )
        exists = self.db.one("SELECT memo, revision FROM teaching_dynamicvoucher WHERE id=%s", (db_id(voucher),))
        tombstone = self.db.scalar(
            "SELECT COUNT(*) FROM teaching_discardedvoucherrequest WHERE book_id=%s AND request_key=%s",
            (db_id(self.book1), db_id(request_key)))
        lines = self.db.scalar("SELECT COUNT(*) FROM teaching_dynamicvoucherline WHERE voucher_id=%s", (db_id(voucher),))
        discard_ok = discard.status == 200
        update_ok = update.status == 200
        if discard_ok and not update_ok:
            consistent = exists is None and tombstone == 1 and lines == 0
        elif update_ok and not discard_ok:
            consistent = (exists is not None and exists["memo"] == "S5-并发修改"
                          and exists["revision"] == rev + 1 and tombstone == 0 and lines == 4)
        else:
            consistent = False
        passed = discard_ok != update_ok and consistent
        return {"passed": passed, "requests": [discard.summary(), update.summary()],
                "db_final": {"voucher": exists, "tombstone": tombstone, "line_count": lines}}

    # 6. 不同账套并行操作
    def scenario6(self):
        fx = self.fixture
        v1 = fx["vouchers"]["v_parallel"]["id"]
        v2 = fx["vouchers"]["v_b2"]["id"]
        r1, r2 = self.current_revision(v1), self.current_revision(v2)
        locker = pymysql.connect(host="127.0.0.1", port=self.stack.mysql_port, user="root",
                                 password="", database=self.stack.db_name, autocommit=False)
        try:
            with locker.cursor() as cursor:
                cursor.execute("SELECT id FROM teaching_accountingbook WHERE id=%s FOR UPDATE", (db_id(self.book1),))
            c1, c2 = self.client(self.stack.backend1), self.client(self.stack.backend2)
            holder = {}
            thread = threading.Thread(target=lambda: holder.update(response=c1.request(
                "PATCH", f"/api/books/{self.book1}/vouchers/{v1}/",
                json_body=update_body(fx, r1, "DZ-004", "S6-账套一", variant=1), timeout=60)))
            thread.start()
            time.sleep(0.5)
            other = c2.request("PATCH", f"/api/books/{self.book2}/vouchers/{v2}/",
                               json_body=update_body(fx, r2, "DZ-201", "S6-账套二", variant=2), timeout=30)
            waits = capture_lock_waits(self.db, 0.4)
            still_blocked = thread.is_alive()
            locker.rollback()
            thread.join(timeout=30)
        finally:
            locker.close()
        first = holder.get("response")
        db1 = self.db.one("SELECT memo, revision FROM teaching_dynamicvoucher WHERE id=%s", (db_id(v1),))
        db2 = self.db.one("SELECT memo, revision FROM teaching_dynamicvoucher WHERE id=%s", (db_id(v2),))
        passed = (still_blocked and other.status == 200 and other.elapsed < 2.0
                  and first is not None and first.status == 200
                  and db1["memo"] == "S6-账套一" and db2["memo"] == "S6-账套二"
                  and db1["revision"] == r1 + 1 and db2["revision"] == r2 + 1)
        return {"passed": passed, "blocked_backend": first.summary() if first else None,
                "other_book": other.summary(), "still_blocked_while_other_ran": still_blocked,
                "lock_waits": waits[:3], "db_final": {"book1_voucher": db1, "book2_voucher": db2}}

    # 7. 自动保存乱序与旧版本覆盖
    def scenario7(self):
        fx = self.fixture
        draft = fx["vouchers"]["draft"]["id"]
        rev = self.current_revision(draft)
        c1, c2 = self.client(self.stack.backend1), self.client(self.stack.backend2)
        first = c1.request("PATCH", f"/api/books/{self.book1}/vouchers/{draft}/",
                           json_body=update_body(fx, rev, "DZ-005", "S7-新版本", ready=False, variant=1))
        stale = c2.request("PATCH", f"/api/books/{self.book1}/vouchers/{draft}/",
                           json_body=update_body(fx, rev, "DZ-005", "S7-旧版本", ready=False, variant=2))
        newer, older = parallel(
            lambda: c1.request("PATCH", f"/api/books/{self.book1}/vouchers/{draft}/",
                               json_body=update_body(fx, rev + 1, "DZ-005", "S7-最新", ready=False, variant=2)),
            lambda: c2.request("PATCH", f"/api/books/{self.book1}/vouchers/{draft}/",
                               json_body=update_body(fx, rev, "DZ-005", "S7-更旧", ready=False, variant=1)),
        )
        stored = self.db.one("SELECT memo, revision FROM teaching_dynamicvoucher WHERE id=%s", (db_id(draft),))
        lines = actual_lines(self.db, draft)
        attempt = fx["practice"]["attempt_autosave"]
        practice = self.client(self.stack.backend1, "r2_practice")
        data1 = {"revision": 0, "A01-01-memo": "S7-练习新",
                 "A01-01-debit_account": "1002", "A01-01-debit_amount": "100.00",
                 "A01-01-credit_account": "4001", "A01-01-credit_amount": "100.00"}
        future = practice.request("POST", f"/practice/{attempt}/autosave/", form={**data1, "revision": 1})
        saved = practice.request("POST", f"/practice/{attempt}/autosave/", form=data1)
        old = practice.request("POST", f"/practice/{attempt}/autosave/",
                               form={**data1, "revision": 0, "A01-01-memo": "S7-练习旧"})
        attempt_row = self.db.one("SELECT revision, vouchers FROM practice_practiceattempt WHERE id=%s", (attempt,))
        vouchers = attempt_row["vouchers"] if isinstance(attempt_row["vouchers"], dict) else json.loads(attempt_row["vouchers"])
        passed = (first.status == 200 and stale.status == 409
                  and sorted([newer.status, older.status]) == [200, 409]
                  and stored["memo"] == "S7-最新" and stored["revision"] == rev + 2
                  and lines == expected_lines(fx, 2)
                  and future.status == 409 and saved.status == 200 and old.status == 409
                  and attempt_row["revision"] == 1 and vouchers["A01-01"]["memo"] == "S7-练习新")
        return {"passed": passed,
                "dynamic_requests": [first.summary(), stale.summary(), newer.summary(), older.summary()],
                "practice_requests": [future.summary(), saved.summary(), old.summary()],
                "db_final": {"voucher": stored, "voucher_lines": lines,
                             "practice": {"revision": attempt_row["revision"],
                                          "memo": vouchers["A01-01"]["memo"]}}}

    # 8. 锁等待超时
    def scenario8(self):
        fx = self.fixture
        voucher = fx["vouchers"]["v_parallel"]["id"]
        rev = self.current_revision(voucher)
        timeout_before = self.db.scalar("SELECT @@global.innodb_lock_wait_timeout")
        with self.db.connection.cursor() as cursor:
            cursor.execute("SET GLOBAL innodb_lock_wait_timeout=1")
        timeout_during = self.db.scalar("SELECT @@global.innodb_lock_wait_timeout")
        timeout_restored = None
        locker = pymysql.connect(host="127.0.0.1", port=self.stack.mysql_port, user="root",
                                 password="", database=self.stack.db_name, autocommit=False)
        try:
            with locker.cursor() as cursor:
                cursor.execute("SELECT id FROM teaching_accountingbook WHERE id=%s FOR UPDATE", (db_id(self.book1),))
            client = self.client(self.stack.backend1)
            holder = {}
            thread = threading.Thread(target=lambda: holder.update(response=client.request(
                "PATCH", f"/api/books/{self.book1}/vouchers/{voucher}/",
                json_body=update_body(fx, rev, "DZ-004", "S8-不应写入", variant=2), timeout=30)))
            thread.start()
            # Keep sampling for the whole lifetime of the blocked request: with a
            # 1s lock-wait timeout the wait window can start after request setup.
            waits = []
            sample_iterations = 0
            sampling_started = time.monotonic()
            deadline = sampling_started + 5.0
            while thread.is_alive() and time.monotonic() < deadline:
                waits.extend(capture_lock_waits(self.db, 0.15))
                sample_iterations += 1
                if waits:
                    break
            sampling_window = round(time.monotonic() - sampling_started, 3)
            thread.join(timeout=30)
            locker.rollback()
        finally:
            locker.close()
            with self.db.connection.cursor() as cursor:
                cursor.execute("SET GLOBAL innodb_lock_wait_timeout=%s", (timeout_before,))
            timeout_restored = self.db.scalar("SELECT @@global.innodb_lock_wait_timeout")
        response = holder.get("response")
        stored = self.db.one("SELECT memo, revision FROM teaching_dynamicvoucher WHERE id=%s", (db_id(voucher),))
        code = (response.json() or {}).get("error", {}).get("code") if response else None
        passed = (response is not None and response.status == 503 and code == "voucher_busy"
                  and stored["revision"] == rev and stored["memo"] != "S8-不应写入"
                  and bool(waits) and timeout_during == 1)
        return {"passed": passed, "request": response.summary() if response else None,
                "lock_wait_timeout_s": {"before": timeout_before, "during": timeout_during,
                                        "restored": timeout_restored},
                "lock_waits": waits[:3],
                "lock_wait_sampling": {"iterations": sample_iterations,
                                       "window_s": sampling_window, "samples": len(waits)},
                "db_final": stored}

    # 9. 数据库死锁及事务回滚
    def scenario9(self):
        fx = self.fixture
        voucher = fx["vouchers"]["deadlock"]["id"]
        rev = self.current_revision(voucher)
        locker = pymysql.connect(host="127.0.0.1", port=self.stack.mysql_port, user="root",
                                 password="", database=self.stack.db_name, autocommit=False)
        external = {"error": None, "locks": 0}
        with locker.cursor() as cursor:
            cursor.execute("SELECT id FROM teaching_dynamicvoucher WHERE book_id=%s FOR UPDATE", (db_id(self.book1),))
            external["locks"] = len(cursor.fetchall())
        client = self.client(self.stack.backend1)
        holder = {}

        def external_finish():
            try:
                with locker.cursor() as cursor:
                    cursor.execute("SELECT id FROM teaching_accountingbook WHERE id=%s FOR UPDATE", (db_id(self.book1),))
                locker.commit()
            except Exception as error:
                external["error"] = repr(error)
                try:
                    locker.rollback()
                except Exception:
                    pass

        thread_ext = threading.Thread(target=external_finish)
        thread_app = threading.Thread(target=lambda: holder.update(response=client.request(
            "PATCH", f"/api/books/{self.book1}/vouchers/{voucher}/",
            json_body=update_body(fx, rev, "DZ-059", "S9-死锁后重试", variant=1), timeout=60)))
        thread_app.start()
        time.sleep(0.4)
        thread_ext.start()
        thread_app.join(timeout=60)
        thread_ext.join(timeout=60)
        try:
            locker.close()
        except Exception:
            pass
        response = holder.get("response")
        stored = self.db.one("SELECT memo, revision FROM teaching_dynamicvoucher WHERE id=%s", (db_id(voucher),))
        lines = actual_lines(self.db, voucher)
        status_row = self.db.one("SHOW ENGINE INNODB STATUS")
        deadlock_text = status_row["Status"] if status_row else ""
        deadlock_section = ""
        if deadlock_text:
            index = deadlock_text.find("LATEST DETECTED DEADLOCK")
            if index >= 0:
                deadlock_section = deadlock_text[index:index + 3500]
        passed = (bool(deadlock_section) and response is not None and response.status == 200
                  and stored["memo"] == "S9-死锁后重试" and stored["revision"] == rev + 1
                  and lines == expected_lines(fx, 1))
        return {"passed": passed, "external_locked_rows": external["locks"],
                "external_result": external["error"] or "committed",
                "request": response.summary() if response else None,
                "deadlock_recorded": bool(deadlock_section),
                "deadlock_section": deadlock_section[:1800],
                "db_final": {**stored, "lines": lines}}

    # 10. Web 进程异常退出后的锁释放
    def scenario10(self):
        fx = self.fixture
        voucher = fx["vouchers"]["v_hold"]["id"]
        rev = self.current_revision(voucher)
        marker = self.stack.hold_marker
        marker.unlink(missing_ok=True)
        holder = {}
        thread = threading.Thread(target=lambda: holder.update(response=Client(self.stack.backend2).request(
            "GET", f"/__r2_hold__/book/{self.book3}/", timeout=60)), daemon=True)
        thread.start()
        deadline = time.monotonic() + 20
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        if not marker.exists():
            raise RuntimeError("hold endpoint did not acquire lock")
        info = json.loads(marker.read_text(encoding="utf-8"))
        probe = pymysql.connect(host="127.0.0.1", port=self.stack.mysql_port, user="root",
                                password="", database=self.stack.db_name, autocommit=True)
        before_locked = False
        with probe.cursor() as cursor:
            cursor.execute("SET SESSION innodb_lock_wait_timeout=1")
            try:
                cursor.execute("SELECT id FROM teaching_accountingbook WHERE id=%s FOR UPDATE NOWAIT", (db_id(self.book3),))
            except Exception:
                before_locked = True
        locks_before = self.db.scalar(
            "SELECT COUNT(*) FROM performance_schema.data_locks WHERE OBJECT_NAME='teaching_accountingbook'")
        process = self.stack.backends.get(self.stack.backend2)
        killed_pid = info["pid"]
        if process and process.poll() is None:
            process.kill()
            process.wait(15)
        time.sleep(0.8)
        after_locked = False
        with probe.cursor() as cursor:
            try:
                cursor.execute("SELECT id FROM teaching_accountingbook WHERE id=%s FOR UPDATE NOWAIT", (db_id(self.book3),))
                after_locked = False
            except Exception:
                after_locked = True
        probe.close()
        locks_after = self.db.scalar(
            "SELECT COUNT(*) FROM performance_schema.data_locks WHERE OBJECT_NAME='teaching_accountingbook'")
        client = self.client(self.stack.backend1)
        response = client.request("PATCH", f"/api/books/{self.book3}/vouchers/{voucher}/",
                                  json_body=update_body(fx, rev, "DZ-101", "S10-进程退出后", variant=1), timeout=30)
        stored = self.db.one("SELECT memo, revision FROM teaching_dynamicvoucher WHERE id=%s", (db_id(voucher),))
        passed = (before_locked and not after_locked and response.status == 200
                  and stored["memo"] == "S10-进程退出后" and stored["revision"] == rev + 1)
        # Restart the second backend for later scenarios.
        self.stack.backends[self.stack.backend2] = self.stack.start_backend(
            self.stack.backend2, self.stack.hook_env)
        return {"passed": passed, "killed_pid": killed_pid,
                "marker": info, "lock_visible_before_kill": before_locked,
                "lock_available_after_kill": not after_locked,
                "data_locks_before": locks_before, "data_locks_after": locks_after,
                "request": response.summary(), "db_final": stored}

    # 11. Kafka 重复消费
    def scenario11(self):
        fx = self.fixture
        env = dict(self.stack.base_env)
        env.update({
            "ACCOUNTING_DRAFT_KAFKA": "1",
            "ACCOUNTING_KAFKA_SERVERS": f"127.0.0.1:{self.stack.kafka_port}",
            "ACCOUNTING_KAFKA_NAMESPACE": self.stack.db_name,
        })
        stop_file = self.stack.state / "consumer.stop"
        ready_file = self.stack.state / "consumer.ready"
        stop_file.unlink(missing_ok=True)
        ready_file.unlink(missing_ok=True)
        log = (self.stack.evidence / "consumer.log").open("wb")
        consumer = subprocess.Popen(
            [str(PYTHON), "manage.py", "kafka_consumer", "--stop-file", str(stop_file),
             "--ready-file", str(ready_file)],
            cwd=BASE, env=env, stdout=log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline = time.monotonic() + 90
            while not ready_file.exists() and time.monotonic() < deadline:
                if consumer.poll() is not None:
                    raise RuntimeError("kafka consumer exited early")
                time.sleep(0.2)
            if not ready_file.exists():
                raise RuntimeError("kafka consumer not ready")
            from confluent_kafka import Producer
            from confluent_kafka.admin import AdminClient
            attempt = fx["practice"]["attempt_kafka"]
            command = str(uuid4())
            codes = fx["practice"]["source_codes"]
            vouchers = {}
            for code in codes:
                vouchers[code] = {
                    "memo": "S11-Kafka重复消费" if code == codes[0] else "",
                    "debit_account": "", "debit_amount": None,
                    "credit_account": "", "credit_amount": None,
                }
            event = {"schema": 2, "command": command, "actor": fx["users"]["r2_kafka"],
                     "kind": "practice", "pk": attempt, "action": "save",
                     "data": {"revision": 0, "vouchers": vouchers}}
            topic = f"accounting.{self.stack.db_name}.practice.draft.v1"
            producer = Producer({"bootstrap.servers": f"127.0.0.1:{self.stack.kafka_port}",
                                 "acks": "all", "enable.idempotence": True})
            payload = json.dumps(event, ensure_ascii=False, sort_keys=True,
                                 separators=(",", ":")).encode()
            for _ in range(2):
                producer.produce(topic, key=str(attempt).encode(), value=payload)
            remaining = producer.flush(15)
            if remaining:
                raise RuntimeError(f"kafka produce not flushed: {remaining}")
            deadline = time.monotonic() + 30
            row = None
            while time.monotonic() < deadline:
                row = self.db.one("SELECT revision, vouchers FROM practice_practiceattempt WHERE id=%s", (attempt,))
                if row and row["revision"] == 1:
                    break
                time.sleep(0.2)
            time.sleep(1.0)
            row = self.db.one("SELECT revision, vouchers FROM practice_practiceattempt WHERE id=%s", (attempt,))
            stored = row["vouchers"] if isinstance(row["vouchers"], dict) else json.loads(row["vouchers"])
            receipts = self.db.scalar(
                "SELECT COUNT(*) FROM teaching_commandreceipt WHERE command_id=%s", (db_id(command),))
            rejected = self.db.scalar("SELECT COUNT(*) FROM teaching_rejectedmessage")
            admin = AdminClient({"bootstrap.servers": f"127.0.0.1:{self.stack.kafka_port}"})
            from confluent_kafka import Consumer, TopicPartition
            probe = Consumer({"bootstrap.servers": f"127.0.0.1:{self.stack.kafka_port}",
                              "group.id": topic + ".writer", "enable.auto.commit": False})
            committed = None
            high = None
            offset_value = None
            try:
                parts = [TopicPartition(topic, 0)]
                committed = probe.committed(parts, timeout=10)
                high = probe.get_watermark_offsets(TopicPartition(topic, 0), timeout=10)[1]
                offset_value = committed[0].offset if committed else None
            finally:
                probe.close()
            passed = (row["revision"] == 1 and stored[codes[0]]["memo"] == "S11-Kafka重复消费"
                      and receipts == 1 and rejected == 0 and offset_value == 2 and high == 2)
            return {"passed": passed, "event": event, "duplicate_deliveries": 2,
                    "db_final": {"attempt_revision": row["revision"], "memo": stored[codes[0]]["memo"],
                                 "command_receipts": receipts, "rejected_messages": rejected,
                                 "committed_offset": offset_value, "high_watermark": high}}
        finally:
            stop_file.touch()
            try:
                consumer.wait(20)
            except subprocess.TimeoutExpired:
                consumer.kill()

    # 12. Nginx 故障切换期间的重复请求与数据一致性
    def scenario12(self):
        fx = self.fixture
        nginx = self.stack.nginx_port
        client = login(nginx, "r2_teacher", self.password)
        key1 = uuid4()
        body1 = create_body(fx, key1, "NX-001", "S12-顺序重试", variant=1)
        first = client.request("POST", f"/api/books/{self.book1}/vouchers/", json_body=body1)
        second = client.request("POST", f"/api/books/{self.book1}/vouchers/", json_body=body1)
        count1 = self.db.scalar(
            "SELECT COUNT(*) FROM teaching_dynamicvoucher WHERE book_id=%s AND number=%s",
            (db_id(self.book1), "NX-001"))
        lines1 = self.db.scalar(
            "SELECT COUNT(*) FROM teaching_dynamicvoucherline l JOIN teaching_dynamicvoucher v "
            "ON v.id=l.voucher_id WHERE v.book_id=%s AND v.number=%s", (db_id(self.book1), "NX-001"))
        # Concurrent duplicate create through nginx.
        c1, c2 = login(nginx, "r2_teacher", self.password), login(nginx, "r2_teacher", self.password)
        key2 = uuid4()
        body2 = create_body(fx, key2, "NX-002", "S12-并发重试", variant=2)
        a, b = parallel(
            lambda: c1.request("POST", f"/api/books/{self.book1}/vouchers/", json_body=body2),
            lambda: c2.request("POST", f"/api/books/{self.book1}/vouchers/", json_body=body2),
        )
        count2 = self.db.scalar(
            "SELECT COUNT(*) FROM teaching_dynamicvoucher WHERE book_id=%s AND number=%s",
            (db_id(self.book1), "NX-002"))
        # Mid-flight response loss: backend2 commits then exits before responding.
        self.stack.drop_marker.unlink(missing_ok=True)
        self.stack.drop_control.write_text("1", encoding="utf-8")
        dropped = None
        attempts = []
        for index in range(6):
            key = uuid4()
            number = f"NX-10{index}"
            body = create_body(fx, key, number, f"S12-响应丢失{index}", variant=0)
            response = client.request(
                "POST", f"/api/books/{self.book1}/vouchers/", json_body=body, timeout=30)
            attempts.append({"number": number, "key": str(key), **response.summary()})
            if self.stack.drop_marker.exists():
                dropped = {"number": number, "key": str(key), "body": body,
                           "response": response.summary()}
                break
        self.stack.drop_control.unlink(missing_ok=True)
        access_log = (self.stack.nginx_root / "logs" / "access.log").read_text(
            encoding="utf-8", errors="replace")
        if dropped:
            marker = json.loads(self.stack.drop_marker.read_text(encoding="utf-8"))
            dropped_key = json.loads(marker["body"])["request_key"]
            dropped["marker"] = marker
            dropped["committed_before_drop"] = self.db.scalar(
                "SELECT COUNT(*) FROM teaching_dynamicvoucher WHERE book_id=%s AND request_key=%s",
                (db_id(self.book1), db_id(dropped_key)))
            failed_lines = [line for line in access_log.splitlines()
                            if '"POST /api/books/' in line and " 502 " in line]
            dropped["nginx_502_log"] = failed_lines[-1] if failed_lines else None
            dropped["nginx_retried_to_second_upstream"] = bool(
                failed_lines and "," in failed_lines[-1].split("up=", 1)[-1].split()[0])
            # While backend2 is still down, retry the same request through nginx.
            time.sleep(1.0)
            retry = login(nginx, "r2_teacher", self.password).request(
                "POST", f"/api/books/{self.book1}/vouchers/", json_body=dropped["body"], timeout=30)
            dropped["retry"] = retry.summary()
            dropped["retry_replayed"] = bool((retry.json() or {}).get("replayed"))
            dropped["row_count_after_retry"] = self.db.scalar(
                "SELECT COUNT(*) FROM teaching_dynamicvoucher WHERE book_id=%s AND request_key=%s",
                (db_id(self.book1), db_id(dropped_key)))
            dropped["lines_after_retry"] = self.db.scalar(
                "SELECT COUNT(*) FROM teaching_dynamicvoucherline l JOIN teaching_dynamicvoucher v "
                "ON v.id=l.voucher_id WHERE v.request_key=%s", (db_id(dropped_key),))
        else:
            retry = None
        # New request while backend2 is still down (failover to backend1).
        key4 = uuid4()
        body4 = create_body(fx, key4, "NX-200", "S12-故障切换后", variant=0)
        failover = login(nginx, "r2_teacher", self.password).request(
            "POST", f"/api/books/{self.book1}/vouchers/", json_body=body4, timeout=30)
        failover_repeat = login(nginx, "r2_teacher", self.password).request(
            "POST", f"/api/books/{self.book1}/vouchers/", json_body=body4, timeout=30)
        count4 = self.db.scalar(
            "SELECT COUNT(*) FROM teaching_dynamicvoucher WHERE book_id=%s AND number=%s",
            (db_id(self.book1), "NX-200"))
        if dropped:
            # Restart backend2 cleanly for the remaining checks.
            self.stack.backends[self.stack.backend2] = self.stack.start_backend(
                self.stack.backend2, self.stack.hook_env)
        access_log = (self.stack.nginx_root / "logs" / "access.log").read_text(
            encoding="utf-8", errors="replace")
        (self.stack.evidence / "nginx-access.log").write_text(access_log, encoding="utf-8")
        passed = (
            first.status == 201 and second.status == 200
            and bool((second.json() or {}).get("replayed")) and count1 == 1 and lines1 == 4
            and sorted([a.status, b.status]) == [200, 201] and count2 == 1
            and dropped is not None and dropped["committed_before_drop"] == 1
            and dropped.get("nginx_retried_to_second_upstream") is False
            and dropped.get("retry", {}).get("status") == 200 and dropped.get("retry_replayed")
            and dropped.get("row_count_after_retry") == 1 and dropped.get("lines_after_retry") == 4
            and failover.status in (200, 201) and failover_repeat.status == 200
            and bool((failover_repeat.json() or {}).get("replayed")) and count4 == 1
        )
        return {"passed": passed,
                "sequential_duplicate": {"first": first.summary(), "second": second.summary(),
                                         "rows": count1, "lines": lines1},
                "concurrent_duplicate": {"requests": [a.summary(), b.summary()], "rows": count2},
                "midflight_drop": dropped,
                "midflight_attempts": attempts,
                "failover_duplicate": {"first": failover.summary(), "repeat": failover_repeat.summary(),
                                       "rows": count4},
                "nginx_access_log_tail": access_log.splitlines()[-12:]}


def main():
    evidence_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else (
        BASE.parent.parent / "DATA-evidence" / "DATA-08-R2-NGINX" / "run-manual")
    stack = Stack(evidence_dir)
    report = {"token": stack.token, "ports": {}, "started_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    try:
        stack.start_mysql()
        report["mysql_port"] = stack.mysql_port
        fixture = stack.migrate_and_seed()
        stack.hook_env = {
            "R2_HOLD_MARKER": str(stack.evidence / "hold.marker"),
            "R2_GRADE_CONTROL": str(stack.evidence / "grade.flag"),
            "R2_GRADE_MARKER": str(stack.evidence / "grade.marker"),
            "R2_GRADE_DELAY": "1.5",
            "R2_DROP_CONTROL": str(stack.evidence / "drop.flag"),
            "R2_DROP_MARKER": str(stack.evidence / "drop.marker"),
        }
        stack.hold_marker = Path(stack.hook_env["R2_HOLD_MARKER"])
        stack.grade_control = Path(stack.hook_env["R2_GRADE_CONTROL"])
        stack.grade_marker = Path(stack.hook_env["R2_GRADE_MARKER"])
        stack.drop_control = Path(stack.hook_env["R2_DROP_CONTROL"])
        stack.drop_marker = Path(stack.hook_env["R2_DROP_MARKER"])
        stack.backends[stack.backend1] = stack.start_backend(stack.backend1)
        stack.backends[stack.backend2] = stack.start_backend(stack.backend2, stack.hook_env)
        stack.start_nginx()
        stack.start_kafka()
        report["ports"] = {"backend1": stack.backend1, "backend2": stack.backend2,
                           "nginx": stack.nginx_port, "kafka": stack.kafka_port,
                           "kafka_controller": stack.kafka_ctrl}
        runner = Runner(stack, fixture)
        scenarios = [
            (1, "同一账套并发修改", runner.scenario1),
            (2, "同一凭证并发保存", runner.scenario2),
            (3, "同一实训重复提交", runner.scenario3),
            (4, "评分与凭证修改并发", runner.scenario4),
            (5, "删除与修改并发", runner.scenario5),
            (6, "不同账套并行操作", runner.scenario6),
            (7, "自动保存乱序与旧版本覆盖", runner.scenario7),
            (8, "锁等待超时", runner.scenario8),
            (9, "数据库死锁及事务回滚", runner.scenario9),
            (10, "Web 进程异常退出后的锁释放", runner.scenario10),
            (11, "Kafka 重复消费", runner.scenario11),
            (12, "Nginx 故障切换期间的重复请求与数据一致性", runner.scenario12),
        ]
        for number, name, function in scenarios:
            runner.run(number, name, function)
        report["scenarios"] = runner.results
        report["passed"] = sum(1 for item in runner.results if item.get("passed"))
        report["total"] = len(runner.results)
        report["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        (evidence_dir / "scenarios.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        print(f"RESULT {report['passed']}/{report['total']} passed", flush=True)
        return 0 if report["passed"] == report["total"] else 1
    finally:
        stack.stop_all()


if __name__ == "__main__":
    raise SystemExit(main())
