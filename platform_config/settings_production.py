"""Production settings for the HTTPS reverse-proxy deployment."""
import os
import re
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from .settings import *  # noqa: F403


def required(name):
    value = os.environ.get(name, "")
    if not value or value != value.strip():
        raise ImproperlyConfigured(f"{name} must be set to a non-empty value without surrounding whitespace.")
    return value


def configured_path(name):
    path = Path(required(name))
    if not path.is_absolute():
        raise ImproperlyConfigured(f"{name} must be an absolute path.")
    return path.resolve()


DEBUG = False
SECRET_KEY = required("ACCOUNTING_SECRET_KEY")
if len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 5 or SECRET_KEY.startswith("django-insecure-"):
    raise ImproperlyConfigured("ACCOUNTING_SECRET_KEY must be a strong generated production secret.")

public_host = required("ACCOUNTING_PUBLIC_HOST").lower()
label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
if len(public_host) > 253 or not re.fullmatch(rf"{label}(?:\.{label})+", public_host):
    raise ImproperlyConfigured("ACCOUNTING_PUBLIC_HOST must be a fully qualified hostname without a scheme or port.")
ALLOWED_HOSTS = [public_host]
CSRF_TRUSTED_ORIGINS = [f"https://{public_host}"]

data_dir = configured_path("ACCOUNTING_DATA_DIR")
if not data_dir.is_dir():
    raise ImproperlyConfigured("ACCOUNTING_DATA_DIR must exist and be private to the application service.")
STATIC_ROOT = configured_path("ACCOUNTING_STATIC_ROOT")
if STATIC_ROOT == data_dir or STATIC_ROOT in data_dir.parents or data_dir in STATIC_ROOT.parents:
    raise ImproperlyConfigured("The static document root and private database directory must be disjoint.")
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": data_dir / "accounting.sqlite3",
        "OPTIONS": {"transaction_mode": "IMMEDIATE", "timeout": 10},
    }
}
INSTALLED_APPS = [*INSTALLED_APPS, "django.contrib.staticfiles"]  # noqa: F405
STATIC_URL = "/static/"

# The trusted proxy must replace this header, and the upstream must stay private.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 31536000
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

WSGI_APPLICATION = "platform_config.wsgi.application"
ASGI_APPLICATION = "platform_config.asgi.application"
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"service": {"format": "{asctime} {levelname} {name} {message}", "style": "{"}},
    "handlers": {"stderr": {"class": "logging.StreamHandler", "formatter": "service"}},
    "loggers": {"django": {"handlers": ["stderr"], "level": "WARNING", "propagate": False}},
}
