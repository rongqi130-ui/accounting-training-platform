"""Run a private Linux Waitress backend and drain HTTP on SIGTERM."""
import argparse
import os
import signal
from threading import Event, Thread

from .campus_drain import DrainGate
from .campus_runtime import validate_threads


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be 1..65535")
    validate_threads(args.threads)
    os.environ["DJANGO_SETTINGS_MODULE"] = "platform_config.settings_linux_mysql"
    from django.core.wsgi import get_wsgi_application
    from waitress import create_server

    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    gate = DrainGate(get_wsgi_application())
    server = create_server(
        gate, listen=f"127.0.0.1:{args.port}", threads=args.threads,
        connection_limit=200, max_request_body_size=3 * 1024 * 1024,
        trusted_proxy="127.0.0.1",
        trusted_proxy_headers={"x-forwarded-proto"},
        clear_untrusted_proxy_headers=True,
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
