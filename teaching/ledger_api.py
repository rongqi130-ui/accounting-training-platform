"""HTTP safety layer for the dynamic ledger family (3B-2H-I1, F05–F09).

This module owns everything the three ledger services must not know about:
guarded snapshot reads, request-parameter guards, the HTTP error vocabulary and
the response bytes. It deliberately registers no URL and defines no view, so the
public service contracts stay untouched and H-I2 can add routing on top.

Two rules shape the design:

* **Authorization comes first.** `read_snapshot_guarded` only accepts a book the
  caller already authorized; it never takes a raw `book_id`.
* **A failed guard never loads the payload.** The capacity probe reads only
  stored byte counts, and the follow-up read repeats both ceilings as SQL
  predicates, so a snapshot replaced between the two statements cannot reach
  Python.
"""
import json

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.http import HttpResponse
from django.utils.cache import patch_vary_headers

from . import dynamic_ledgers as ledgers
from .ledger_guards import (
    MAX_ACCOUNTS_STORAGE_BYTES, MAX_ERROR_BODY_BYTES, MAX_SNAPSHOT_STORAGE_BYTES,
    NAME_REASON_CODES, REASON_CODES, SNAPSHOT_FIELDS, account_name_problem, check_snapshot_storage,
)

# The account-name rule reports its own vocabulary (`NAME_REASON_CODES`) through
# the same `ledger_snapshot_damaged` code, so the public whitelist is the union.
# R2-F01: `blank` / `invalid_unicode` / `too_many_chars` / `too_many_bytes` are
# approved, stable, non-sensitive identifiers and must stay publishable.
PUBLIC_REASON_CODES = frozenset(REASON_CODES) | frozenset(NAME_REASON_CODES)

# ---------------------------------------------------------------- constants

# Request guards (F07). The query-string ceiling is enforced before Django
# parses a QueryDict, so an oversized string is never expanded into a dict.
MAX_QUERY_STRING_BYTES = 4096
MAX_PARAM_VALUE_CHARS = 256
KNOWN_PARAMS = ("account_code", "start_date", "end_date")
PARAMS_BY_KIND = {
    "account": ("account_code", "start_date", "end_date"),
    "general": ("start_date", "end_date"),
    "trial": ("start_date", "end_date"),
}

# Every ledger capacity scope maps to 422 (F08). 413 stays reserved for a real
# oversized request body, which this layer never produces.
CAPACITY_STATUS = 422
SCOPE_LIMITS = {
    "snapshot_accounts": MAX_ACCOUNTS_STORAGE_BYTES,
    "snapshot_total": MAX_SNAPSHOT_STORAGE_BYTES,
    "response": ledgers.MAX_GL_RESPONSE_BYTES,
    "accounts": ledgers.MAX_GL_ACCOUNTS,
    "depth": ledgers.MAX_ACCOUNT_DEPTH,
    "vouchers": ledgers.MAX_LEDGER_VOUCHERS,
    "lines": ledgers.MAX_LEDGER_LINES,
    "entries": ledgers.MAX_LEDGER_ENTRIES,
}
SCOPE_LABELS = {
    "snapshot_accounts": "科目数组",
    "snapshot_total": "快照总量",
    "response": "响应体",
    "accounts": "科目数量",
    "depth": "科目层级",
    "vouchers": "凭证",
    "lines": "分录行",
    "entries": "明细行",
}

MESSAGES = {
    "not_authenticated": "登录已失效，请重新登录。",
    "book_not_found": "账套不存在或无权访问。",
    "method_not_allowed": "仅支持 GET 请求。",
    "invalid_parameters": "请求参数有误。",
    "account_code_invalid": "请提供账套内的科目编码。",
    "account_not_found": "该账套内不存在此科目编码。",
    "account_not_postable": "父级科目不可直接查询，请选择末级科目。",
    "date_invalid": "请输入有效的日期。",
    "date_out_of_period": "查询日期超出账套会计期间。",
    "date_range_invalid": "查询开始日期不能晚于结束日期。",
    "book_snapshot_missing": "该账套缺少必要的内容数据。",
    "ledger_snapshot_damaged": "账套内容数据异常，请联系管理员。",
    "ledger_damaged_voucher": "该账套存在无法识别的问题凭证。",
    "ledger_unbalanced_voucher": "该账套存在问题凭证。",
    "ledger_overflow": "该账套金额超出系统处理范围。",
    "ledger_internal_inconsistency": "账簿核算结果校验未通过。",
    "ledger_capacity_exceeded": "本次查询超出系统处理能力。",
    "internal_error": "服务器内部错误，请稍后重试。",
}

