"""Run a Linux Waitress backend behind a reverse proxy and drain HTTP on SIGTERM."""
import argparse
import ipaddress
import os
import signal
from threading import Event, Thread

from .campus_drain import DrainGate
from .campus_runtime import validate_threads
from .proxy_trust import parse_trusted_proxies, trusted_proxy_middleware


def format_listen(host, port):
    """Format a Waitress listen address, bracketing IPv6 literals."""
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--host", default="127.0.0.1",
        help="Interface to bind (default: 127.0.0.1; use 0.0.0.0 inside a container).",
    )
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument(
        "--trusted-proxy", default="127.0.0.1",
        help=(
            "Comma-separated proxy IP addresses or CIDR networks whose "
            "X-Forwarded-Proto and X-Forwarded-For headers are trusted "
            "(default: 127.0.0.1)."
        ),
    )
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("port must be 1..65535")
    try:
        ipaddress.ip_address(args.host)
    except ValueError:
        parser.error("host must be an IP address such as 127.0.0.1 or 0.0.0.0")
    try:
        args.trusted_networks = parse_trusted_proxies(args.trusted_proxy)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        validate_threads(args.threads)
    except ValueError as exc:
        parser.error(str(exc))
    return args


def main(argv=None):
    args = parse_args(argv)
    os.environ["DJANGO_SETTINGS_MODULE"] = "platform_config.settings_linux_mysql"
    from django.core.wsgi import get_wsgi_application
    from waitress import create_server

    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    gate = DrainGate(get_wsgi_application())
    application = trusted_proxy_middleware(
        gate, args.trusted_networks,
        trusted_proxy_headers=("x-forwarded-proto", "x-forwarded-for"),
    )
    server = create_server(
        application, listen=format_listen(args.host, args.port), threads=args.threads,
        connection_limit=200, max_request_body_size=3 * 1024 * 1024,
        clear_untrusted_proxy_headers=False,
    )
    runner = Thread(target=server.run, daemon=True)
    runner.start()
    try:
        while runner.is_alive() and not stop.wait(0.1):
            pass
        if not runner.is_alive():
            raise RuntimeError("Waitress event loop stopped unexpectedly")
        if not gate.drain(45):
            raise RuntimeError("HTTP drain timed out")
    finally:
        server.task_dispatcher.shutdown(timeout=5)
        server.close()


if __name__ == "__main__":
    main()
