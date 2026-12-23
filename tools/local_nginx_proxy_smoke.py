"""Local smoke test for the Nginx reverse proxy + dual Waitress topology.

Runs entirely on the developer machine with an isolated SQLite demo state:

* two Waitress backends on 127.0.0.1:<backend1>/<backend2> using the same
  trusted-proxy middleware and drain gate as ``platform_config.serve_linux``;
* a real Nginx 1.26.x instance mirroring ``deploy/linux/prod/nginx-campus.conf``
  (round-robin upstream, ``proxy_next_upstream error timeout``, no
  ``non_idempotent``);
* the real ``python -m platform_config.serve_linux`` CLI pointed at an
  unreachable MySQL port to verify ``/healthz`` 200 and ``/readyz`` 503.

Checks: health endpoints, round-robin distribution, failover after stopping one
backend, recovery after restart, login page through the proxy and database-down
readiness behaviour.  No production files, databases or services are touched.

Usage:
    python tools/local_nginx_proxy_smoke.py --nginx <path-to-nginx.exe>
"""
import argparse
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

BACKEND_LAUNCHER = r"""
import os, sys
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "platform_config.settings_demo")
from threading import Thread
from django.core.wsgi import get_wsgi_application
from waitress import create_server
from platform_config.campus_drain import DrainGate
from platform_config.proxy_trust import parse_trusted_proxies, trusted_proxy_middleware

port = int(sys.argv[1])
gate = DrainGate(get_wsgi_application())
app = trusted_proxy_middleware(gate, parse_trusted_proxies("127.0.0.1"))
server = create_server(
    app, listen="127.0.0.1:%d" % port, threads=4, connection_limit=200,
    max_request_body_size=3 * 1024 * 1024, clear_untrusted_proxy_headers=False,
)
server.run()
"""

NGINX_CONF = """worker_processes 1;
error_log logs/error.log warn;
pid logs/nginx.pid;

events { worker_connections 256; }

http {
    access_log logs/access.log;
    client_body_temp_path temp/client_body;
    proxy_temp_path temp/proxy;
    fastcgi_temp_path temp/fastcgi;
    uwsgi_temp_path temp/uwsgi;
    scgi_temp_path temp/scgi;
    default_type application/octet-stream;

    upstream accounting_local_backend {
        server 127.0.0.1:__PORT1__ max_fails=1 fail_timeout=2s;
        server 127.0.0.1:__PORT2__ max_fails=1 fail_timeout=2s;
        keepalive 32;
    }

    server {
        listen 127.0.0.1:__FRONT__;
        server_name 127.0.0.1;
        client_max_body_size 3m;

        location / {
            proxy_pass http://accounting_local_backend;
            proxy_http_version 1.1;
            proxy_next_upstream error timeout;
            proxy_connect_timeout 5s;
            proxy_send_timeout 65s;
            proxy_read_timeout 65s;
            proxy_set_header Host $http_host;
            proxy_set_header X-Forwarded-Proto $scheme;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header Connection "";
            add_header X-Upstream $upstream_addr always;
        }
    }
}
"""


def wait_for_port(port, timeout=20.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket() as sock:
            sock.settimeout(0.3)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.1)
    return False