# Service error code -> (HTTP status, public code). A capacity error is
# re-expressed as 422; the code string is never renamed.
#
# 3B-2H-A-R1 (F01): the four guard-level codes are registered here as well.
# They used to live only in `MESSAGES`, which meant `error_response()` found no
# registered status for them and fell back to whatever `status` the caller
# passed — a directly constructed `LedgerApiError(200, "book_not_found")` could
# publish 200. This table is now the single source of truth for the status of
# every public code; nothing else may carry a parallel mapping.
ERROR_STATUS = {
    "not_authenticated": (401, "not_authenticated"),
    "book_not_found": (404, "book_not_found"),
    "method_not_allowed": (405, "method_not_allowed"),
    "invalid_parameters": (400, "invalid_parameters"),
    "account_code_invalid": (400, "account_code_invalid"),
    "account_not_found": (400, "account_not_found"),
    "account_not_postable": (422, "account_not_postable"),
    "date_invalid": (400, "date_invalid"),
    "date_out_of_period": (400, "date_out_of_period"),
    "date_range_invalid": (400, "date_range_invalid"),
    "book_snapshot_missing": (500, "book_snapshot_missing"),
    "ledger_snapshot_damaged": (500, "ledger_snapshot_damaged"),
    "ledger_damaged_voucher": (500, "ledger_damaged_voucher"),
    "ledger_unbalanced_voucher": (500, "ledger_unbalanced_voucher"),
    "ledger_capacity_exceeded": (CAPACITY_STATUS, "ledger_capacity_exceeded"),
    "ledger_overflow": (500, "ledger_overflow"),
    "ledger_internal_inconsistency": (500, "ledger_internal_inconsistency"),
}

# Public `params` whitelist with strict types (F08). `int` means an exact int:
# a bool is rejected rather than accepted as 1.
#
# 3B-2H-I1-R2 (F01): a 500-class error publishes the minimum diagnostic only.
# `ledger_unbalanced_voucher` therefore exposes no amount, no difference and no
# voucher identity, and `ledger_overflow` exposes no boundary amount. The two
# capacity-ish codes below are the ones whose numbers are *counts* (bytes, rows,
# accounts, entries), not accounting amounts, so they keep `limit`/`actual`.
PARAM_SCHEMA = {
    "ledger_capacity_exceeded": {
        "scope": ("str", set(SCOPE_LIMITS)),
        "limit": ("int", None),
        "actual": ("int", None),
        "end": ("date_or_null", None),
        "truncated": ("bool", None),
        "label": ("str", set(SCOPE_LABELS.values())),
    },
    "date_out_of_period": {
        "start_date": ("date_or_null", None),
        "end_date": ("date_or_null", None),
        "period_start": ("date", None),
        "period_end": ("date", None),
    },
    "ledger_snapshot_damaged": {"reason_code": ("str", PUBLIC_REASON_CODES)},
    "ledger_damaged_voucher": {
        "reason_code": ("str", PUBLIC_REASON_CODES),
        "position": ("int", None),
        "limit": ("int", None),
        "actual": ("int", None),
    },
}

# Codes whose public body is reduced to `code` + fixed message + `field` only.
# An empty dict means "no public params at all", which also prevents a future
# edit from quietly re-adding a sensitive key.
NO_PUBLIC_PARAMS = frozenset({"ledger_unbalanced_voucher", "ledger_overflow",
                              "ledger_internal_inconsistency"})

# 500-class codes may only carry params that are explicitly safety-classified.
# Anything not listed here is dropped before serialisation (F01).
MINIMAL_DIAGNOSTIC_CODES = frozenset({"ledger_snapshot_damaged", "ledger_damaged_voucher"})

