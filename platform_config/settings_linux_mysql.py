"""MySQL/Kafka Linux reverse-proxy profile for the deployment package."""
import os
from urllib.parse import urlsplit
from django.core.exceptions import ImproperlyConfigured
from .settings_mysql import *  # noqa: F403

SECRET_KEY = os.environ.get("ACCOUNTING_SECRET_KEY", "")
if len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 5 or SECRET_KEY.startswith("django-insecure-"):
    raise ImproperlyConfigured("Set a strong persistent ACCOUNTING_SECRET_KEY.")
origin = os.environ.get("ACCOUNTING_PUBLIC_ORIGIN", "")
try:
    parsed = urlsplit(origin)
    port = parsed.port
except ValueError as exc:
    raise ImproperlyConfigured("Invalid ACCOUNTING_PUBLIC_ORIGIN.") from exc
if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or
        parsed.password or parsed.path or parsed.query or parsed.fragment or
        origin != f"{parsed.scheme}://{parsed.netloc}" or "*" in parsed.netloc):
    raise ImproperlyConfigured("Set an exact http(s) origin, without a trailing slash.")
if not DRAFT_KAFKA_ENABLED or DRAFT_KAFKA_NAMESPACE != DATABASES["default"]["NAME"]:
    raise ImproperlyConfigured("Enable Kafka and match its namespace to the database name.")
DEBUG = False
ALLOWED_HOSTS = [parsed.hostname]
CSRF_TRUSTED_ORIGINS = [origin]
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = parsed.scheme == "https"
SESSION_COOKIE_SECURE = SECURE_SSL_REDIRECT
CSRF_COOKIE_SECURE = SECURE_SSL_REDIRECT
SECURE_HSTS_SECONDS = 31536000 if SECURE_SSL_REDIRECT else 0
WSGI_APPLICATION = "platform_config.wsgi.application"
