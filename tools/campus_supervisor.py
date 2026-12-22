"""Foreground supervisor for the existing Windows MySQL/Kafka deployment."""
import argparse
import importlib.util
import json
import logging
from logging.handlers import RotatingFileHandler
import msvcrt
import os
from pathlib import Path
import signal
import shutil
import socket
import subprocess
import sys
from threading import Thread
import time
import urllib.request
from uuid import uuid4

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
from platform_config.campus_runtime import parse_address, validate_threads
from tools import start_local_mysql

CONTROL = BASE / ".local-state" / "campus-control"
KAFKA = BASE / ".local-state" / "kafka"
KAFKA_LIBS = KAFKA / "kafka_2.13-4.1.2/libs"
MYSQL = start_local_mysql.STATE
BROKER_PORT = 9092
CONTROLLER_PORT = 9093
MYSQL_PORT = 13326


class RuntimeLock:
    def __init__(self, path):
        self.path = path
        self.file = None

    def acquire(self):
        self.file = self.path.open("a+b")
        if self.path.stat().st_size == 0:
            self.file.write(b"0")
            self.file.flush()
        self.file.seek(0)
        try:
            msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            self.file.close()
            self.file = None
            return False
        return True

    def release(self):
        if self.file is not None:
            self.file.close()
            self.file = None


def atomic_json(path, value):
    temp = path.with_name(path.name + "." + uuid4().hex)
    temp.write_text(json.dumps(value, indent=2), encoding="utf-8")
    try:
        for attempt in range(10):
            try:
                os.replace(temp, path)
                return
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.05)
    finally:
        temp.unlink(missing_ok=True)


def control_action(action):
    lock = RuntimeLock(CONTROL / "lock")
    CONTROL.mkdir(parents=True, exist_ok=True)
    inactive = lock.acquire()
    if inactive:
        lock.release()
    path = CONTROL / "status.json"
    status = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    status["supervisor_active"] = not inactive
    if inactive and status.get("phase") not in (None, "stopped", "failed"):
        status["warning"] = "Last status is stale. Check recorded processes and ports before restarting."
    print(json.dumps(status, indent=2), flush=True)
    if action == "stop":
        if inactive:
            raise RuntimeError("No active campus supervisor.")
        token = status.get("run_id", "")
        if not isinstance(token, str) or len(token) != 32 or any(c not in "0123456789abcdef" for c in token):
            raise RuntimeError("Supervisor is still starting. Retry status.")
        (CONTROL / token / "stop").touch()
        print("Stop requested. Use Status to wait for final result.", flush=True)


def pending_offsets(low, high, committed):
    if low < 0 or high < low:
        raise RuntimeError("Invalid Kafka watermarks")
    # librdkafka OFFSET_INVALID: this group has no committed position yet.
    if committed == -1001:
        return high - low
    if not low <= committed <= high:
        raise RuntimeError("Kafka committed offset outside retained range")
    return high - committed


def queue_lag(namespace):
    """Observe offsets without joining or committing the business consumer group."""
    from confluent_kafka import Consumer, TopicPartition
    from confluent_kafka.admin import AdminClient
    draft = f"accounting.{namespace}.practice.draft.v1"
    topics = (draft, f"accounting.{namespace}.teaching.task.v1")
    config = {"bootstrap.servers": f"127.0.0.1:{BROKER_PORT}", "socket.timeout.ms": 3000}
    admin = AdminClient(config)
    metadata = admin.list_topics(timeout=4)
    partitions = []
    for topic in topics:
        record = metadata.topics.get(topic)
        if not record or record.error or not record.partitions:
            raise RuntimeError(f"Kafka topic not ready: {topic}")
        for pid, part in record.partitions.items():
            if part.error or part.leader < 0:
                raise RuntimeError(f"Kafka partition not ready: {topic}/{pid}")
            partitions.append(TopicPartition(topic, pid))
    reader = Consumer({**config, "group.id": draft + ".writer", "enable.auto.commit": False,
                       "allow.auto.create.topics": False})
    try:
        committed = reader.committed(partitions, timeout=4)
        expected = {(part.topic, part.partition) for part in partitions}
        if (committed is None or len(committed) != len(expected)
                or {(part.topic, part.partition) for part in committed} != expected):
            raise RuntimeError("Kafka offset lookup incomplete")
        total = 0
        for part in committed:
            if part.error:
                raise RuntimeError("Kafka offset lookup failed")
            low, high = reader.get_watermark_offsets(part, timeout=4, cached=False)
            total += pending_offsets(low, high, part.offset)
        return total
    finally:
        reader.close()