# ---------------------------------------------------------------- field allowlist
#
# 3B-2H-I2 (F01-A): the `field` key is part of the public contract, so it must be
# drawn from a closed vocabulary instead of echoing whatever the service (or a
# caller-built `LedgerApiError`) put there. The set below is every field name the
# three ledger services actually raise: `dynamic_ledgers.error(...)` only uses
# `book`, `account_code`, `start_date` and `end_date` (verified by grep over the
# module), and the request-parameter guards additionally use `fields` per-key
# names from `KNOWN_PARAMS`. Anything else becomes `None` rather than being
# reflected — that closes the path/SQL/HTML/long-string echo reported in
# 3B-2H-I1-R2-A §3.6.
PUBLIC_FIELD_NAMES = frozenset({
    "book",          # whole-book scope: capacity, damage, closure, voucher faults
    "account_code",  # account-ledger target
    "start_date",
    "end_date",
    "parameters",    # request-level guard failures carry no per-field detail
})

# Per-key names a request-parameter error may name inside `fields`. These are the
# only keys the guards ever inspect; a caller-supplied key is dropped.
PUBLIC_FIELDS_KEYS = frozenset(KNOWN_PARAMS)

# Fixed code/message pairs a nested `fields` entry may carry. The nested text is
# product-authored, so a closed table prevents an injected sentence from
# reaching the client.
PUBLIC_FIELDS_DETAIL = {
    "duplicate_parameter": "参数 {name} 重复提供。",
    "value_too_long": "参数 {name} 超出长度上限。",
}


def public_field(field):
    """Map a service field key to the public vocabulary, or `None`."""
    if isinstance(field, str) and field in PUBLIC_FIELD_NAMES:
        return field
    return None


def sanitize_fields(fields):
    """Closed projection of the nested `fields` diagnostic.

    Only registered parameter keys survive, only for the two registered detail
    kinds, and the message is rebuilt from the fixed table rather than copied —
    so neither an arbitrary key, an arbitrary value nor an arbitrary sentence
    can be echoed.
    """
    if not isinstance(fields, dict):
        return None
    clean = {}
    for name in PUBLIC_FIELDS_KEYS:
        if name not in fields:
            continue
        detail = fields[name]
        if not isinstance(detail, dict):
            continue
        kind = detail.get("code")
        template = PUBLIC_FIELDS_DETAIL.get(kind) if isinstance(kind, str) else None
        if template is None:
            continue
        clean[name] = {"code": kind, "message": template.format(name=name)}
    return clean or None

_DATE_LENGTH = 10
# Exact fragments, checked in order. The tail of the table covers the
# account-name rule: `ledger_guards` renders those reasons as
# `科目名称无效：<code>。`, so the identifier itself must also be matchable —
# without these entries a legitimate, already-approved name reason would be
# dropped from the public body (R2-F01).
_PUBLIC_REASON_BY_FRAGMENT = {
    "科目表不是列表": "not_a_list",
    "科目行不是对象": "invalid_account_row",
    "科目编码无效": "invalid_code",
    "科目编码重复": "duplicate_code",
    "缺少名称": "missing_name",
    "名称超过": "name_too_long",
    "类型无效": "invalid_kind",
    "余额方向无效": "invalid_side",
    "父级科目": "unknown_parent",
    "不能引用自身": "self_parent",
    "循环": "cycle",
    "期初余额不平衡": "unbalanced_opening",
    "期初余额": "invalid_opening",
    "读取期间被替换": "replaced_between_reads",
    "too_many_chars": "too_many_chars",
    "too_many_bytes": "too_many_bytes",
    "invalid_unicode": "invalid_unicode",
    "blank": "blank",
}


# ---------------------------------------------------------------- errors