def wait_for_port_closed(port, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket() as sock:
            sock.settimeout(0.3)
            if sock.connect_ex(("127.0.0.1", port)) != 0:
                return True
        time.sleep(0.1)
    return False


def request(url, method="GET", headers=None, timeout=10):
    req = urllib.request.Request(url, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers)


def stop_process(proc):
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nginx", required=True, help="Path to nginx.exe / nginx binary")
    parser.add_argument("--backend1", type=int, default=18001)
    parser.add_argument("--backend2", type=int, default=18002)
    parser.add_argument("--front", type=int, default=18444)
    parser.add_argument("--linux-cli-port", type=int, default=18003)
    parser.add_argument("--ip-acl-port", type=int, default=18004)
    args = parser.parse_args()

    nginx = Path(args.nginx).resolve()
    if not nginx.exists():
        raise SystemExit(f"nginx binary not found: {nginx}")
    for port in (args.backend1, args.backend2, args.front, args.linux_cli_port, args.ip_acl_port):
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                raise SystemExit(f"port {port} is already in use")

    work = Path(tempfile.mkdtemp(prefix="accounting-proxy-smoke-"))
    state = work / "demo-state"
    nginx_prefix = work / "nginx"
    (nginx_prefix / "conf").mkdir(parents=True)
    (nginx_prefix / "logs").mkdir()
    (nginx_prefix / "temp").mkdir()
    env = dict(os.environ, TEACHING_DEMO_STATE=str(state), PYTHONUNBUFFERED="1")
    processes = []
    failures = []

    def check(name, condition, detail=""):
        print(("PASS " if condition else "FAIL ") + name + (f" [{detail}]" if detail else ""))
        if not condition:
            failures.append(name)

    try:
        subprocess.run(
            [sys.executable, "manage.py", "migrate", "--noinput",
             "--settings=platform_config.settings_demo"],
            cwd=ROOT, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
        )

        backends = {}
        for name, port in (("b1", args.backend1), ("b2", args.backend2)):
            log = open(work / f"{name}.log", "w", encoding="utf-8")
            proc = subprocess.Popen(
                [sys.executable, "-c", BACKEND_LAUNCHER, str(port)],
                cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
            )
            processes.append(proc)
            backends[name] = (port, proc, log)
        for name, (port, proc, _log) in backends.items():
            if not wait_for_port(port):
                raise RuntimeError(f"backend {name} did not start on {port}")
            status, body, _ = request(f"http://127.0.0.1:{port}/healthz")
            check(f"backend {name} direct /healthz", status == 200 and body.strip() == b"ok")

        (nginx_prefix / "conf" / "nginx.conf").write_text(
            NGINX_CONF.replace("__PORT1__", str(args.backend1)).replace("__PORT2__", str(args.backend2)).replace("__FRONT__", str(args.front)),
            encoding="ascii",
        )
        nginx_log = open(work / "nginx-stdout.log", "w", encoding="utf-8")
        nginx_proc = subprocess.Popen(
            [str(nginx), "-p", str(nginx_prefix) + os.sep, "-c", "conf/nginx.conf"],
            cwd=nginx.parent, stdout=nginx_log, stderr=subprocess.STDOUT,
        )
        processes.append(nginx_proc)
        if not wait_for_port(args.front):
            raise RuntimeError("nginx did not start: " + (work / "nginx-stdout.log").read_text(errors="replace"))

        front = f"http://127.0.0.1:{args.front}"
        status, body, _ = request(front + "/healthz")
        check("nginx /healthz 200", status == 200 and body.strip() == b"ok")
        status, body, _ = request(front + "/readyz")
        check("nginx /readyz 200", status == 200 and body.strip() == b"ready")
        status, body, _ = request(front + "/login/")
        check("nginx /login/ 200", status == 200 and b"password" in body.lower())

        seen = []
        for _ in range(8):
            status, _body, headers = request(front + "/healthz")
            if status == 200:
                seen.append(headers.get("X-Upstream", "").strip())
        check("round-robin reaches both backends",
              f"127.0.0.1:{args.backend1}" in seen and f"127.0.0.1:{args.backend2}" in seen,
              ",".join(seen))

        port2, proc2, log2 = backends["b2"]
        stop_process(proc2)
        log2.close()
        wait_for_port_closed(port2)
        statuses, upstreams = [], []
        for _ in range(4):
            status, _body, headers = request(front + "/login/")
            statuses.append(status)
            upstreams.append(headers.get("X-Upstream", "").strip())
        check("failover keeps serving after one backend stops",
              all(s == 200 for s in statuses)
              and all(f"127.0.0.1:{args.backend1}" in u for u in upstreams),
              f"status={statuses} upstream={upstreams}")

        log2b = open(work / "b2-restart.log", "w", encoding="utf-8")
        proc2b = subprocess.Popen(
            [sys.executable, "-c", BACKEND_LAUNCHER, str(port2)],
            cwd=ROOT, env=env, stdout=log2b, stderr=subprocess.STDOUT,
        )
        processes.append(proc2b)
        backends["b2"] = (port2, proc2b, log2b)
        wait_for_port(port2)
        time.sleep(2.6)  # let fail_timeout expire so nginx re-admits the backend
        seen = []
        for _ in range(8):
            status, _body, headers = request(front + "/healthz")
            if status == 200:
                seen.append(headers.get("X-Upstream", "").strip())
        check("restarted backend returns to rotation",
              f"127.0.0.1:{args.backend1}" in seen and f"127.0.0.1:{port2}" in seen,
              ",".join(seen))

        # Real serve_linux CLI with an unreachable MySQL port: liveness must stay
        # 200, readiness must report 503, and the CIDR trusted-proxy option parses.
        cli_env = dict(
            env,
            ACCOUNTING_SECRET_KEY="local-smoke-" + "0123456789abcdef" * 4,
            ACCOUNTING_PUBLIC_ORIGIN=f"http://127.0.0.1:{args.linux_cli_port}",
            ACCOUNTING_DRAFT_KAFKA="1",
            ACCOUNTING_KAFKA_NAMESPACE="smoke_proxy",
            ACCOUNTING_MYSQL_HOST="127.0.0.1",
            ACCOUNTING_MYSQL_PORT="1",
            ACCOUNTING_MYSQL_DATABASE="smoke_proxy",
            ACCOUNTING_MYSQL_USER="unused",
            ACCOUNTING_MYSQL_PASSWORD="unused",
        )
        cli_log = open(work / "serve_linux.log", "w", encoding="utf-8")
        cli_proc = subprocess.Popen(
            [sys.executable, "-m", "platform_config.serve_linux",
             "--port", str(args.linux_cli_port), "--threads", "2",
             "--trusted-proxy", "127.0.0.1,10.42.0.0/16"],
            cwd=ROOT, env=cli_env, stdout=cli_log, stderr=subprocess.STDOUT,
        )
        processes.append(cli_proc)
        if not wait_for_port(args.linux_cli_port):
            raise RuntimeError("serve_linux did not start: " + (work / "serve_linux.log").read_text(errors="replace"))
        base = f"http://127.0.0.1:{args.linux_cli_port}"
        status, body, _ = request(base + "/healthz")
        check("serve_linux /healthz 200 without database", status == 200 and body.strip() == b"ok")
        status, body, _ = request(base + "/readyz")
        check("serve_linux /readyz 503 with database down",
              status == 503 and body.strip() == b"unavailable", f"status={status}")

        # Optional client-IP access restriction: with an allow-list that excludes
        # loopback, ordinary pages are 403 while health probes stay reachable.
        acl_env = dict(
            cli_env,
            ACCOUNTING_PUBLIC_ORIGIN=f"http://127.0.0.1:{args.ip_acl_port}",
            ACCOUNTING_ALLOWED_CLIENT_IPS="203.0.113.5",
        )
        acl_log = open(work / "serve_linux_acl.log", "w", encoding="utf-8")
        acl_proc = subprocess.Popen(
            [sys.executable, "-m", "platform_config.serve_linux",
             "--port", str(args.ip_acl_port), "--threads", "2"],
            cwd=ROOT, env=acl_env, stdout=acl_log, stderr=subprocess.STDOUT,
        )
        processes.append(acl_proc)
        if not wait_for_port(args.ip_acl_port):
            raise RuntimeError("serve_linux IP-ACL instance did not start: " +
                               (work / "serve_linux_acl.log").read_text(errors="replace"))
        acl_base = f"http://127.0.0.1:{args.ip_acl_port}"
        status, body, _ = request(acl_base + "/healthz")
        check("IP allow-list still exposes /healthz", status == 200 and body.strip() == b"ok")
        status, body, _ = request(acl_base + "/login/")
        check("IP allow-list returns 403 for unlisted client",
              status == 403 and body.strip() == b"Forbidden", f"status={status}")
    finally:
        if nginx.exists() and (nginx_prefix / "logs" / "nginx.pid").exists():
            subprocess.run(
                [str(nginx), "-p", str(nginx_prefix) + os.sep, "-c", "conf/nginx.conf", "-s", "quit"],
                cwd=nginx.parent, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            time.sleep(1.0)
        for proc in reversed(processes):
            stop_process(proc)
        shutil.rmtree(work, ignore_errors=True)

    if failures:
        print(f"FAILED: {len(failures)} check(s): {', '.join(failures)}")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
