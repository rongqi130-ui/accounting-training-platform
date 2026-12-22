"""Run Waitress on the explicitly configured campus HTTP interface."""
import argparse
import os
from pathlib import Path
from threading import Thread
import time

from .campus_runtime import parse_address, validate_threads
from .campus_drain import DrainGate


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--stop-file", type=Path)
    parser.add_argument("--bind-address", help="Internal loopback listener behind Nginx")
    args = parser.parse_args(argv)
    try:
        host, port = parse_address(os.environ.get("ACCOUNTING_CAMPUS_ADDRESS", ""))
        if args.bind_address is not None:
            host, port = parse_address(args.bind_address)
            if host != "127.0.0.1":
                raise ValueError("Proxy backend must bind to 127.0.0.1.")
        validate_threads(args.threads)
    except ValueError as exc:
        parser.error(str(exc))
    os.environ["DJANGO_SETTINGS_MODULE"] = "platform_config.settings_campus_mysql"
    from django.core.wsgi import get_wsgi_application
    from waitress import create_server, serve

    application = get_wsgi_application()
    options = dict(
        listen=f"{host}:{port}",
        threads=args.threads,
        # Waitress defaults to 100 connections; a 100-user campus load keeps a
        # connection per browser, so a single reconnect would push the server
        # over the limit and stall requests.  Keep headroom for that.
        connection_limit=200,
        clear_untrusted_proxy_headers=True,
        max_request_body_size=3 * 1024 * 1024,
    )
    if args.stop_file is None:
        serve(application, **options)
        return
    gate = DrainGate(application)
    server = create_server(gate, **options)
    runner = Thread(target=server.run, daemon=True)
    runner.start()
    print(f"Campus HTTP serving on {host}:{port}", flush=True)
    try:
        while runner.is_alive() and not args.stop_file.exists():
            time.sleep(0.1)
        if not runner.is_alive():
            raise RuntimeError("Waitress event loop stopped unexpectedly")
        if not gate.drain(45):
            raise RuntimeError("HTTP drain timed out; requests may need retry")
        # All admitted application work and response iteration have completed.
        print("HTTP application requests drained", flush=True)
    finally:
        server.task_dispatcher.shutdown(timeout=5)
        server.close()


if __name__ == "__main__":
    main()