class LedgerApiError(Exception):
    """A structured refusal ready to be serialised as the public error body.

    3B-2H-I2 (F01-A): `as_body()` applies the public projection itself, so a
    directly constructed `LedgerApiError(status, code, field=..., params=...,
    fields=...)` cannot bypass the filters that `from_validation_error` applies.
    The stored attributes keep whatever the caller passed (tests and internal
    callers may need it); only the serialised body is projected.
    """

    def __init__(self, status, code, *, field=None, params=None, fields=None,
                 headers=None):
        super().__init__(code)
        self.status = status
        self.code = code
        self.field = field
        self.params = params
        self.fields = fields
        self.headers = headers or {}

    @property
    def public_code(self):
        """The code actually published.

        A code that is not registered at all collapses to `internal_error`.
        `internal_error` and the four guard-level codes (`not_authenticated`,
        `book_not_found`, `method_not_allowed`, `invalid_parameters`) are
        registered in `MESSAGES`; the first three are raised by the view layer
        rather than by a service error, so they have no `ERROR_STATUS` entry.
        """
        if self.code in MESSAGES:
            return self.code
        return "internal_error"

    def as_body(self):
        code = self.public_code
        # 3B-2H-A-R1 (F01): the body projection is driven by the registered
        # status, never by the caller's `status`. An unregistered code has
        # already collapsed to `internal_error`, which is pinned to 500 here.
        status = ERROR_STATUS[code][0] if code in ERROR_STATUS else 500
        field = public_field(self.field)
        # 500-class bodies are code + fixed message + field only.
        if status >= 500 and code not in MINIMAL_DIAGNOSTIC_CODES:
            params = None
        else:
            params = sanitize_params(code, self.params)
        fields = sanitize_fields(self.fields) if status < 500 else None
        error = {
            "code": code,
            "message": MESSAGES.get(code, MESSAGES["internal_error"]),
            "field": field,
            "params": params,
        }
        if fields:
            error["fields"] = fields
        return {"error": error}


def _is_int(value):
    return type(value) is int


def _is_date(value):
    if not isinstance(value, str) or len(value) != _DATE_LENGTH:
        return False
    from datetime import date

    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return value[4] == "-" and value[7] == "-"


def _type_ok(value, kind):
    if kind == "str":
        return isinstance(value, str)
    if kind == "int":
        return _is_int(value)
    if kind == "bool":
        return isinstance(value, bool)
    if kind == "date":
        return _is_date(value)
    if kind == "date_or_null":
        return value is None or _is_date(value)
    return False


def sanitize_params(code, params):
    """Whitelist, type-check and value-check public params (F08 + R2-F01).

    Anything not in the schema, of the wrong type or outside its allowed values
    is dropped. An unknown code yields `None`, so a code without an entry can
    never echo service internals.

    R2-F01: a code in `NO_PUBLIC_PARAMS` yields `None` unconditionally, and a
    500-class code outside `MINIMAL_DIAGNOSTIC_CODES` also yields `None` — the
    whitelist alone is not considered sufficient for an error that may describe
    accounting amounts.
    """
    if code in NO_PUBLIC_PARAMS:
        return None
    schema = PARAM_SCHEMA.get(code)
    if schema is None or not isinstance(params, dict):
        return None
    status = ERROR_STATUS.get(code, (500, "internal_error"))[0]
    if status >= 500 and code not in MINIMAL_DIAGNOSTIC_CODES:
        return None
    clean = {}
    for key, rule in schema.items():
        if key not in params:
            continue
        value = params[key]
        kind, allowed = rule
        if not _type_ok(value, kind):
            continue
        if kind == "str" and isinstance(value, str) and len(value) > 64:
            continue
        if allowed is not None and value not in allowed:
            continue
        clean[key] = value
    if "scope" in clean:
        expected_limit = SCOPE_LIMITS[clean["scope"]]
        if "limit" in clean and clean["limit"] != expected_limit:
            clean.pop("limit")
        if "label" in clean and clean["label"] != SCOPE_LABELS[clean["scope"]]:
            clean.pop("label")
        # R2-F01: `actual` is a capacity count. Above the joiner sentinel it can
        # only be a fabricated or corrupted value, so a value that large is not
        # published at all rather than echoed back verbatim.
        if "actual" in clean and not 0 <= clean["actual"] <= MAX_PUBLIC_ACTUAL:
            clean.pop("actual")
    return clean or None


def public_reason_code(reason):
    """Map an internal reason string to a stable public identifier.

    The mapping is by exact fragment, not a keyword blacklist, and an unknown
    reason yields `None` so the caller omits `reason_code` and keeps the
    classified error code (F08).
    """
    if not isinstance(reason, str):
        return None
    for fragment, code in _PUBLIC_REASON_BY_FRAGMENT.items():
        if fragment in reason:
            return code if code in PUBLIC_REASON_CODES else None
    return None


