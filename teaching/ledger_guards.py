"""Shared capacity and name guards for the dynamic ledger family (3B-2H-I1, F02/F03/F04).

One place for every ledger capacity constant and for the account-name rule, so
the whole-book services, the HTTP safety path and the book-initialization path
cannot drift apart. Nothing here touches the database: the guards are pure
functions over values the caller already holds, which keeps them usable from a
form, from a service and from a read path without repeating a query.

Storage sizes are measured the way Django's SQLite backend actually persists a
`JSONField`: `json.dumps(value, cls=encoder)` with the default `ensure_ascii`,
so non-ASCII text is stored escaped and the stored byte count is larger than a
compact UTF-8 dump. `json_storage_bytes` reproduces that exactly instead of
approximating it with `len(json.dumps(...).encode())` of a compact form.
"""
import json

from django.core.exceptions import ValidationError

from .models import CaseContent

# Account-name rule (D1-R2 §4). The byte ceiling is redundant while the
# character ceiling is 120 and the widest UTF-8 character is 4 bytes
# (120 × 4 == 480), so it can never fire first; it is kept as a backstop for a
# future change to the character ceiling.
MAX_ACCOUNT_NAME_CHARS = 120
MAX_ACCOUNT_NAME_UTF8_BYTES = 480

# Snapshot storage ceilings (D1-R2 §6). Measured on the stored bytes, not on the
# Python character count and not on a compact JSON dump.
MAX_ACCOUNTS_STORAGE_BYTES = 4 * 1024 * 1024
MAX_SNAPSHOT_STORAGE_BYTES = 8 * 1024 * 1024

# Public error body ceiling (D1-R2 §8.6).
MAX_ERROR_BODY_BYTES = 16 * 1024

# Snapshot fields that carry unbounded JSON and therefore need protection.
SNAPSHOT_FIELDS = ("company", "accounts", "opening_balances", "transactions",
                   "source_documents")

# Stable reason identifiers. An unrecognised internal reason must fall back to a
# generic safe message rather than leak the original text (D1-R2 §8.4).
REASON_CODES = {
    "not_a_list", "invalid_account_row", "invalid_code", "duplicate_code",
    "missing_name", "name_too_long", "invalid_kind", "invalid_side",
    "unknown_parent", "self_parent", "cycle", "invalid_opening",
    "unbalanced_opening", "replaced_between_reads",
}

NAME_REASON_CODES = ("blank", "invalid_unicode", "too_many_chars", "too_many_bytes")


def json_storage_bytes(value, field):
    """Bytes Django's SQLite backend stores for one `JSONField` value.

    `django.db.backends.base.operations.adapt_json_value` calls
    `json.dumps(value, cls=encoder)` without `ensure_ascii=False`, so the stored
    text is ASCII-escaped and `len(stored.encode("utf-8"))` equals the number of
    stored characters. Reproducing that call keeps prediction and reality equal.
    """
    encoder = CaseContent._meta.get_field(field).encoder
    return len(json.dumps(value, cls=encoder).encode("utf-8"))


def snapshot_storage_bytes(values):
    """`{field: bytes}` plus the total for the five protected fields."""
    per_field = {field: json_storage_bytes(values.get(field), field)
                 for field in SNAPSHOT_FIELDS}
    return per_field, sum(per_field.values())


def check_account_name(name):
    """Return a `NAME_REASON_CODES` value for an invalid name, or `None`.

    Blank is checked first so an all-space name reports `blank` rather than a
    length reason. `UnicodeEncodeError` is caught here: a lone surrogate cannot
    be stored, and letting it escape would turn invalid input into a 500.
    """
    if not isinstance(name, str) or not name.strip():
        return "blank"
    try:
        encoded = name.encode("utf-8")
    except UnicodeEncodeError:
        return "invalid_unicode"
    if len(name) > MAX_ACCOUNT_NAME_CHARS:
        return "too_many_chars"
    if len(encoded) > MAX_ACCOUNT_NAME_UTF8_BYTES:
        return "too_many_bytes"
    return None


def account_name_problem(accounts):
    """First offending account code and reason for a raw `accounts` list.

    Returns `None` when every row carries an acceptable name, `("", reason)` when
    the container itself is unusable, and `(code, reason)` otherwise. Names are
    never rewritten, trimmed or truncated: the caller rejects, and historical
    data stays exactly as stored.
    """
    if not isinstance(accounts, list):
        return "", "not_a_list"
    for row in accounts:
        if not isinstance(row, dict):
            return "", "invalid_account_row"
        reason = check_account_name(row.get("name"))
        if reason is not None:
            code = row.get("code")
            return (code if isinstance(code, str) else ""), reason
    return None


def check_snapshot_storage(values):
    """Capacity verdict for one snapshot payload.

    Returns `(scope, limit, actual)` for the first exceeded ceiling, or `None`.
    `accounts` is tested first so a snapshot over both ceilings always reports
    `snapshot_accounts` (D1-R2 §6.4).
    """
    per_field, total = snapshot_storage_bytes(values)
    if per_field["accounts"] > MAX_ACCOUNTS_STORAGE_BYTES:
        return "snapshot_accounts", MAX_ACCOUNTS_STORAGE_BYTES, per_field["accounts"]
    if total > MAX_SNAPSHOT_STORAGE_BYTES:
        return "snapshot_total", MAX_SNAPSHOT_STORAGE_BYTES, total
    return None


def storage_capacity_error(scope, limit, actual, *, code="invalid_book_source"):
    """Structured refusal for a snapshot that would exceed a storage ceiling.

    Raised on the write path, where `invalid_book_source` is the established
    error code, and reused by the read path through the caller's own error.
    """
    labels = {"snapshot_accounts": "科目数据", "snapshot_total": "快照总量"}
    noun = labels.get(scope, "数据")
    return ValidationError(
        f"{noun} {actual} 字节超过上限 {limit} 字节。", code=code,
        params={"scope": scope, "limit": limit, "actual": actual},
    )


__all__ = [
    "MAX_ACCOUNT_NAME_CHARS", "MAX_ACCOUNT_NAME_UTF8_BYTES",
    "MAX_ACCOUNTS_STORAGE_BYTES", "MAX_SNAPSHOT_STORAGE_BYTES",
    "MAX_ERROR_BODY_BYTES", "SNAPSHOT_FIELDS", "REASON_CODES", "NAME_REASON_CODES",
    "json_storage_bytes", "snapshot_storage_bytes", "check_account_name",
    "account_name_problem", "check_snapshot_storage", "storage_capacity_error",
]
