"""Classify database lock contention without importing application models."""
from django.db import OperationalError, connection

MYSQL_DEADLOCK = 1213
MYSQL_LOCK_WAIT_TIMEOUT = 1205


def mysql_error_code(error):
    args = getattr(error, "args", ())
    return args[0] if args and type(args[0]) is int else None


def is_mysql_deadlock(error):
    return (
        connection.vendor == "mysql"
        and isinstance(error, OperationalError)
        and mysql_error_code(error) == MYSQL_DEADLOCK
    )


def is_lock_contention(error):
    """Return True for MySQL deadlock/lock-wait timeout and SQLite busy errors."""
    if not isinstance(error, OperationalError):
        return False
    if connection.vendor == "mysql":
        return mysql_error_code(error) in (MYSQL_DEADLOCK, MYSQL_LOCK_WAIT_TIMEOUT)
    text = str(error)
    return "database is locked" in text or "database table is locked" in text
