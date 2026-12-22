"""Waitress launcher for the isolated R2-NGINX verification stack.

Only used by tools/r2_nginx_verify.py. The wrapper adds harness-only test
hooks (hold a row lock, delay grading, drop a response after commit) without
changing application code or production behaviour.
"""
import argparse
import io
import json
import os
import threading
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "platform_config.settings_mysql")
    import django
    django.setup()
    from django.core.wsgi import get_wsgi_application
    from waitress import create_server

    application = get_wsgi_application()
    grade_control = Path(os.environ["R2_GRADE_CONTROL"]) if os.environ.get("R2_GRADE_CONTROL") else None
    grade_marker = Path(os.environ["R2_GRADE_MARKER"]) if os.environ.get("R2_GRADE_MARKER") else None
    drop_control = Path(os.environ["R2_DROP_CONTROL"]) if os.environ.get("R2_DROP_CONTROL") else None
    drop_marker = Path(os.environ["R2_DROP_MARKER"]) if os.environ.get("R2_DROP_MARKER") else None
    retry_marker = Path(os.environ["R2_RETRY_MARKER"]) if os.environ.get("R2_RETRY_MARKER") else None

    if retry_marker is not None:
        import teaching.dynamic_vouchers as vouchers_module
        import teaching.services as services_module

        original_retry = services_module.retry_sqlite_write
        marker_lock = threading.Lock()

        def record(entry):
            with marker_lock:
                with retry_marker.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

        def instrumented_retry(operation, *, busy):
            state = {"attempt": 0}

            def tracked():
                state["attempt"] += 1
                try:
                    result = operation()
                except Exception as exc:
                    args = getattr(exc, "args", ())
                    record({
                        "pid": os.getpid(), "attempt": state["attempt"], "event": "error",
                        "type": type(exc).__name__,
                        "code": args[0] if args and isinstance(args[0], int) else None,
                        "message": str(exc)[:160],
                    })
                    raise
                record({"pid": os.getpid(), "attempt": state["attempt"], "event": "success"})
                return result

            return original_retry(tracked, busy=busy)

        services_module.retry_sqlite_write = instrumented_retry
        vouchers_module.retry_sqlite_write = instrumented_retry

    if grade_control is not None:
        import teaching.dynamic_training as training
        original = training.grade_submission

        def delayed(user, book, task, snapshot):
            if grade_control.exists():
                if grade_marker is not None:
                    grade_marker.write_text(str(os.getpid()), encoding="utf-8")
                time.sleep(float(os.environ.get("R2_GRADE_DELAY", "1.5")))
            return original(user, book, task, snapshot)

        training.grade_submission = delayed

    def hold_lock(environ, start_response):
        from django.db import connection, transaction
        from teaching.models import AccountingBook

        book_id = environ.get("PATH_INFO", "").rstrip("/").rsplit("/", 1)[-1]
        marker = Path(os.environ["R2_HOLD_MARKER"])
        with transaction.atomic():
            AccountingBook.objects.select_for_update(of=("self",)).get(pk=book_id)
            with connection.cursor() as cursor:
                cursor.execute("SELECT CONNECTION_ID()")
                connection_id = cursor.fetchone()[0]
            marker.write_text(json.dumps({
                "pid": os.getpid(), "connection_id": connection_id, "book_id": book_id,
            }), encoding="utf-8")
            threading.Event().wait(600)
        start_response("200 OK", [("Content-Type", "text/plain")])
        return [b"released"]

    def wrapped(environ, start_response):
        path = environ.get("PATH_INFO", "")
        if path.startswith("/__r2_hold__/book/"):
            return hold_lock(environ, start_response)

        drop = (
            drop_control is not None and drop_control.exists()
            and environ.get("REQUEST_METHOD") == "POST"
            and path.startswith("/api/books/") and path.endswith("/vouchers/")
        )
        body = None
        if drop:
            length = int(environ.get("CONTENT_LENGTH") or 0)
            body = environ["wsgi.input"].read(length)
            environ["wsgi.input"] = io.BytesIO(body)
            environ["CONTENT_LENGTH"] = str(len(body))

        captured = {}

        def capture(status, headers, exc_info=None):
            captured["status"] = status
            captured["headers"] = headers
            return start_response(status, headers, exc_info)

        result = application(environ, capture)
        if not drop:
            return result
        payload = b"".join(result)
        close = getattr(result, "close", None)
        if close:
            close()
        status_code = int(captured.get("status", "500").split()[0])
        if status_code == 201:
            if drop_marker is not None:
                drop_marker.write_text(json.dumps({
                    "pid": os.getpid(), "path": path, "body": body.decode("utf-8"),
                    "status": status_code,
                }), encoding="utf-8")
            os._exit(1)
        start_response(captured.get("status", "500 Server Error"),
                       captured.get("headers", []))
        return [payload]

    server = create_server(
        wrapped, listen=f"127.0.0.1:{args.port}", threads=args.threads,
        connection_limit=200, max_request_body_size=3 * 1024 * 1024,
    )
    print(f"R2 waitress listening on 127.0.0.1:{args.port} pid={os.getpid()}", flush=True)
    server.run()


if __name__ == "__main__":
    main()
