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
    REASON_CODES, SNAPSHOT_FIELDS, check_snapshot_storage,
)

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
ERROR_STATUS = {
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
    "ledger_snapshot_damaged": {"reason_code": ("str", REASON_CODES)},
    "ledger_damaged_voucher": {
        "voucher": ("str", None),
        "reason_code": ("str", REASON_CODES),
        "position": ("int", None),
        "limit": ("int", None),
        "actual": ("int", None),
    },
    "ledger_unbalanced_voucher": {
        "voucher": ("str", None),
        "debit": ("str", None),
        "credit": ("str", None),
        "difference": ("str", None),
    },
    "ledger_overflow": {"limit": ("int", None), "actual": ("int", None)},
}

_DATE_LENGTH = 10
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
}


# ---------------------------------------------------------------- errors


class LedgerApiError(Exception):
    """A structured refusal ready to be serialised as the public error body."""

    def __init__(self, status, code, *, field=None, params=None, fields=None,
                 headers=None):
        super().__init__(code)
        self.status = status
        self.code = code
        self.field = field
        self.params = params
        self.fields = fields
        self.headers = headers or {}

    def as_body(self):
        error = {
            "code": self.code,
            "message": MESSAGES.get(self.code, MESSAGES["internal_error"]),
            "field": self.field,
            "params": self.params,
        }
        if self.fields:
            error["fields"] = self.fields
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
    """Whitelist, type-check and value-check public params (F08).

    Anything not in the schema, of the wrong type or outside its allowed values
    is dropped. An unknown code yields `None`, so a code without an entry can
    never echo service internals.
    """
    schema = PARAM_SCHEMA.get(code)
    if schema is None or not isinstance(params, dict):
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
            return code if code in REASON_CODES else None
    return None


def from_validation_error(exc):
    """Translate a service `ValidationError` into a `LedgerApiError`.

    Never echoes `str(exc)`, the raw reason, a path, SQL or a voucher body.
    """
    error_dict = getattr(exc, "error_dict", None)
    if not error_dict:
        return LedgerApiError(500, "internal_error")
    field = next(iter(error_dict))
    inner = error_dict[field][0]
    code = inner.code or ""
    status, public_code = ERROR_STATUS.get(code, (500, "internal_error"))
    params = sanitize_params(public_code, inner.params if isinstance(inner.params, dict) else None)
    if public_code == "ledger_snapshot_damaged":
        params = {"reason_code": public_reason_code(
            (inner.params or {}).get("reason") if isinstance(inner.params, dict) else None)}
        if params["reason_code"] is None:
            params = None
    if public_code == "ledger_damaged_voucher":
        reason_code = public_reason_code(
            (inner.params or {}).get("reason") if isinstance(inner.params, dict) else None)
        cleaned = dict(params or {})
        if reason_code is not None:
            cleaned["reason_code"] = reason_code
        params = cleaned or None
    return LedgerApiError(status, public_code, field=field, params=params)


# ---------------------------------------------------------------- responses


def _apply_common_headers(response):
    response["Cache-Control"] = "private, no-store"
    patch_vary_headers(response, ("Cookie",))
    return response


