"""A4 isolated multi-process campus stack: MySQL + Kafka + N Waitress + Nginx.

All state lives in .local-state/a4/. Never touches the production 13326 database.
"""
import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
STATE_DIR = BASE / ".local-state" / "a4"
A3_STATE = Path(r"E:\software\kuaiji\DATA-evidence\DATA-07\A3\env-env01\state.json")
MYSQL_HOME = Path(r"D:\mysql-8.0.23-winx64")
JAVA = Path.home() / ".jdks" / "openjdk-17.0.2" / "bin" / "java.exe"
KAFKA_LIBS = BASE / ".local-state" / "kafka" / "kafka_2.13-4.1.2" / "libs"
NGINX_HOME = BASE / ".local-state" / "nginx" / "nginx-1.26.2"
PYDDEPS = Path(r"E:\software\kuaiji\DATA-evidence\DATA-06\tmp\pydeps")
PYTHON = BASE / ".venv" / "Scripts" / "python.exe"
if not PYTHON.is_file():
    PYTHON = Path(r"E:\software\kuaiji\accounting-training-platform\.venv\Scripts\python.exe")

PUBLIC_PORT = 18080
WEB_BASE_PORT = 18101
MYSQL_PORT = 15391
KAFKA_PORT = 19092
KAFKA_CTRL = 19093


def load(path, default=None):
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else default


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")


def port_open(port, host="127.0.0.1", timeout=0.4):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def wait_port(port, timeout=60, host="127.0.0.1"):
    end = time.time() + timeout
    while time.time() < end:
        if port_open(port, host):
            return True
        time.sleep(0.3)
    return False


def http_ok(url, timeout=3):
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url, timeout=timeout) as response:
            return response.status == 200
    except OSError:
        return False


