"""Explicit MySQL profile. Never fall back to another database on connection failure."""
import pymysql
from django.core.exceptions import ImproperlyConfigured

from .settings import *  # noqa: F403

pymysql.install_as_MySQLdb()


def required(key):
    value = os.environ.get("ACCOUNTING_MYSQL_" + key)
    if not value:
        raise ImproperlyConfigured(f"Missing ACCOUNTING_MYSQL_{key}")
    return value


DATABASES = {"default": {
    "ENGINE": "django.db.backends.mysql",
    "HOST": os.environ.get("ACCOUNTING_MYSQL_HOST", "127.0.0.1"),
    "PORT": int(os.environ.get("ACCOUNTING_MYSQL_PORT", "3306")),
    "NAME": required("DATABASE"),
    "USER": required("USER"),
    "PASSWORD": required("PASSWORD"),
    # Default 0 keeps the previous close-per-request behaviour; deployments opt in
    # explicitly so connection lifetime stays a stated capacity decision.
    "CONN_MAX_AGE": int(os.environ.get("ACCOUNTING_DB_CONN_MAX_AGE", "0")),
    "CONN_HEALTH_CHECKS": True,
    "OPTIONS": {
        "charset": "utf8mb4",
        "init_command": "SET sql_mode='STRICT_TRANS_TABLES,NO_ENGINE_SUBSTITUTION'",
        "isolation_level": "read committed",
        "connect_timeout": 5,
        "binary_prefix": True,
    },
    "TEST": {"CHARSET": "utf8mb4", "COLLATION": "utf8mb4_0900_bin"},
}}
