"""Campus HTTP profile with explicit MySQL and Kafka settings."""
from django.core.exceptions import ImproperlyConfigured

from .settings_mysql import *  # noqa: F403
from .campus_runtime import parse_address

try:
    campus_host, _ = parse_address(os.environ.get("ACCOUNTING_CAMPUS_ADDRESS", ""))  # noqa: F405
except ValueError as exc:
    raise ImproperlyConfigured("ACCOUNTING_CAMPUS_ADDRESS must specify IPv4:port.") from exc

if not os.environ.get("ACCOUNTING_SECRET_KEY"):  # noqa: F405
    raise ImproperlyConfigured("ACCOUNTING_SECRET_KEY must persist across service restarts.")
if not DRAFT_KAFKA_ENABLED or not DRAFT_KAFKA_NAMESPACE:  # noqa: F405
    raise ImproperlyConfigured("Campus operation requires Kafka and an explicit namespace.")
if DRAFT_KAFKA_NAMESPACE != DATABASES["default"]["NAME"]:  # noqa: F405
    raise ImproperlyConfigured("Campus Kafka namespace must match the database name.")

DEBUG = False
ALLOWED_HOSTS = [campus_host]
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
WSGI_APPLICATION = "platform_config.wsgi.application"