def from_validation_error(exc):
    """Translate a service `ValidationError` into a `LedgerApiError`.

    Never echoes `str(exc)`, the raw reason, a path, SQL or a voucher body.

    R2-F01: the service-side `ValidationError` (code, params, message) is left
    untouched — only this HTTP projection is narrowed. A 500-class code keeps
    just its fixed code, fixed message and `field`; the sole exception is the
    `reason_code` vocabulary that was already approved for
    `ledger_snapshot_damaged` and `ledger_damaged_voucher`.
    """
    error_dict = getattr(exc, "error_dict", None)
    if not error_dict:
        return LedgerApiError(500, "internal_error")
    field = next(iter(error_dict))
    inner = error_dict[field][0]
    code = inner.code or ""
    status, public_code = ERROR_STATUS.get(code, (500, "internal_error"))
    raw = inner.params if isinstance(inner.params, dict) else None
    params = sanitize_params(public_code, raw)
    if public_code == "ledger_snapshot_damaged":
        params = {"reason_code": public_reason_code(
            (raw or {}).get("reason"))}
        if params["reason_code"] is None:
            params = None
    if public_code == "ledger_damaged_voucher":
        reason_code = public_reason_code((raw or {}).get("reason"))
        cleaned = dict(params or {})
        if reason_code is not None:
            cleaned["reason_code"] = reason_code
        params = cleaned or None
    if status >= 500 and public_code not in MINIMAL_DIAGNOSTIC_CODES:
        # Belt-and-braces: a 500 body is code + fixed message + field only.
        params = None
    return LedgerApiError(status, public_code, field=public_field(field),
                          params=params)


# ---------------------------------------------------------------- responses


def _apply_common_headers(response):
    response["Cache-Control"] = "private, no-store"
    patch_vary_headers(response, ("Cookie",))
    return response


def error_response(error):
    """Serialise a `LedgerApiError`, enforcing the 16 KiB error ceiling.

    R2-F01: if serialisation itself fails (a non-JSON value slipped into
    `params`/`fields`), the response degrades to the minimal fixed
    `internal_error` body. The same minimal body is used when the 16 KiB
    ceiling is exceeded, so a degraded response never re-uses the unsafe
    original payload.

    3B-2H-I2 (F01-A): this is the last line of the public projection. The status
    is taken from the projected body's code (not from `error.status`), so a
    caller-constructed error cannot publish a mismatched status, and any failure
    while building the body — including an unexpected exception type — degrades
    to the fixed minimal response instead of escaping as a framework 500 page.
    """
    try:
        body_dict = error.as_body()
        body = json.dumps(body_dict, ensure_ascii=False, allow_nan=False,
                          separators=(",", ":")).encode("utf-8")
    except Exception:  # noqa: BLE001 - any projection failure means "degrade"
        return _minimal_error_response()
    if len(body) > MAX_ERROR_BODY_BYTES:
        return _minimal_error_response()
    code = body_dict["error"]["code"]
    # 3B-2H-A-R1 (F01): the registered status is the only authority. Every
    # public code — the four guards included — now has an `ERROR_STATUS` entry,
    # so this never falls back to `error.status`. `internal_error` is the sole
    # unregistered code that can survive projection (an unknown code collapses
    # to it) and it is pinned to 500.
    if code in ERROR_STATUS:
        status = ERROR_STATUS[code][0]
    else:
        status = 500
    response = HttpResponse(body, status=status,
                            content_type="application/json; charset=utf-8")
    for key, value in error.headers.items():
        response[key] = value
    return _apply_common_headers(response)


# The degradation body is a literal: it must not depend on any code that could
# itself fail (3B-2H-I2 F01-A). Kept in sync with MESSAGES["internal_error"].
_MINIMAL_ERROR_BODY = (
    '{"error":{"code":"internal_error","message":"'
    + MESSAGES["internal_error"]
    + '","field":null,"params":null}}'
).encode("utf-8")


def _minimal_error_response():
    """The fixed degradation body: `internal_error`, 500, no params/fields.

    Built from a constant so that no failing projection can re-enter itself.
    """
    response = _apply_common_headers(HttpResponse(
        _MINIMAL_ERROR_BODY, status=500,
        content_type="application/json; charset=utf-8"))
    return response


