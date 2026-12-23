import os
from pathlib import Path

from django.core.management.utils import get_random_secret_key

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ.get("ACCOUNTING_SECRET_KEY") or get_random_secret_key()
DEBUG = os.environ.get("ACCOUNTING_DEBUG") == "1"
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"]
ROOT_URLCONF = "platform_config.urls"

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "teaching",
    "basic_accounting",
    "finance_roles",
    "practice",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "platform_config.ip_access.ip_access_middleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "platform_config.db_busy.DatabaseBusyMiddleware",
]
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "practice.access.navigation",
            "teaching.resource_views.navigation",
    ]},
}]

DATABASES = {"default": {
    "ENGINE": "django.db.backends.sqlite3",
    "NAME": BASE_DIR / "db.sqlite3",
    "OPTIONS": {"transaction_mode": "IMMEDIATE"},
}}
LANGUAGE_CODE = "zh-hans"
TIME_ZONE = "Asia/Shanghai"
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "login"

# Explicit opt-in; each database must have its own Kafka namespace.
DRAFT_KAFKA_ENABLED = os.environ.get("ACCOUNTING_DRAFT_KAFKA") == "1"
DRAFT_KAFKA_SERVERS = os.environ.get("ACCOUNTING_KAFKA_SERVERS", "127.0.0.1:9092")
DRAFT_KAFKA_NAMESPACE = os.environ.get("ACCOUNTING_KAFKA_NAMESPACE", "")

# Optional client-IP access control (disabled unless explicitly configured).
# Comma-separated IP addresses or CIDR networks; empty means no restriction.
# ACCOUNTING_TRUSTED_CLIENT_PROXIES lists proxies whose X-Forwarded-For is trusted.
IP_ALLOWED_CLIENTS = os.environ.get("ACCOUNTING_ALLOWED_CLIENT_IPS", "")
IP_DENIED_CLIENTS = os.environ.get("ACCOUNTING_DENIED_CLIENT_IPS", "")
IP_TRUSTED_PROXIES = os.environ.get("ACCOUNTING_TRUSTED_CLIENT_PROXIES", "127.0.0.1,::1")
