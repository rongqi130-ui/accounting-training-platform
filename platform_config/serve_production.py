"""Serve the production WSGI app on the private local proxy upstream."""
import argparse


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("--port must be between 1024 and 65535")

    from waitress import serve

    from .wsgi import application

    serve(
        application,
        listen=f"127.0.0.1:{args.port}",
        threads=4,
        trusted_proxy="127.0.0.1",
        trusted_proxy_headers={"x-forwarded-proto"},
        clear_untrusted_proxy_headers=True,
        max_request_body_size=3 * 1024 * 1024,
    )


if __name__ == "__main__":
    main()