def success_response(kind, result):
    """Byte-check then return one ledger body (F09).

    The service serialisers are reused so the bytes match what the published
    service would have produced; the ceiling is applied to those exact bytes.
    """
    serializer = ledgers.ledger_response_body if kind == "account" \
        else ledgers.strict_response_body
    body = serializer(result)
    if len(body) > ledgers.MAX_GL_RESPONSE_BYTES:
        return error_response(LedgerApiError(
            CAPACITY_STATUS, "ledger_capacity_exceeded", field="book",
            params={"scope": "response", "limit": ledgers.MAX_GL_RESPONSE_BYTES,
                    "actual": len(body),
                    "end": result.get("range", {}).get("end"),
                    "truncated": False, "label": SCOPE_LABELS["response"]}))
    response = HttpResponse(body, content_type="application/json; charset=utf-8")
    return _apply_common_headers(response)


# ---------------------------------------------------------------- parameters


def check_method(request):
    """Method guard: GET only, no database access (3B-2H-A-R1 F02).

    Split out of `check_query_guards` so the view can enforce the approved
    order *method → identity → resource-independent parameters*. The query
    rules themselves stay in `check_query_guards` and are not duplicated.
    """
    if request.method != "GET":
        raise LedgerApiError(405, "method_not_allowed", headers={"Allow": "GET"})


def check_query_guards(request, kind):
    """Resource-independent request guards (F07); no database access.

    The query string is measured before `request.GET` is touched so an oversized
    string is never parsed. Results depend only on the method and the query
    string, never on the book, so this cannot probe whether a book exists.

    3B-2H-A-R1 (F02): the method check still runs first inside this function, so
    a direct caller keeps its original contract; the view calls
    `check_method` separately to place identity ahead of the parameter rules.
    """
    check_method(request)
    raw = request.META.get("QUERY_STRING", "") or ""
    if len(raw.encode("utf-8")) > MAX_QUERY_STRING_BYTES:
        raise LedgerApiError(400, "invalid_parameters")
    query = request.GET
    allowed = PARAMS_BY_KIND[kind]
    duplicated = {name: query.getlist(name) for name in KNOWN_PARAMS
                  if len(query.getlist(name)) > 1}
    if duplicated:
        raise LedgerApiError(
            400, "invalid_parameters", field="parameters",
            fields={name: {"code": "duplicate_parameter",
                           "message": PUBLIC_FIELDS_DETAIL["duplicate_parameter"].format(
                               name=name)} for name in duplicated})
    for name in KNOWN_PARAMS:
        for value in query.getlist(name):
            if len(value) > MAX_PARAM_VALUE_CHARS:
                raise LedgerApiError(
                    400, "invalid_parameters", field="parameters",
                    fields={name: {"code": "value_too_long",
                                   "message": PUBLIC_FIELDS_DETAIL["value_too_long"].format(
                                       name=name)}})
    return {name: query.get(name) for name in allowed}


def _blank_to_none(value):
    return None if value in (None, "") else value


def request_arguments(kind, raw):
    """Service keyword arguments from validated request values.

    Dates keep the published semantics: missing and empty both mean "use the
    period". `account_code` is passed through verbatim, so an empty value still
    raises `account_code_invalid` exactly as the service does today.
    """
    arguments = {"start_date": _blank_to_none(raw.get("start_date")),
                 "end_date": _blank_to_none(raw.get("end_date"))}
    if kind == "account":
        arguments["account_code"] = raw.get("account_code")
    return arguments


# ---------------------------------------------------------------- snapshot


def _snapshot_id(book):
    return book.pk.hex if hasattr(book.pk, "hex") else str(book.pk)


class GuardedSnapshot:
    """The five JSON payloads plus the identity they were read under.

    Attribute names match `CaseContent` so `ledger_period`, `ledger_chart` and
    `ledger_openings` accept it unchanged, while nothing here is an ORM instance
    and no attribute access can trigger another query.
    """

    __slots__ = (*SNAPSHOT_FIELDS, "content_id", "source_documents_storage")

    def __init__(self, values, content_id, source_documents_storage):
        for field in SNAPSHOT_FIELDS:
            setattr(self, field, values[field])
        self.content_id = content_id
        self.source_documents_storage = source_documents_storage