def check_port(host, port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind((host, port))


def port_ready(host, port):
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def http_ready(host, port, timeout=1, host_header=None):
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        request = urllib.request.Request(f"http://{host}:{port}/login/")
        if host_header is not None:
            request.add_header("Host", host_header)
        with opener.open(request, timeout=timeout) as response:
            return response.status == 200 and bool(response.read())
    except OSError:
        return False


def kafka_config(data):
    # A supervisor never formats or chooses another storage directory automatically.
    if not (data / "meta.properties").is_file() or not (data / "__cluster_metadata-0").is_dir():
        raise RuntimeError("Selected Kafka storage is not initialized.")
    if any(c in str(data) for c in "\r\n="):
        raise RuntimeError("Invalid Kafka data directory")
    return f"""process.roles=broker,controller
node.id=1
controller.quorum.bootstrap.servers=127.0.0.1:{CONTROLLER_PORT}
listeners=PLAINTEXT://127.0.0.1:{BROKER_PORT},CONTROLLER://127.0.0.1:{CONTROLLER_PORT}
advertised.listeners=PLAINTEXT://127.0.0.1:{BROKER_PORT}
controller.listener.names=CONTROLLER
inter.broker.listener.name=PLAINTEXT
listener.security.protocol.map=CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT
log.dirs={data.as_posix()}
num.partitions=1
offsets.topic.replication.factor=1
transaction.state.log.replication.factor=1
transaction.state.log.min.isr=1
group.initial.rebalance.delay.ms=0
auto.create.topics.enable=false
"""


class Child:
    def __init__(self, name, command, env, logdir, stdin=False):
        self.name = name
        self.logger = logging.getLogger("campus.child." + name)
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False
        self.handler = RotatingFileHandler(logdir / (name + ".log"), maxBytes=5 * 1024 * 1024,
                                           backupCount=3, encoding="utf-8")
        self.handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        self.logger.addHandler(self.handler)
        try:
            self.process = subprocess.Popen(
                command, cwd=BASE, env=env, stdin=subprocess.PIPE if stdin else subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
            )
        except BaseException:
            self.logger.removeHandler(self.handler)
            self.handler.close()
            raise
        self.reader = Thread(target=self.read_log, daemon=True)
        self.reader.start()

    def read_log(self):
        try:
            with self.process.stdout:
                for line in iter(self.process.stdout.readline, b""):
                    self.logger.info(line.decode("utf-8", errors="replace").rstrip())
        finally:
            self.logger.removeHandler(self.handler)
            self.handler.close()

    def poll(self):
        return self.process.poll()

    def wait(self, timeout):
        result = self.process.wait(timeout=timeout)
        self.reader.join(timeout=2)
        return result


class StopRequested(Exception):
    pass


class Supervisor:
    def __init__(self, args, run):
        self.args = args
        self.run = run
        self.children = {}
        self.phase = "starting"
        self.lag = None
        self.detail = ""
        self.interrupted = False
        self.db = "kuaiji_demo" if args.demo else "kuaiji_platform"
        self.host, self.port = parse_address(args.address)
        self.web_processes = max(1, getattr(args, "web_processes", 1))
        self.nginx_enabled = bool(getattr(args, "nginx", False))
        if self.web_processes > 1 and not self.nginx_enabled:
            raise RuntimeError("Multiple web processes require nginx")
        self.web_ports = ([self.port + 1 + i for i in range(self.web_processes)]
                          if self.nginx_enabled else [self.port])
        self.web_host = "127.0.0.1" if self.nginx_enabled else self.host
        if any(p > 65535 or p in (MYSQL_PORT, BROKER_PORT, CONTROLLER_PORT)
               for p in [self.port, *self.web_ports]):
            raise RuntimeError("Web port range invalid or conflicts with internal service")
        self.data = KAFKA / ("recovery-31829" if args.kafka_data == "recovery" else "data")
        self.logdir = CONTROL / "logs"
        self.logdir.mkdir(exist_ok=True)
        self.env = None
        self.admin_cmd = None
        self.admin_env = None
        self.restart_count = 0

    def status(self, phase=None, detail=None):
        previous = (self.phase, self.detail)
        if phase is not None:
            self.phase = phase
        if detail is not None:
            self.detail = detail
        atomic_json(CONTROL / "status.json", {
            "run_id": self.run.name, "phase": self.phase, "detail": self.detail,
            "database": self.db, "kafka_data": self.args.kafka_data,
            "address": self.args.address, "lag": self.lag, "restart_count": self.restart_count,
            "updated_unix": time.time(),
            "services": {name: {"pid": child.process.pid, "exit_code": child.poll()}
                         for name, child in self.children.items()},
        })
        if previous != (self.phase, self.detail):
            handler = RotatingFileHandler(self.logdir / "supervisor.log", maxBytes=5 * 1024 * 1024,
                                          backupCount=3, encoding="utf-8")
            try:
                handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
                handler.emit(logging.LogRecord("campus", logging.INFO, "", 0,
                                               "%s: %s", (self.phase, self.detail), None))
            finally:
                handler.close()

    def stop_requested(self):
        return self.interrupted or (self.run / "stop").exists()

    def checkpoint(self):
        if self.stop_requested():
            raise StopRequested()
        for name, child in self.children.items():
            if child.poll() is not None:
                raise RuntimeError(f"{name} exited with code {child.poll()}")

    def wait_ready(self, name, predicate, timeout=60):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.checkpoint()
            if predicate():
                return
            time.sleep(0.25)
        raise RuntimeError(f"{name} readiness timed out")

    def start_child(self, name, command, env=None, stdin=False):
        if name in self.children:
            raise RuntimeError(f"Child {name} has not been retired")
        child = Child(name, command, env or self.env, self.logdir, stdin)
        self.children[name] = child
        self.status(detail=f"Starting {name}")
        return child

    def command(self, name, command, timeout=60):
        child = self.start_child(name, command)
        deadline = time.monotonic() + timeout
        while child.poll() is None and time.monotonic() < deadline:
            # A stop during a probe is handled after its bounded operation.
            time.sleep(0.1)
        if child.poll() is None:
            child.process.terminate()
            child.wait(10)
            raise RuntimeError(f"{name} timed out")
        code = child.wait(2)
        del self.children[name]
        if code:
            raise RuntimeError(f"{name} failed ({code}); see logs")
        self.checkpoint()

    def prepare(self):
        validate_threads(self.args.threads)
        for module in ("waitress", "confluent_kafka", "pymysql", "django"):
            if importlib.util.find_spec(module) is None:
                raise RuntimeError(f"Missing dependency: {module}")
        mysql = shutil.which("mysqld")
        if not mysql or not (MYSQL / "data/mysql.ibd").is_file():
            raise RuntimeError("Existing MySQL instance missing")
        java_home = self.args.java_home or str(Path.home() / ".jdks/openjdk-17.0.2")
        java = Path(java_home) / "bin/java.exe"
        libs = KAFKA_LIBS
        if not java.is_file() or not libs.is_dir():
            raise RuntimeError("Installed JDK 17/21 and Kafka distribution required")
        config = kafka_config(self.data)
        for host, port in (("127.0.0.1", MYSQL_PORT), ("127.0.0.1", BROKER_PORT),
                           ("127.0.0.1", CONTROLLER_PORT)):
            check_port(host, port)
        for port in self.web_ports:
            check_port(self.web_host, port)
        if self.nginx_enabled:
            check_port(self.host, self.port)
        self.args.kafka, self.args.check, self.args.upgrade_queue = True, False, False
        self.env = dict(os.environ, ACCOUNTING_MYSQL_DATABASE=self.db,
                        ACCOUNTING_MYSQL_USER="kuaiji_app", ACCOUNTING_MYSQL_HOST="127.0.0.1",
                        ACCOUNTING_MYSQL_PORT=str(MYSQL_PORT), ACCOUNTING_DRAFT_KAFKA="1",
                        ACCOUNTING_KAFKA_NAMESPACE=self.db, ACCOUNTING_KAFKA_SERVERS=f"127.0.0.1:{BROKER_PORT}",
                        ACCOUNTING_MYSQL_PASSWORD=(MYSQL / "application-password").read_text().strip(),
                        PYTHONUNBUFFERED="1")
        self.env.update(start_local_mysql.campus_environment(self.args, self.db))
        self.admin_env = dict(os.environ, MYSQL_PWD=(MYSQL / "pw").read_text().strip())
        memory = "--shared-memory-base-name=KUA07_" + self.run.name
        self.admin_cmd = [str(Path(mysql).with_name("mysqladmin.exe")), "--no-defaults",
                          "--protocol=MEMORY", memory, "--user=root", "--connect-timeout=2"]
        self.mysql_cmd = [mysql, "--no-defaults", "--basedir=" + str(Path(mysql).parents[1]),
                          "--datadir=" + str(MYSQL / "data"), "--mysqlx=OFF", "--skip-log-bin",
                          "--shared-memory", memory, "--bind-address=127.0.0.1",
                          "--port=" + str(MYSQL_PORT), "--console"]
        config_path = self.run / "kafka.properties"
        config_path.write_text(config, encoding="utf-8")
        self.kafka_cmd = [str(java), "-Xms256m", "-Xmx768m",
                          "-Dlog4j2.configurationFile=" + str(BASE / "tools/kafka-supervised-log4j2.properties"),
                          "-cp", str(libs / "*"),
                          str(BASE / "tools/ManagedKafka.java"), str(config_path)]

    def mysql_admin(self, action, timeout=5):
        return subprocess.run([*self.admin_cmd, action], env=self.admin_env,
                              capture_output=True, timeout=timeout).returncode == 0

    def start_stack(self):
        self.checkpoint()
        self.prepare()
        self.checkpoint()
        self.start_child("mysql", self.mysql_cmd, env=dict(os.environ))
        self.wait_ready("mysql", lambda: self.mysql_admin("ping") and port_ready("127.0.0.1", MYSQL_PORT))
        self.start_child("kafka", self.kafka_cmd, env=dict(os.environ), stdin=True)
        self.wait_ready("kafka", lambda: port_ready("127.0.0.1", BROKER_PORT), timeout=90)
        manage = [sys.executable, str(BASE / "manage.py")]
        self.command("django-check", manage + ["check", "--database", "default"])
        self.command("migration-check", manage + ["migrate", "--check", "--noinput"])
        self.command("kafka-check", manage + ["kafka_consumer", "--check"], timeout=100)
        self.start_apps()
        self.lag = queue_lag(self.db)
        self.status("running", "All processes started; queue lag is measured")

    def web_names(self):
        return ["web"] if self.web_processes == 1 else [f"web-{i + 1}" for i in range(self.web_processes)]

    def start_apps(self):
        manage = [sys.executable, str(BASE / "manage.py")]
        for marker in ("consumer.stop", "consumer.ready", "web.stop"):
            (self.run / marker).unlink(missing_ok=True)
        for index, port in enumerate(self.web_ports):
            (self.run / f"web-{index + 1}.stop").unlink(missing_ok=True)
        self.start_consumer(manage)
        self.wait_ready("consumer", (self.run / "consumer.ready").exists)
        for name, port in zip(self.web_names(), self.web_ports):
            env = dict(self.env, ACCOUNTING_CAMPUS_ADDRESS=f"{self.host}:{self.port}")
            command = [sys.executable, "-m", "platform_config.serve_campus", "--threads",
                       str(self.args.threads), "--stop-file", str(self.run / (name + ".stop"))]
            if self.nginx_enabled:
                command += ["--bind-address", f"{self.web_host}:{port}"]
            self.start_child(name, command, env=env)
        for name, port in zip(self.web_names(), self.web_ports):
            self.wait_ready(name, lambda port=port: http_ready(
                self.web_host, port, host_header=f"{self.host}:{self.port}"))
        if self.nginx_enabled:
            self.start_nginx()

    def start_consumer(self, manage):
        self.start_child("consumer", manage + ["kafka_consumer", "--stop-file", str(self.run / "consumer.stop"),
                                              "--ready-file", str(self.run / "consumer.ready")])

    def nginx_command(self):
        binary = Path(getattr(self.args, "nginx_home", "") or BASE / ".local-state/nginx/nginx-1.26.2") / "nginx.exe"
        prefix = self.run / "nginx"
        return [str(binary), "-p", str(prefix) + os.sep, "-c", "nginx.conf"]

    def start_nginx(self):
        binary = Path(self.nginx_command()[0])
        if not binary.is_file():
            raise RuntimeError(f"Nginx binary missing: {binary}")
        prefix = self.run / "nginx"
        (prefix / "logs").mkdir(parents=True, exist_ok=True)
        for name in ("client_body", "proxy", "fastcgi", "uwsgi", "scgi"):
            (prefix / "temp" / name).mkdir(parents=True, exist_ok=True)
        conf = prefix / "nginx.conf"
        servers = "\n".join(f"        server 127.0.0.1:{p} max_fails=1 fail_timeout=30s;" for p in self.web_ports)
        conf.write_text(f"""worker_processes 1;
error_log logs/error.log warn;
pid logs/nginx.pid;
events {{ worker_connections 1024; }}
http {{
    access_log logs/access.log;
    client_body_temp_path temp/client_body;
    proxy_temp_path temp/proxy;
    fastcgi_temp_path temp/fastcgi;
    uwsgi_temp_path temp/uwsgi;
    scgi_temp_path temp/scgi;
    client_max_body_size 4m;
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_set_header Host $http_host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_connect_timeout 5s;
    proxy_send_timeout 120s;
    proxy_read_timeout 120s;
    proxy_buffering on;
    # Never retry a request: a duplicated submission must not be produced by the proxy.
    proxy_next_upstream off;
    upstream campus {{
        keepalive 64;
{servers}
    }}
    server {{
        listen {self.host}:{self.port};
        server_name _;
        # No proxy_cache: grades, vouchers and personal data are never cached.
        location / {{
            proxy_pass http://campus;
        }}
    }}
}}
""", encoding="utf-8")
        # Nginx runs in the foreground on Windows, so it is supervised like any child.
        check = subprocess.run(self.nginx_command() + ["-t"], timeout=30, capture_output=True)
        if check.returncode:
            raise RuntimeError("Nginx configuration check failed; see nginx/logs/error.log")
        self.start_child("nginx", self.nginx_command())
        self.wait_ready("nginx", lambda: http_ready(self.host, self.port))

    def stop_nginx(self):
        child = self.children.get("nginx")
        if child is None:
            return True
        if child.poll() is not None:
            return child.poll() == 0 and not port_ready(self.host, self.port)
        try:
            result = subprocess.run(self.nginx_command() + ["-s", "quit"],
                                    timeout=30, capture_output=True)
            if result.returncode:
                raise RuntimeError("Nginx quit command failed")
            return child.wait(60) == 0 and not port_ready(self.host, self.port)
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            if child.poll() is None:
                child.process.terminate()
                child.wait(10)
            return False

    def monitor_checkpoint(self):
        if self.stop_requested():
            raise StopRequested()
        for name in ("mysql", "kafka"):
            if self.children[name].poll() is not None:
                raise RuntimeError(f"{name} exited with code {self.children[name].poll()}")
        failed = [name for name in [*self.web_names(), "consumer", "nginx"]
                  if name in self.children and self.children[name].poll() is not None]
        if not failed:
            return
        if self.restart_count >= 1:
            raise RuntimeError("Application restart limit reached: " + ", ".join(failed))
        self.lag = None
        self.status("recovering", "Application process failed: " + ", ".join(failed))
        # Close HTTP before replacing the writer. Do not retry failed backend processes.
        for name in ["nginx", *self.web_names(), "consumer"]:
            if name not in self.children:
                continue
            child = self.children[name]
            if name == "nginx":
                # Even an exited master is unsafe to replace if a worker still listens.
                stopped = (self.stop_nginx() if child.poll() is None
                           else not port_ready(self.host, self.port))
                if not stopped:
                    raise RuntimeError("nginx did not stop cleanly during recovery")
            elif child.poll() is None and not self.stop_app(name):
                raise RuntimeError(f"{name} did not stop cleanly during recovery")
            child.wait(10)
            if name in self.web_names():
                port = self.web_ports[self.web_names().index(name)]
                if port_ready(self.web_host, port):
                    raise RuntimeError(f"{name} listener still active during recovery")
            del self.children[name]
        self.checkpoint()
        self.restart_count += 1
        self.start_apps()
        self.status("running", "Application processes recovered")

    def monitor(self):
        failures = 0
        while True:
            self.monitor_checkpoint()
            try:
                self.lag = queue_lag(self.db)
                if not self.mysql_admin("ping") or not http_ready(self.host, self.port, timeout=30):
                    raise RuntimeError("Readiness probe failed")
            except Exception:
                failures += 1
                self.lag = None
                self.status("degraded", "Health probe failed")
                if failures >= 3:
                    raise RuntimeError("Repeated health check failure")
            else:
                failures = 0
                self.status("running", "Health probes succeeded")
            for _ in range(20):
                self.monitor_checkpoint()
                time.sleep(0.25)

    def stop_app(self, name):
        child = self.children.get(name)
        if child is None:
            return True
        if child.poll() is not None:
            return child.poll() == 0
        (self.run / (name + ".stop")).touch()
        try:
            return child.wait(60) == 0
        except subprocess.TimeoutExpired:
            # Stop only the owned application process. Backend data remain durable.
            child.process.terminate()
            child.wait(10)
            return False

    def shutdown(self):
        # A failed stop action must not prevent other independent stop actions.
        # Do not stop a dependency when its owned upstream still admits work.
        def attempt(action):
            try:
                return bool(action())
            except Exception:
                return False

        self.status("stopping", "Closing HTTP admission")
        clean = attempt(self.stop_nginx) if self.nginx_enabled else True
        for name in self.web_names():
            clean = attempt(lambda name=name: self.stop_app(name)) and clean
        listeners = list(zip(self.web_names(), self.web_ports))
        if self.nginx_enabled:
            listeners.append(("nginx", self.port))
        for name, port in listeners:
            child = self.children.get(name)
            if child is not None and (child.poll() is None or port_ready(
                self.host if name == "nginx" else self.web_host, port
            )):
                self.lag = None
                self.status("stopping", f"{name} still active; retaining consumer and data services")
                return False
        consumer = self.children.get("consumer")
        self.lag = None
        if consumer is not None and consumer.poll() is None:
            self.status("draining", "Waiting for committed Kafka offsets")
            deadline = time.monotonic() + 60
            zero_samples = 0
            while time.monotonic() < deadline and consumer.poll() is None:
                try:
                    self.lag = queue_lag(self.db)
                except Exception:
                    self.lag = None
                    break
                zero_samples = zero_samples + 1 if self.lag == 0 else 0
                self.status()
                if zero_samples >= 2:
                    break
                time.sleep(0.5)
            clean = clean and zero_samples >= 2 and consumer.poll() is None
        elif consumer is not None:
            # Even exit code 0 is not proof of a completed drain.
            clean = False
        clean = attempt(lambda: self.stop_app("consumer")) and clean
        if consumer is not None and consumer.poll() is None:
            self.status("stopping", "Consumer still active; retaining Kafka and MySQL")
            return False
        if consumer is not None and self.lag == 0:
            # Verify the committed offsets once more after the writer exits.
            # A zero sample before exit is not the final committed position.
            try:
                self.lag = queue_lag(self.db)
                clean = self.lag == 0 and clean
            except Exception:
                self.lag = None
                clean = False
        kafka = self.children.get("kafka")
        if kafka is not None and kafka.poll() is None:
            self.status("stopping", "Requesting Kafka JVM shutdown")
            try:
                kafka.process.stdin.write(b"\n")
                kafka.process.stdin.flush()
                kafka.process.stdin.close()
                clean = kafka.wait(90) == 0 and clean
            except Exception:
                clean = False
        elif kafka is not None:
            clean = clean and kafka.poll() == 0
        mysql = self.children.get("mysql")
        if mysql is not None and mysql.poll() is None:
            self.status("stopping", "Requesting MySQL shutdown")
            try:
                if self.mysql_admin("shutdown", timeout=60):
                    clean = mysql.wait(60) == 0 and clean
                else:
                    clean = False
            except Exception:
                clean = False
        elif mysql is not None:
            clean = clean and mysql.poll() == 0
        return clean and all(child.poll() is not None for child in self.children.values())

    def execute(self):
        failure = None
        try:
            self.start_stack()
            self.monitor()
        except StopRequested:
            pass
        except Exception as exc:
            failure = str(exc)
        finally:
            try:
                clean = self.shutdown()
            except Exception as exc:
                clean = False
                failure = failure or f"Shutdown interrupted: {exc}"
            if failure or not clean:
                self.status("failed", failure or "Shutdown incomplete; inspect logs and retained offsets")
                return 1
            self.status("stopped", "Services stopped; queue drain completed if consumer had started")
        return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "status", "stop"))
    parser.add_argument("--address", default="127.0.0.1:8000")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--kafka-data", choices=("recovery", "original"), default="recovery")
    parser.add_argument("--java-home")
    parser.add_argument("--web-processes", type=int, default=1, choices=(1, 2, 4, 8))
    parser.add_argument("--nginx", action="store_true", help="put Nginx in front of several Waitress processes")
    parser.add_argument("--nginx-home", help="directory containing nginx.exe (default .local-state/nginx/nginx-1.26.2)")
    args = parser.parse_args(argv)
    if args.action != "start":
        control_action(args.action)
        return 0
    CONTROL.mkdir(parents=True, exist_ok=True)
    lock = RuntimeLock(CONTROL / "lock")
    if not lock.acquire():
        raise RuntimeError("Campus supervisor is already active")
    try:
        run = CONTROL / uuid4().hex
        run.mkdir()
        supervisor = Supervisor(args, run)
        signal.signal(signal.SIGINT, lambda *_: setattr(supervisor, "interrupted", True))
        if hasattr(signal, "SIGBREAK"):
            signal.signal(signal.SIGBREAK, lambda *_: setattr(supervisor, "interrupted", True))
        supervisor.status("starting", "Preflight")
        print("Campus supervisor active. Ctrl+C requests an ordered stop.", flush=True)
        return supervisor.execute()
    finally:
        lock.release()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, ValueError, OSError) as exc:
        print(f"Campus supervisor: {exc}", file=sys.stderr)
        raise SystemExit(1)