class Stack:
    def __init__(self, processes):
        self.processes = processes
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        self.state_path = STATE_DIR / "state.json"
        self.state = load(self.state_path, {})
        self.a3 = json.loads(A3_STATE.read_text(encoding="utf-8"))
        self.secret = self.state.get("secret") or self._secret()
        self.state["secret"] = self.secret
        save(self.state_path, self.state)

    @staticmethod
    def _secret():
        import secrets
        return "a4-" + secrets.token_urlsafe(40)

    # ---------- MySQL ----------
    def start_mysql(self):
        if port_open(MYSQL_PORT):
            print("mysql already listening")
            return
        data = Path(self.a3["root"]) / "data"
        log = STATE_DIR / "mysql.log"
        fh = log.open("ab")
        proc = subprocess.Popen([
            str(MYSQL_HOME / "bin" / "mysqld.exe"), "--no-defaults",
            f"--basedir={MYSQL_HOME}", f"--datadir={data}", "--mysqlx=OFF", "--skip-log-bin",
            "--bind-address=127.0.0.1", f"--port={MYSQL_PORT}",
            "--innodb-buffer-pool-size=256M", "--max-connections=300",
            "--slow-query-log=1", f"--slow-query-log-file={STATE_DIR / 'slow.log'}",
            "--long-query-time=1", "--console",
        ], stdout=fh, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        self.state["mysql_pid"] = proc.pid
        save(self.state_path, self.state)
        if not wait_port(MYSQL_PORT, 90):
            raise SystemExit("mysql did not start; see .local-state/a4/mysql.log")
        print("mysql started", proc.pid)

    # ---------- Kafka ----------
    def kafka_conf(self):
        data = STATE_DIR / "kafka-data"
        data.mkdir(parents=True, exist_ok=True)
        conf = STATE_DIR / "kafka.properties"
        conf.write_text(f"""process.roles=broker,controller
node.id=1
controller.quorum.bootstrap.servers=127.0.0.1:{KAFKA_CTRL}
listeners=PLAINTEXT://127.0.0.1:{KAFKA_PORT},CONTROLLER://127.0.0.1:{KAFKA_CTRL}
advertised.listeners=PLAINTEXT://127.0.0.1:{KAFKA_PORT}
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
""", encoding="ascii")
        return conf, data

    def start_kafka(self):
        if port_open(KAFKA_PORT):
            print("kafka already listening")
            return
        conf, data = self.kafka_conf()
        if not (data / "meta.properties").is_file():
            result = subprocess.run([
                str(JAVA), "-cp", str(KAFKA_LIBS / "*"), "kafka.tools.StorageTool",
                "format", "--standalone", "--cluster-id", "a4-cluster-0001",
                "--config", str(conf), "--ignore-formatted",
            ], capture_output=True, text=True, timeout=120)
            if result.returncode:
                raise SystemExit("kafka format failed: " + result.stderr[-800:])
        stop = STATE_DIR / "kafka.stop"
        stop.unlink(missing_ok=True)
        pidfile = STATE_DIR / "kafka-pids.json"
        subprocess.Popen([
            str(PYTHON), str(BASE / "tools" / "kafka_keeper.py"),
            str(conf), str(stop), str(pidfile),
        ], cwd=BASE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
        if not wait_port(KAFKA_PORT, 120):
            raise SystemExit("kafka did not start; see .local-state/a4/kafka.log")
        print("kafka started")

    def create_topics(self):
        topics = [f"accounting.{self.a3['database']}.practice.draft.v1",
                  f"accounting.{self.a3['database']}.teaching.task.v1"]
        for topic in topics:
            result = subprocess.run([
                str(JAVA), "-cp", str(KAFKA_LIBS / "*"), "org.apache.kafka.tools.TopicCommand",
                "--bootstrap-server", f"127.0.0.1:{KAFKA_PORT}", "--create", "--if-not-exists",
                "--topic", topic, "--partitions", "1", "--replication-factor", "1",
            ], capture_output=True, text=True, timeout=120)
            print("topic", topic, "rc", result.returncode,
                  (result.stderr or "").strip().splitlines()[-1:] or "")

    # ---------- Web ----------
    def web_env(self, index):
        env = dict(os.environ,
                   ACCOUNTING_MYSQL_DATABASE=self.a3["database"],
                   ACCOUNTING_MYSQL_USER=self.a3["user"],
                   ACCOUNTING_MYSQL_PASSWORD=self.a3["password"],
                   ACCOUNTING_MYSQL_HOST="127.0.0.1",
                   ACCOUNTING_MYSQL_PORT=str(MYSQL_PORT),
                   ACCOUNTING_CAMPUS_ADDRESS=f"127.0.0.1:{WEB_BASE_PORT + index}",
                   ACCOUNTING_SECRET_KEY=self.secret,
                   ACCOUNTING_DRAFT_KAFKA="1",
                   ACCOUNTING_KAFKA_NAMESPACE=self.a3["database"],
                   ACCOUNTING_KAFKA_SERVERS=f"127.0.0.1:{KAFKA_PORT}",
                   ACCOUNTING_DB_CONN_MAX_AGE=os.environ.get("A4_CONN_MAX_AGE", "0"),
                   PYTHONUNBUFFERED="1",
                   PYTHONPATH=os.pathsep.join([str(BASE), str(PYDDEPS)]))
        return env

    def start_web(self, count=None):
        count = count or self.processes
        existing = self.state.get("web_pids") or []
        pids = []
        for i in range(count):
            port = WEB_BASE_PORT + i
            if port_open(port):
                print("port busy, skip", port)
                pids.append(existing[i] if i < len(existing) else None)
                continue
            stop = STATE_DIR / f"web-{i}.stop"
            stop.unlink(missing_ok=True)
            log = (STATE_DIR / f"web-{i}.log").open("ab")
            proc = subprocess.Popen([
                str(PYTHON), "-m", "platform_config.serve_campus",
                "--threads", os.environ.get("A4_THREADS", "4"), "--stop-file", str(stop),
            ], cwd=BASE, env=self.web_env(i), stdout=log, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
            pids.append(proc.pid)
        self.state["web_pids"] = pids
        self.state["web_ports"] = [WEB_BASE_PORT + i for i in range(count)]
        save(self.state_path, self.state)
        for port in self.state["web_ports"]:
            if not wait_port(port, 90):
                raise SystemExit(f"web {port} did not start")
        print("web started", pids)

    # ---------- Nginx ----------
    def write_nginx(self):
        root = STATE_DIR / "nginx"
        for sub in ("conf", "logs", "temp/client_body", "temp/proxy", "temp/fastcgi", "temp/uwsgi", "temp/scgi", "static"):
            (root / sub).mkdir(parents=True, exist_ok=True)
        upstream = "\n".join(
            f"        server 127.0.0.1:{WEB_BASE_PORT + i} max_fails=1 fail_timeout=30s;"
            for i in range(self.processes))
        conf = f"""worker_processes 1;
error_log logs/error.log warn;
pid logs/nginx.pid;
events {{ worker_connections 2048; }}
http {{
    include mime.types;
    default_type application/octet-stream;
    log_format main '$remote_addr - $remote_user [$time_local] "$request" $status $body_bytes_sent '
                    'up=$upstream_addr urt=$upstream_response_time rt=$request_time';
    access_log logs/access.log main;
    sendfile on;
    tcp_nopush on;
    keepalive_timeout 65;
    client_max_body_size 4m;
    client_body_temp_path temp/client_body;
    proxy_temp_path temp/proxy;
    fastcgi_temp_path temp/fastcgi;
    uwsgi_temp_path temp/uwsgi;
    scgi_temp_path temp/scgi;
    server_tokens off;

    upstream campus_backend {{
{upstream}
        keepalive 64;
    }}

    server {{
        listen 127.0.0.1:{PUBLIC_PORT};
        server_name _;

        location /static/ {{
            alias {root.as_posix()}/static/;
            expires 7d;
            access_log off;
        }}

        location / {{
            proxy_pass http://campus_backend;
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
            # No upstream retry at all: a duplicate POST must never be produced by
            # the proxy. Passive health checks remove a dead backend immediately.
            proxy_next_upstream off;
        }}
    }}
}}
"""
        (root / "conf" / "nginx.conf").write_text(conf, encoding="ascii")
        shutil.copy(NGINX_HOME / "conf" / "mime.types", root / "conf" / "mime.types")
        return root

    def start_nginx(self):
        root = self.write_nginx()
        if port_open(PUBLIC_PORT):
            print("nginx port busy")
            return
        log = (root / "logs" / "boot.log").open("ab")
        subprocess.Popen([str(NGINX_HOME / "nginx.exe"), "-p", str(root) + "\\",
                          "-c", "conf/nginx.conf"], cwd=NGINX_HOME,
                         stdout=log, stderr=subprocess.STDOUT,
                         creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
        if not wait_port(PUBLIC_PORT, 30):
            raise SystemExit("nginx not listening; see .local-state/a4/nginx/logs/error.log")
        print("nginx started", PUBLIC_PORT)

    def stop_nginx(self):
        root = STATE_DIR / "nginx"
        if not port_open(PUBLIC_PORT):
            return
        if (root / "logs" / "nginx.pid").is_file():
            subprocess.run([str(NGINX_HOME / "nginx.exe"), "-p", str(root) + "\\",
                            "-c", "conf/nginx.conf", "-s", "quit"], timeout=30, check=True)
            for _ in range(60):
                if not port_open(PUBLIC_PORT):
                    print("nginx stopped")
                    return
                time.sleep(0.5)
        raise RuntimeError("Isolated Nginx still listening; refusing to replace or kill unrelated processes")

    # ---------- status / stop ----------
    def status(self):
        report = {
            "mysql": port_open(MYSQL_PORT),
            "kafka": port_open(KAFKA_PORT),
            "nginx": port_open(PUBLIC_PORT),
            "web": {p: port_open(p) for p in self.state.get("web_ports", [])},
            "health": http_ok(f"http://127.0.0.1:{PUBLIC_PORT}/login/") if port_open(PUBLIC_PORT) else False,
        }
        print(json.dumps(report, indent=2))

    def stop(self):
        self.stop_nginx()
        for i in range(len(self.state.get("web_ports", []))):
            (STATE_DIR / f"web-{i}.stop").touch()
        deadline = time.time() + 60
        while time.time() < deadline:
            alive = [p for p in self.state.get("web_ports", []) if port_open(p)]
            if not alive:
                break
            time.sleep(0.5)
        for pid in self.state.get("web_pids") or []:
            if pid:
                subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
        kafka = self.state.get("kafka_pid")
        if (STATE_DIR / "kafka.stop").parent.is_dir():
            (STATE_DIR / "kafka.stop").touch()
            for _ in range(180):
                if not port_open(KAFKA_PORT):
                    break
                time.sleep(0.5)
        try:
            import pymysql
            conn = pymysql.connect(host="127.0.0.1", port=MYSQL_PORT, user="root",
                                   password=self.a3["password"], connect_timeout=5)
            with conn.cursor() as cur:
                cur.execute("SHUTDOWN")
            conn.close()
        except Exception as exc:  # noqa: BLE001
            print("mysql shutdown request:", exc)
        for _ in range(120):
            if not port_open(MYSQL_PORT):
                break
            time.sleep(0.5)
        print("stopped", json.dumps({"mysql": port_open(MYSQL_PORT), "kafka": port_open(KAFKA_PORT),
                                     "nginx": port_open(PUBLIC_PORT)}))


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("mysql", "kafka", "web", "nginx", "reload", "cluster", "start", "status", "stop", "topics"))
    parser.add_argument("--processes", type=int, default=2)
    args = parser.parse_args(argv)
    stack = Stack(args.processes)
    if args.action == "mysql":
        stack.start_mysql()
    elif args.action == "kafka":
        stack.start_kafka()
    elif args.action == "topics":
        stack.create_topics()
    elif args.action == "web":
        stack.start_web()
    elif args.action == "nginx":
        stack.start_nginx()
    elif args.action == "reload":
        stack.write_nginx()
        root = STATE_DIR / "nginx"
        subprocess.run([str(NGINX_HOME / "nginx.exe"), "-p", str(root) + "\\",
                        "-c", "conf/nginx.conf", "-s", "reload"], cwd=NGINX_HOME, timeout=30)
        print("nginx reloaded")
    elif args.action == "cluster":
        stack.stop_nginx()
        for i in range(8):
            (STATE_DIR / f"web-{i}.stop").touch()
        for _ in range(120):
            if not any(port_open(WEB_BASE_PORT + i) for i in range(8)):
                break
            time.sleep(0.5)
        stack.start_web(args.processes)
        stack.start_nginx()
        print("cluster ready", args.processes)
    elif args.action == "start":
        stack.start_mysql()
        stack.start_kafka()
        stack.create_topics()
        stack.start_web()
        stack.start_nginx()
    elif args.action == "status":
        stack.status()
    elif args.action == "stop":
        stack.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