def error_response(error):
    """Serialise a `LedgerApiError`, enforcing the 16 KiB error ceiling."""
    body = json.dumps(error.as_body(), ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")
    if len(body) > MAX_ERROR_BODY_BYTES:
        fallback = LedgerApiError(500, "internal_error")
        body = json.dumps(fallback.as_body(), ensure_ascii=False, allow_nan=False,
                          separators=(",", ":")).encode("utf-8")
        response = HttpResponse(body, status=500,
                                content_type="application/json; charset=utf-8")
        return _apply_common_headers(response)
    response = HttpResponse(body, status=error.status,
                            content_type="application/json; charset=utf-8")
    for key, value in error.headers.items():
        response[key] = value
    return _apply_common_headers(response)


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


def check_query_guards(request, kind):
    """Resource-independent request guards (F07); no database access.

    The query string is measured before `request.GET` is touched so an oversized
    string is never parsed. Results depend only on the method and the query
    string, never on the book, so this cannot probe whether a book exists.
    """
    if request.method != "GET":
        raise LedgerApiError(405, "method_not_allowed", headers={"Allow": "GET"})
    raw = request.META.get("QUERY_STRING", "") or ""
    if len(raw.encode("utf-8")) > MAX_QUERY_STRING_BYTES:
        raise LedgerApiError(400, "invalid_parameters")
    query = request.GET
    allowed = PARAMS_BY_KIND[kind]
    duplicated = {name: query.getlist(name) for name in KNOWN_PARAMS
                  if len(query.getlist(name)) > 1}
    if duplicated:
        raise LedgerApiError(
            400, "invalid_parameters",
            fields={name: {"code": "duplicate_parameter",
                           "message": f"参数 {name} 重复提供。"} for name in duplicated})
    for name in KNOWN_PARAMS:
        for value in query.getlist(name):
            if len(value) > MAX_PARAM_VALUE_CHARS:
                raise LedgerApiError(
                    400, "invalid_parameters",
                    fields={name: {"code": "value_too_long",
                                   "message": f"参数 {name} 超出长度上限。"}})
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

    __slots__ = SNAPSHOT_FIELDS

    def __init__(self, values):
        for field in SNAPSHOT_FIELDS:
            setattr(self, field, values[field])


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


def read_snapshot_guarded(book):
    """Read the snapshot of an already authorized book under storage ceilings.

    `book` must come from `dynamic_ledgers.load_book`, which has already run the
    teacher check and the two-way ownership check. The probe reads only byte
    counts; the payload read repeats both ceilings as predicates, so a snapshot
    replaced between the statements returns no row instead of the oversized
    payload. A missing row, a missing column set or a non-list payload all map to
    a safe structured error.
    """
    snapshot_id = _snapshot_id(book)
    with connection.cursor() as cursor:
        cursor.execute(PROBE_SQL, [snapshot_id])
        probe = cursor.fetchone()
    if probe is None:
        raise ValidationError(
            {"book": ValidationError("该账套缺少录入所需的内容快照。",
                                     code="book_snapshot_missing")})
    row_id = probe[0]
    per_field = dict(zip(SNAPSHOT_FIELDS, probe[1:1 + len(SNAPSHOT_FIELDS)]))
    total = probe[-1]
    if per_field["accounts"] > MAX_ACCOUNTS_STORAGE_BYTES:
        raise ledgers.error(
            "book",
            f"科目数组 {per_field['accounts']} 字节超过上限 "
            f"{MAX_ACCOUNTS_STORAGE_BYTES} 字节。",
            "ledger_capacity_exceeded",
            {"scope": "snapshot_accounts", "limit": MAX_ACCOUNTS_STORAGE_BYTES,
             "actual": per_field["accounts"], "end": None,
             "truncated": False, "label": SCOPE_LABELS["snapshot_accounts"]})
    if total > MAX_SNAPSHOT_STORAGE_BYTES:
        raise ledgers.error(
            "book",
            f"快照总量 {total} 字节超过上限 {MAX_SNAPSHOT_STORAGE_BYTES} 字节。",
            "ledger_capacity_exceeded",
            {"scope": "snapshot_total", "limit": MAX_SNAPSHOT_STORAGE_BYTES,
             "actual": total, "end": None, "truncated": False,
             "label": SCOPE_LABELS["snapshot_total"]})
    with connection.cursor() as cursor:
        cursor.execute(LOAD_SQL, [row_id, snapshot_id,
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
    for field, raw in zip(SNAPSHOT_FIELDS, payload):
        try:
            values[field] = json.loads(raw) if isinstance(raw, str) else raw
        except (TypeError, ValueError):
            raise ledgers.error("book", f"账套内容快照损坏：{field} 不是合法 JSON。",
                                "ledger_snapshot_damaged",
                                {"reason": "快照字段不是合法 JSON。"})
    exceeded = check_snapshot_storage(values)
    if exceeded is not None:
        scope, limit, actual = exceeded
        raise ledgers.error("book", f"账套内容快照超出容量上限：{scope}。",
                            "ledger_capacity_exceeded",
                            {"scope": scope, "limit": limit, "actual": actual,
                             "end": None, "truncated": False,
                             "label": SCOPE_LABELS[scope]})
    return GuardedSnapshot(values)


def authorized_context(book):
    """Authorized book → guarded snapshot → `BookContext` (F06).

    Applies the HTTP-only caps (2000 accounts, depth 64). The name rule is
    enforced over the whole chart because a name that the write path would now
    refuse must not reach a response.
    """
    snapshot = read_snapshot_guarded(book)
    from .ledger_guards import account_name_problem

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