class SnapshotCapacityExceeded(ValidationError):
    """A snapshot budget failure with the existing public ledger error fields."""

    def __init__(self, scope, limit, actual):
        self.capacity = {"scope": scope, "limit": limit, "actual": actual,
                         "end": None, "truncated": False, "label": SCOPE_LABELS[scope]}
        super().__init__({"book": ValidationError(
            f"账套内容快照超出容量上限：{scope}。",
            code="ledger_capacity_exceeded", params=self.capacity,
        )})


class SnapshotStorageExceeded(SnapshotCapacityExceeded):
    """The SQLite length probe rejected the snapshot before loading its body."""


class SnapshotSerializationExceeded(SnapshotCapacityExceeded):
    """The decoded snapshot exceeds the budget under Django's JSON encoding."""


PROBE_SQL = (
    "SELECT id, "
    + ", ".join(f"length(CAST({field} AS BLOB))" for field in SNAPSHOT_FIELDS)
    + ", " + " + ".join(f"length(CAST({field} AS BLOB))" for field in SNAPSHOT_FIELDS)
    + " FROM teaching_casecontent WHERE book_id = %s"
)
LOAD_SQL = (
    "SELECT " + ", ".join(SNAPSHOT_FIELDS) + " FROM teaching_casecontent "
    "WHERE id = %s AND book_id = %s "
    "AND length(CAST(accounts AS BLOB)) <= %s "
    "AND " + " + ".join(f"length(CAST({field} AS BLOB))" for field in SNAPSHOT_FIELDS)
    + " <= %s"
)
TABLE = "teaching_casecontent"


def _count_sql():
    """The probe and load statements, for tests that assert the SQL itself."""
    return PROBE_SQL, LOAD_SQL


def _snapshot_sql(statement):
    """Render the SQLite-written probe/load statement for the active backend.

    `length(CAST(x AS BLOB))` is SQLite's byte count of the stored JSON text.
    MySQL persists a JSON document and `OCTET_LENGTH(x)` returns the UTF-8
    byte length of MySQL's JSON text representation (the same measure the
    storage guards use in `book_storage._stored_length`), so the capacity
    predicates keep their meaning on either backend.
    """
    if connection.vendor == "mysql":
        if statement == LOAD_SQL:
            # Read the complete result before decoding potentially damaged JSON.
            # A decoder failure inside PyMySQL can leave unread protocol packets.
            columns = ", ".join(f"CAST({field} AS BINARY)" for field in SNAPSHOT_FIELDS)
            statement = statement.replace(", ".join(SNAPSHOT_FIELDS), columns, 1)
        for field in SNAPSHOT_FIELDS:
            statement = statement.replace(f"length(CAST({field} AS BLOB))", f"OCTET_LENGTH({field})")
    return statement


SUPPORTED_VENDORS = frozenset({"sqlite", "mysql"})
UNSUPPORTED_BACKEND_CODE = "internal_error"

# Upper bound for a published capacity count. A real `actual` never exceeds the
# join sentinel, nor a storage byte count; anything larger cannot be a genuine
# capacity measurement and is dropped instead of echoed (R2-F01).
MAX_PUBLIC_ACTUAL = max(MAX_SNAPSHOT_STORAGE_BYTES,
                        ledgers.MAX_JOIN_ROWS + 1) * 64


def _vendor_guard():
    """Reject an unsupported database backend with a fixed safe error."""
    vendor = getattr(connection, "vendor", None)
    if vendor in SUPPORTED_VENDORS:
        return
    raise ledgers.error(
        "book",
        "当前数据库后端不支持受保护的内容读取。",
        UNSUPPORTED_BACKEND_CODE,
        None,
    )


def read_snapshot_guarded(book, *, validate=None):
    """Read the snapshot of an already authorized book under storage ceilings.

    `book` must come from `dynamic_ledgers.load_book`, which has already run the
    teacher check and the two-way ownership check. The probe reads only byte
    counts; the payload read repeats both ceilings as predicates, so a snapshot
    replaced between the statements returns no row instead of the oversized
    payload. A missing row, a missing column set or a non-list payload all map to
    a safe structured error.

    3B-2H-I1-R2 (F02): a backend whose vendor is not in `SUPPORTED_VENDORS` is
    refused here, before the probe runs, so an unsupported database performs
    zero snapshot reads. A validator can build a result from the bounded body
    before the serialization check so book HTTP can prioritize corruption.
    The result is returned only after the serialization budget also passes.
    """
    _vendor_guard()
    snapshot_id = _snapshot_id(book)
    with connection.cursor() as cursor:
        cursor.execute(_snapshot_sql(PROBE_SQL), [snapshot_id])
        probe = cursor.fetchone()
    if probe is None:
        raise ValidationError(
            {"book": ValidationError("该账套缺少录入所需的内容快照。",
                                     code="book_snapshot_missing")})
    row_id = probe[0]
    per_field = dict(zip(SNAPSHOT_FIELDS, probe[1:1 + len(SNAPSHOT_FIELDS)]))
    total = probe[-1]
    if per_field["accounts"] > MAX_ACCOUNTS_STORAGE_BYTES:
        raise SnapshotStorageExceeded("snapshot_accounts", MAX_ACCOUNTS_STORAGE_BYTES, per_field["accounts"])
    if total > MAX_SNAPSHOT_STORAGE_BYTES:
        raise SnapshotStorageExceeded("snapshot_total", MAX_SNAPSHOT_STORAGE_BYTES, total)
    with connection.cursor() as cursor:
        cursor.execute(_snapshot_sql(LOAD_SQL), [row_id, snapshot_id,
                                  MAX_ACCOUNTS_STORAGE_BYTES,
                                  MAX_SNAPSHOT_STORAGE_BYTES])
        payload = cursor.fetchone()
    if payload is None:
        raise ledgers.error(
            "book",
            "账套内容快照在读取期间被替换。",
            "ledger_snapshot_damaged",
            {"reason": "快照在读取期间被替换（replaced_between_reads）。"})
    values = {}
    documents = None
    for field, raw in zip(SNAPSHOT_FIELDS, payload):
        try:
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8")
            if field == "source_documents":
                documents = raw
            values[field] = json.loads(raw) if isinstance(raw, str) else raw
        except (TypeError, ValueError):
            raise ledgers.error("book", f"账套内容快照损坏：{field} 不是合法 JSON。",
                                "ledger_snapshot_damaged",
                                {"reason": "快照字段不是合法 JSON。"})
    snapshot = GuardedSnapshot(values, row_id, documents)
    result = snapshot if validate is None else validate(snapshot)
    exceeded = check_snapshot_storage(values)
    if exceeded is not None:
        raise SnapshotSerializationExceeded(*exceeded)
    return result


def authorized_context(book, *, validate_snapshot=None):
    """Build the authorized ledger context under the HTTP account and depth caps.

    Book HTTP supplies its additional data validation and builds the shared
    context before serialization capacity is classified. Ledger HTTP keeps
    its existing validation order.
    """
    if validate_snapshot is None:
        return _snapshot_context(book, read_snapshot_guarded(book))

    def validate(snapshot):
        validate_snapshot(snapshot)
        return _snapshot_context(book, snapshot)

    return read_snapshot_guarded(book, validate=validate)


def _snapshot_context(book, snapshot):
    problem = account_name_problem(snapshot.accounts)
    if problem is not None:
        code, reason = problem
        raise ledgers.error(
            "book", f"科目 {code or '（空）'} 的名称超出允许范围。",
            "ledger_snapshot_damaged",
            {"reason": f"科目名称无效：{reason}。"})
    return ledgers.build_context(book, snapshot,
                                 account_cap=ledgers.MAX_GL_ACCOUNTS,
                                 depth_cap=ledgers.MAX_ACCOUNT_DEPTH)


def ledger_response(kind, actor, book_id, raw_arguments):
    """Full safety path for one ledger request, reusable by H-I2.

    Order: authorize → guarded snapshot → context → render → byte check. All
    database access happens in the first three steps; rendering and checking are
    pure.
    """
    book = ledgers.load_book(actor, book_id)
    context = authorized_context(book)
    result = ledgers.ledger_from_context(kind, context, **raw_arguments)
    return success_response(kind, result)
