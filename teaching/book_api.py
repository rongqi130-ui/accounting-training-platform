"""HTTP safety layer for the teacher book/voucher write API (3B-2W-W1).

This module owns everything the book and voucher services must not know about:
method and identity checks, the query-string guards, the raw request-body
ceiling, strict JSON parsing, fixed error vocabulary and the authorized
conflict-recovery projection. It registers **no URL** and defines **no view**,
so the published service contracts stay untouched and W2–W5 can add routing
on top.

Three rules shape the design:

* **Middleware runs first.** CSRF is handled by Django before any function
  here is called, so a failed CSRF check returns the framework's 403 HTML and
  never reaches the JSON layer. Nothing here claims otherwise.
* **The raw body is bounded before it is parsed.** `read_json_body` checks
  `Content-Length`, then reads at most the ceiling plus one byte from Django.
* **A failed guard never loads a payload.** Every error is projected through
  a fixed vocabulary; unknown codes collapse to `internal_error`.

This layer deliberately does not implement voucher accounting, creation,
submission or discard logic — those stay in `dynamic_vouchers`.
"""
import json
import re
from datetime import date, datetime
from decimal import Decimal
from email.message import Message
from uuid import UUID

from django.core.exceptions import PermissionDenied, SuspiciousOperation, ValidationError
from django.db import OperationalError
from django.http import Http404, HttpResponse, UnreadablePostError
from django.utils.cache import patch_vary_headers

from platform_config.db_errors import is_lock_contention

from .case_design import ACCOUNT_CODE_PATTERN, BUSINESS_NUMBER_PATTERN, DECIMAL_PATTERN, MAX_ENTRY_ROWS
from .dynamic_vouchers import MAX_DRAFT_PAYLOAD_BYTES, MAX_REVISION, VoucherConflict, VoucherDiscarded, VoucherLocked
from .ledger_guards import MAX_ACCOUNTS_STORAGE_BYTES, MAX_SNAPSHOT_STORAGE_BYTES
from .services import is_teacher

# ---------------------------------------------------------------- constants

# Query guards (F04). The ceiling is applied to the raw query string before
# Django expands it into a QueryDict.
MAX_QUERY_STRING_BYTES = 4096
MAX_PARAM_VALUE_CHARS = 256

# Raw request body (F05). Distinct from the business payload ceiling inside
# `dynamic_vouchers.check_payload_size` (also 65 536, but measured after
# normalisation with `ensure_ascii=False`).
MAX_REQUEST_BODY_BYTES = 65536

# JSON structure (F06).
MAX_JSON_DEPTH = 20

# Responses (F07 / F08).
MAX_ERROR_BODY_BYTES = 16384
MAX_CONFLICT_BODY_BYTES = 65536

# Pagination (F04).
PAGE_DEFAULT = 1
PAGE_MAX = 2147483647
# A compact JSON UUID array needs 39 bytes per element except the first.
MAX_DOCUMENT_IDS = (MAX_REQUEST_BODY_BYTES - 1) // 39
PAGE_SIZE_DEFAULTS = {"books": 20, "vouchers": 20}
PAGE_SIZE_LIMITS = {"books": 100, "vouchers": 200}

# Method whitelists, configured per future route (F03).
METHODS_GET = frozenset({"GET"})
METHODS_GET_POST = frozenset({"GET", "POST"})
METHODS_GET_PATCH = frozenset({"GET", "PATCH"})
METHODS_POST = frozenset({"POST"})

# ---------------------------------------------------------------- vocabulary

# Every public code has exactly one HTTP status. No code reads `error.status`.
#
# `book_not_ready` is deliberately absent: the services fold "not ready" into
# `PermissionDenied`, so the public layer must publish `book_not_found` and
# must not reveal whether a book exists but is not ready.
ERROR_STATUS = {
    "not_authenticated": (401, "not_authenticated"),
    "not_teacher": (403, "not_teacher"),
    "book_not_found": (404, "book_not_found"),
    "voucher_not_found": (404, "voucher_not_found"),
    "attachment_not_found": (404, "attachment_not_found"),
    "resource_not_found": (404, "resource_not_found"),
    "method_not_allowed": (405, "method_not_allowed"),
    "invalid_json": (400, "invalid_json"),
    "duplicate_json_key": (400, "duplicate_json_key"),
    "invalid_payload": (400, "invalid_payload"),
    "invalid_parameters": (400, "invalid_parameters"),
    "field_invalid": (400, "field_invalid"),
    "payload_too_large_business": (400, "payload_too_large_business"),
    "payload_too_large": (413, "payload_too_large"),
    "unsupported_media_type": (415, "unsupported_media_type"),
    "voucher_conflict": (409, "voucher_conflict"),
    "voucher_locked": (409, "voucher_locked"),
    "voucher_discarded": (409, "voucher_discarded"),
    "book_request_conflict": (409, "book_request_conflict"),
    "book_source_changed": (409, "book_source_changed"),
    "snapshot_capacity_exceeded": (422, "snapshot_capacity_exceeded"),
    "book_busy": (503, "book_busy"),
    "voucher_busy": (503, "voucher_busy"),
    "task_locked": (409, "task_locked"),
    "internal_error": (500, "internal_error"),
}

MESSAGES = {
    "not_authenticated": "请先登录。",
    "not_teacher": "仅教师可以访问该接口。",
    "book_not_found": "账套不存在或无权访问。",
    "voucher_not_found": "凭证不存在或无权访问。",
    "attachment_not_found": "附件不存在或无权访问。",
    "resource_not_found": "案例来源不存在或无权访问。",
    "method_not_allowed": "不支持该请求方法。",
    "invalid_json": "请求体不是合法的 JSON。",
    "duplicate_json_key": "请求体包含重复的字段名。",
    "invalid_payload": "请求体结构无效。",
    "invalid_parameters": "请求参数无效。",
    "field_invalid": "提交的内容有误。",
    "payload_too_large_business": "提交的内容超过大小上限。",
    "payload_too_large": "请求体超过 65536 字节上限。",
    "unsupported_media_type": "请求体必须使用 application/json。",
    "voucher_conflict": "凭证已更新，请重新加载后保存。",
    "voucher_locked": "该凭证已校验通过，请先恢复为未完成状态再保存草稿。",
    "voucher_discarded": "该创建请求已被放弃，不会重新生成凭证；如需新建请使用新的请求标识。",
    "book_request_conflict": "此请求标识已用于其他来源。",
    "book_source_changed": "草稿已更新或归档，请重新选择修订版本。",
    "snapshot_capacity_exceeded": "账套内容超出可读取容量，请缩小账套后重试。",
    "book_busy": "账套暂时繁忙，请稍后重试。",
    "voucher_busy": "账套暂时繁忙，请重试保存。",
    "task_locked": "实训任务已锁定或不在开放期间。",
    "internal_error": "服务器内部错误，请稍后重试。",
}

# Field whitelist for the `field` slot. Anything else is dropped (F07).
PUBLIC_FIELDS = frozenset({
    "book", "voucher", "attachment", "resource", "revision", "status",
    "request_key", "session_id", "number", "date", "business_id", "memo",
    "document_ids", "lines", "payload", "parameters", "page", "page_size",
    "book_id", "voucher_id", "attachment_id", "resource_id", "version_id",
    "draft_revision", "expected_revision", "ready", "replay", "account", "debit", "credit",
})

PUBLIC_QUERY_PARAMS = frozenset({"page", "page_size", "query_string"})
FIELD_MESSAGES = {
    "required": "缺少必填字段。",
    "invalid": "字段内容无效。",
    "too_long": "字段超过长度上限。",
    "too_many_lines": "分录超过行数上限。",
    "normalised_payload": "提交的内容超过大小上限。",
    "request_body": "请求体超过大小上限。",
}
_CONFLICT_CODES = {"voucher_conflict", "voucher_locked"}
_UUID_PATTERN = re.compile(
    r"(?:[0-9a-fA-F]{32}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})"
)
_FIELD_PATH = re.compile(r"(lines|document_ids)\.(0|[1-9][0-9]{0,3})(\.account|\.debit|\.credit)?")
_ISO_DATETIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})"
)
_SNAPSHOT_LIMITS = {"snapshot_accounts": MAX_ACCOUNTS_STORAGE_BYTES,
                    "snapshot_total": MAX_SNAPSHOT_STORAGE_BYTES}
_CAPACITY_HINT = "请减少科目或其他快照数据后重试。"
_RELOAD_HINT = "请重新获取凭证详情后再操作。"

# The 10 fixed fields of a conflict recovery payload (F08).
CURRENT_FIELDS = (
    "id", "revision", "status", "updated_at", "number", "date",
    "business_id", "memo", "document_ids", "lines",
)
CURRENT_LINE_FIELDS = ("position", "account", "debit", "credit")

# ---------------------------------------------------------------- errors


class BookApiError(Exception):
    """One projected write-API error.

    `status` is accepted for symmetry with `LedgerApiError` but is **never**
    used to build the response: `error_response` takes the status from
    `ERROR_STATUS`, so a caller-constructed error cannot publish a mismatched
    status.
    """

    def __init__(self, status, code, *, message=None, field=None, params=None,
                 fields=None, current=None, headers=None):
        code = code if type(code) is str and code in ERROR_STATUS else "internal_error"
        super().__init__(MESSAGES[code])
        self.status = status
        self.code = code
        self.field = field
        self.params = params
        self.fields = fields

    def as_body(self):
        code = self.code if type(self.code) is str and self.code in ERROR_STATUS else "internal_error"
        entry = {"code": code, "message": MESSAGES[code], "field": None, "params": None}
        if code != "internal_error":
            entry["field"] = public_field(self.field)
            entry["params"] = sanitize_params(code, self.params)
            if code == "voucher_conflict" and (entry["field"] == "request_key"
                    or (entry["params"] or {}).get("reason") == "request_key"):
                entry["message"] = "此创建请求标识已用于不同的凭证内容。"
                entry["field"] = "request_key"
                entry["params"] = {"reason": "request_key"}
            if ERROR_STATUS[code][0] == 400:
                fields = sanitize_fields(self.fields)
                if fields:
                    entry["fields"] = fields
        return {"error": entry}


def _bounded_int(value, maximum):
    return type(value) is int and 0 <= value <= maximum


def public_field(field):
    if type(field) is not str or len(field) > 32:
        return None
    if field in PUBLIC_FIELDS:
        return field
    match = _FIELD_PATH.fullmatch(field)
    if match:
        group, index, suffix = match.groups()
        if group == "lines" and int(index) < MAX_ENTRY_ROWS:
            return field
        if group == "document_ids" and not suffix and int(index) < MAX_DOCUMENT_IDS:
            return field
    return None


def _public_datetime(value):
    if type(value) is datetime:
        value = value.isoformat()
    if type(value) is not str or len(value) > 32 or not _ISO_DATETIME.fullmatch(value):
        return None
    if value[-1] != "Z" and (int(value[-5:-3]) > 23 or int(value[-2:]) > 59):
        return None
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return value


def sanitize_params(code, params):
    if type(params) is not dict:
        return None
    clean = {}
    if code in _CONFLICT_CODES:
        keys = ("expected", "current") if code == "voucher_conflict" else ("current",)
        clean = {key: params[key] for key in keys if _bounded_int(params.get(key), MAX_REVISION)}
        reason = params.get("reason")
        if code == "voucher_conflict" and type(reason) is str and reason in {"revision", "request_key"}:
            clean = {"reason": reason} if reason == "request_key" else {**clean, "reason": reason}
    elif code == "voucher_discarded":
        if type(params.get("same_content")) is bool:
            clean["same_content"] = params["same_content"]
        discarded_at = _public_datetime(params.get("discarded_at"))
        if discarded_at is not None:
            clean["discarded_at"] = discarded_at
    elif code == "invalid_parameters":
        parameter = params.get("parameter")
        if type(parameter) is str and parameter in PUBLIC_QUERY_PARAMS:
            clean["parameter"] = parameter
    elif code == "field_invalid":
        if _bounded_int(params.get("count"), 64):
            clean["count"] = params["count"]
    elif code in ("payload_too_large", "payload_too_large_business"):
        limit = params.get("limit")
        limits = ((MAX_REQUEST_BODY_BYTES,) if code == "payload_too_large"
                  else (MAX_DRAFT_PAYLOAD_BYTES, MAX_ENTRY_ROWS))
        if type(limit) is int and limit in limits:
            clean["limit"] = limit
    elif code == "snapshot_capacity_exceeded":
        limit, actual, scope = (params.get(key) for key in ("limit", "actual", "scope"))
        approved_limit = _SNAPSHOT_LIMITS.get(scope) if type(scope) is str else None
        if type(limit) is int and limit in _SNAPSHOT_LIMITS.values() and (
                scope is None or approved_limit == limit):
            clean["limit"] = limit
            if approved_limit is not None:
                clean["scope"] = scope
            if _bounded_int(actual, PAGE_MAX):
                clean["actual"] = actual
        clean["hint"] = _CAPACITY_HINT
    elif code in ("book_busy", "voucher_busy"):
        if _bounded_int(params.get("retry_after"), 60):
            clean["retry_after"] = params["retry_after"]
    return clean or None


def sanitize_fields(fields):
    if type(fields) is not dict:
        return None
    clean = {}
    for name, detail in fields.items():
        if public_field(name) is None or type(detail) is not dict:
            continue
        code = detail.get("code")
        code = code if type(code) is str and code in FIELD_MESSAGES else "invalid"
        clean[name] = {"code": code, "message": FIELD_MESSAGES[code]}
        if len(clean) == 64:
            break
    return clean or None


# ---------------------------------------------------------------- responses


def _apply_common_headers(response):
    response["Cache-Control"] = "private, no-store"
    patch_vary_headers(response, ("Cookie",))
    return response


_MINIMAL_ERROR_BODY = (
    '{"error":{"code":"internal_error","message":"'
    + MESSAGES["internal_error"]
    + '","field":null,"params":null}}'
).encode("utf-8")


def _minimal_error_response():
    """Fixed degradation body: no `params`, no `fields`, never re-enters."""
    return _apply_common_headers(HttpResponse(
        _MINIMAL_ERROR_BODY, status=500,
        content_type="application/json; charset=utf-8"))


def _json_response(payload, status):
    try:
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False,
                          separators=(",", ":")).encode("utf-8")
    except Exception:  # noqa: BLE001 - any projection failure degrades
        return _minimal_error_response()
    return _apply_common_headers(HttpResponse(
        body, status=status, content_type="application/json; charset=utf-8"))


def _encode_json(payload):
    return json.dumps(payload, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def _bounded_error(payload, status, limit):
    body = _encode_json(payload)
    if len(body) > limit:
        return None
    return _apply_common_headers(HttpResponse(
        body, status=status, content_type="application/json; charset=utf-8"))


def error_response(error):
    """Render only public error data. Recovery uses a separate trusted path."""
    # Call the base projection explicitly so a subclass cannot override it.
    try:
        payload = BookApiError.as_body(error)
        code = payload["error"]["code"]
        if code == "internal_error":
            return _minimal_error_response()
        response = _bounded_error(payload, ERROR_STATUS[code][0], MAX_ERROR_BODY_BYTES)
        if response is None:
            return _minimal_error_response()
        if type(error) is _MethodNotAllowed and code == "method_not_allowed":
            response["Allow"] = ", ".join(error.allowed)
        return response
    except (TypeError, ValueError, OverflowError, RecursionError):
        return _minimal_error_response()


def _degraded_conflict(code, revision):
    detail = {"code": code, "message": _RELOAD_HINT, "field": "revision", "params": None}
    if _bounded_int(revision, MAX_REVISION):
        detail["params"] = {"current": revision}
    return (_bounded_error({"error": detail}, 409, MAX_ERROR_BODY_BYTES)
            or _minimal_error_response())


def _uuid_text(value, *, allow_native=False):
    if allow_native and type(value) is UUID:
        return str(value)
    if type(value) is str and len(value) in (32, 36) and _UUID_PATTERN.fullmatch(value):
        return str(UUID(value))
    return None


def _public_date(value):
    if type(value) is date:
        return value.isoformat()
    if type(value) is not str or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def _valid_recovery_amount(value):
    return value is None or (
        type(value) is str and len(value) <= 15
        and re.fullmatch(r"[0-9]{1,12}\.[0-9]{2}", value) is not None
        and Decimal(value) > 0
    )


VOUCHER_SUMMARY_FIELDS = ("id", "number", "date", "business_id", "memo", "status",
                          "revision", "created_at", "updated_at")


def _project_voucher_header(current, fields):
    if type(current) is not dict or any(name not in current for name in fields):
        return None
    projected = {name: current[name] for name in fields}
    for key in ("id", "business_id"):
        if key == "business_id" and projected[key] is None:
            continue
        projected[key] = _uuid_text(projected[key], allow_native=True)
        if projected[key] is None:
            return None
    if not _bounded_int(projected["revision"], MAX_REVISION):
        return None
    status = projected["status"]
    if not isinstance(status, str) or status not in ("draft", "ready"):
        return None
    projected["status"] = "ready" if status == "ready" else "draft"
    projected["updated_at"] = _public_datetime(projected["updated_at"])
    if projected["updated_at"] is None:
        return None
    number, memo = projected["number"], projected["memo"]
    if type(number) is not str or len(number) > 30 or (
            number and not re.fullmatch(BUSINESS_NUMBER_PATTERN, number)):
        return None
    if type(memo) is not str or len(memo) > 120 or _has_surrogate(memo):
        return None
    if projected["date"] is not None:
        projected["date"] = _public_date(projected["date"])
        if projected["date"] is None:
            return None
    return projected


def project_voucher_summary(current):
    projected = _project_voucher_header(current, VOUCHER_SUMMARY_FIELDS)
    if projected is None:
        return None
    projected["created_at"] = _public_datetime(projected["created_at"])
    return projected if projected["created_at"] is not None else None


def project_voucher_line(row, position):
    if type(row) is not dict or any(name not in row for name in CURRENT_LINE_FIELDS):
        return None
    line = {name: row[name] for name in CURRENT_LINE_FIELDS}
    account, debit, credit = (line[key] for key in ("account", "debit", "credit"))
    if (type(line["position"]) is not int or line["position"] != position
            or type(account) is not str or len(account) > 20
            or (account and not re.fullmatch(ACCOUNT_CODE_PATTERN, account))
            or not _valid_recovery_amount(debit) or not _valid_recovery_amount(credit)
            or (debit is not None and credit is not None)):
        return None
    return line


def project_current(current):
    """Validate the complete snapshot. A malformed row invalidates all recovery."""
    projected = _project_voucher_header(current, CURRENT_FIELDS)
    if projected is None:
        return None
    docs, lines = projected["document_ids"], projected["lines"]
    if (type(docs) is not list or len(docs) > MAX_DOCUMENT_IDS
            or type(lines) is not list or len(lines) > MAX_ENTRY_ROWS):
        return None
    document_ids = [_uuid_text(value, allow_native=True) for value in docs]
    if None in document_ids or len(set(document_ids)) != len(document_ids):
        return None
    clean_lines = []
    for position, row in enumerate(lines, 1):
        line = project_voucher_line(row, position)
        if line is None:
            return None
        clean_lines.append(line)
    projected["document_ids"] = document_ids
    projected["lines"] = clean_lines
    return projected


def project_voucher_detail(current):
    projected = project_current(current)
    if projected is None:
        return None
    projected["book_id"] = _uuid_text(current.get("book_id"), allow_native=True)
    projected["created_at"] = _public_datetime(current.get("created_at"))
    session = current.get("session_id")
    projected["session_id"] = _uuid_text(session, allow_native=True)
    if (projected["book_id"] is None or projected["created_at"] is None
            or (session is not None and projected["session_id"] is None)):
        return None
    return projected


def recover_voucher_conflict(request, *, book_id, voucher_id, load_authorized_conflict, identity=None):
    """Call a trusted W4/W5 adapter with the authenticated actor and route IDs.

    The callback owns object authorization and the transaction boundary. It must
    independently return (kind, snapshot) from the authorized conflict path,
    with kind revision or locked and both resource IDs in the snapshot. The route must supply a server-side
    callback, never an exception attribute or a callable supplied by the client.
    """
    actor = (identity or check_identity)(request)
    book_id = _uuid_text(book_id, allow_native=True)
    voucher_id = _uuid_text(voucher_id, allow_native=True)
    if book_id is None or voucher_id is None:
        return error_response(from_permission_denied(resource="voucher"))
    kind, snapshot = load_authorized_conflict(actor, UUID(book_id), UUID(voucher_id))
    codes = {"revision": "voucher_conflict", "locked": "voucher_locked"}
    code = codes.get(kind) if type(kind) is str else None
    if code is None:
        return _minimal_error_response()
    if (type(snapshot) is not dict
            or _uuid_text(snapshot.get("book_id"), allow_native=True) != book_id
            or _uuid_text(snapshot.get("id"), allow_native=True) != voucher_id):
        return error_response(from_permission_denied(resource="voucher"))
    revision = snapshot.get("revision")
    projected = project_current(snapshot)
    if projected is None or (code == "voucher_locked" and projected["status"] != "ready"):
        return _degraded_conflict(code, revision)
    field = "status" if code == "voucher_locked" else "revision"
    payload = BookApiError(409, code, field=field, params={"current": revision}).as_body()
    payload["current"] = projected
    return (_bounded_error(payload, 409, MAX_CONFLICT_BODY_BYTES)
            or _degraded_conflict(code, revision))


# ---------------------------------------------------------------- method


class _MethodNotAllowed(BookApiError):
    def __init__(self, allowed):
        super().__init__(405, "method_not_allowed")
        self.allowed = tuple(sorted(allowed))


def check_method(request, allowed):
    """Enforce the route's own method whitelist, with a matching `Allow` header.

    `HEAD` and `OPTIONS` are **not** derived automatically: a route that wants
    `HEAD` must list it. `Allow` is built from `allowed` so it can never drift
    from the whitelist actually enforced.
    """
    allowed = frozenset(allowed)
    if not allowed or not allowed <= {"GET", "POST", "PATCH", "HEAD", "OPTIONS", "PUT", "DELETE"}:
        raise BookApiError(500, "internal_error")
    if request.method in allowed:
        return None
    raise _MethodNotAllowed(allowed)


# ---------------------------------------------------------------- identity


def check_identity(request, *, student=False):
    """401 for no usable identity, 403 for a non-teacher.

    A deactivated user is treated as **no identity** (401), not as a forbidden
    one: the session no longer represents a usable account, and 403 would leak
    that the account exists.
    """
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        raise BookApiError(401, "not_authenticated")
    if not user.is_active:
        raise BookApiError(401, "not_authenticated")
    if student:
        from .student_access import StudentBookAccess, require_student

        require_student(user)
        return StudentBookAccess(user)
    if not is_teacher(user):
        raise BookApiError(403, "not_teacher")
    return user


# ---------------------------------------------------------------- query


def raw_query_string(request):
    return request.META.get("QUERY_STRING", "") or ""


def check_query_guards(request, known_params):
    """Guard the raw query string before Django expands it.

    Order: total byte ceiling → duplicate known names → per-value length.
    Unknown parameters are ignored but still count toward the byte ceiling,
    which is measured on the raw string so an oversized query is never
    expanded into a QueryDict.
    """
    raw = raw_query_string(request)
    if (len(raw) > MAX_QUERY_STRING_BYTES
            or len(raw.encode("utf-8", errors="surrogatepass")) > MAX_QUERY_STRING_BYTES):
        raise BookApiError(400, "invalid_parameters",
                           params={"parameter": "query_string"})
    # Duplicates are checked on the raw string too, so `a=1&a=2` and
    # `%61=1&a=2` are both caught before any decoding of *other* fields.
    seen = {}
    for chunk in raw.split("&"):
        if not chunk:
            continue
        name = chunk.split("=", 1)[0]
        decoded = _decode_component(name)
        if decoded in known_params:
            seen[decoded] = seen.get(decoded, 0) + 1
            if seen[decoded] > 1:
                raise BookApiError(400, "invalid_parameters",
                                   params={"parameter": decoded})
    query = request.GET
    for name in known_params:
        values = query.getlist(name)
        for value in values:
            if len(value) > MAX_PARAM_VALUE_CHARS:
                raise BookApiError(400, "invalid_parameters",
                                   params={"parameter": name})
    return query


def _decode_component(value):
    from urllib.parse import unquote_plus

    return unquote_plus(value)


def parse_positive_int(value, *, field, minimum, maximum, default=None):
    """Strict positive-integer parsing for pagination.

    Accepts only ASCII digits. Returns `default` when `value` is `None` and a
    default was given. Raises `invalid_parameters` otherwise — never lets an
    `int()` failure escape as a 500.
    """
    if value is None:
        if default is not None:
            return default
        raise BookApiError(400, "invalid_parameters", params={"parameter": field})
    if isinstance(value, bool) or not isinstance(value, str):
        raise BookApiError(400, "invalid_parameters", params={"parameter": field})
    if len(value) > 10 or not value.isascii() or not value.isdigit():
        raise BookApiError(400, "invalid_parameters", params={"parameter": field})
    number = int(value)
    if number < minimum or number > maximum:
        raise BookApiError(400, "invalid_parameters",
                           params={"parameter": field})
    return number


def parse_pagination(query, kind):
    """Return `(page, page_size)` for a list route."""
    if kind not in PAGE_SIZE_LIMITS:
        raise BookApiError(500, "internal_error")
    page = parse_positive_int(query.get("page"), field="page",
                              minimum=1, maximum=PAGE_MAX,
                              default=PAGE_DEFAULT)
    page_size = parse_positive_int(
        query.get("page_size"), field="page_size", minimum=1,
        maximum=PAGE_SIZE_LIMITS[kind], default=PAGE_SIZE_DEFAULTS[kind])
    return page, page_size


# ---------------------------------------------------------------- body


def check_content_type(request):
    """Require `application/json` with an optional UTF-8 charset (F05)."""
    header = Message()
    header["Content-Type"] = request.META.get("CONTENT_TYPE") or ""
    parameters = header.get_params()
    charsets = [value for name, value in parameters[1:] if name == "charset"]
    if (header.get_content_type() != "application/json" or len(charsets) > 1
            or any(type(value) is not str or value.lower() not in ("utf-8", "utf8")
                   for value in charsets)
            or (request.META.get("HTTP_CONTENT_ENCODING") or "").strip().lower() not in ("", "identity")):
        raise BookApiError(415, "unsupported_media_type")


def declared_body_length(request):
    """Validate the framing header before performing any application read."""
    raw = request.META.get("CONTENT_LENGTH")
    if type(raw) is not str or not raw.isascii() or not raw.isdigit():
        raise BookApiError(400, "invalid_payload")
    if len(raw) > 10 or int(raw) > MAX_REQUEST_BODY_BYTES:
        raise BookApiError(413, "payload_too_large",
                           params={"limit": MAX_REQUEST_BODY_BYTES})
    return int(raw)


def read_json_body(request):
    """Read at most 64 KiB plus a sentinel from the Django-visible stream.

    WSGI's LimitedStream hides bytes outside the server's declared framing.
    Comparing against the header can detect a short read or a visible mismatch.
    """
    check_content_type(request)
    length = declared_body_length(request)
    if hasattr(request, "_body"):
        raw = request._body
    elif request._read_started:
        raise BookApiError(400, "invalid_payload")
    else:
        try:
            raw = request.read(MAX_REQUEST_BODY_BYTES + 1)
        except (UnreadablePostError, AssertionError):
            raise BookApiError(400, "invalid_payload") from None
    if len(raw) > MAX_REQUEST_BODY_BYTES:
        raise BookApiError(413, "payload_too_large",
                           params={"limit": MAX_REQUEST_BODY_BYTES})
    if len(raw) != length:
        raise BookApiError(400, "invalid_payload")
    if not raw:
        raise BookApiError(400, "invalid_json")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise BookApiError(400, "invalid_json") from None
    return parse_json_object(text)


def parse_json_object(text):
    """Strict JSON parse: top-level object, no duplicates, no NaN/Infinity."""
    try:
        value = json.loads(
            text,
            object_pairs_hook=_pairs_without_duplicates,
            parse_constant=_reject_constant,
            parse_float=_finite_float,
        )
    except _DuplicateKey as exc:
        raise BookApiError(400, "duplicate_json_key",
                           field=None) from None
    except _ConstantRejected:
        raise BookApiError(400, "invalid_payload") from None
    except RecursionError:
        raise BookApiError(400, "invalid_payload") from None
    except (ValueError, TypeError):
        raise BookApiError(400, "invalid_json") from None
    if not isinstance(value, dict):
        raise BookApiError(400, "invalid_payload")
    if _depth_exceeds(value, MAX_JSON_DEPTH):
        raise BookApiError(400, "invalid_payload")
    if _has_surrogate(value):
        raise BookApiError(400, "invalid_payload")
    return value


class _DuplicateKey(Exception):
    pass


class _ConstantRejected(Exception):
    pass


def _pairs_without_duplicates(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise _DuplicateKey(key)
        seen[key] = value
    return seen


def _reject_constant(name):
    # NaN / Infinity / -Infinity are not standard JSON.
    raise _ConstantRejected(name)


def _finite_float(literal):
    """Reject `1e999`-style literals that overflow to a non-finite float."""
    value = float(literal)
    if value != value or value in (float("inf"), float("-inf")):
        raise _ConstantRejected(literal)
    return value


def _depth_exceeds(value, limit, current=1):
    """A root object counts as depth 1, so `limit=20` rejects the 21st level."""
    if current > limit:
        return True
    if isinstance(value, dict):
        return any(_depth_exceeds(item, limit, current + 1)
                   for item in value.values())
    if isinstance(value, list):
        return any(_depth_exceeds(item, limit, current + 1) for item in value)
    return False


def _has_surrogate(value):
    """Reject lone surrogate code points, in keys and in values."""
    if isinstance(value, str):
        return any(0xD800 <= ord(ch) <= 0xDFFF for ch in value)
    if isinstance(value, dict):
        return any(_has_surrogate(key) or _has_surrogate(item)
                   for key, item in value.items())
    if isinstance(value, list):
        return any(_has_surrogate(item) for item in value)
    return False


# ---------------------------------------------------------------- field tools


def require_object_keys(payload, allowed, required):
    """Enforce a field whitelist and a required-field set (F06).

    Unknown keys are rejected **without echoing the offending name**, so a
    caller cannot reflect arbitrary text back through the error body.
    """
    unknown = payload.keys() - allowed
    if unknown:
        raise BookApiError(400, "field_invalid", field="payload")
    missing = [name for name in required if name not in payload]
    if missing:
        raise BookApiError(400, "field_invalid", field="payload",
                           fields={name: {"code": "required"}
                                   for name in missing})
    return payload


def expect_str(payload, name, *, required=True, allow_blank=True, max_chars=None):
    value = payload.get(name)
    if value is None:
        if required:
            raise BookApiError(400, "field_invalid", field=name)
        return None
    if type(value) is not str:
        raise BookApiError(400, "field_invalid", field=name)
    if not allow_blank and not value.strip():
        raise BookApiError(400, "field_invalid", field=name)
    if max_chars is not None and len(value) > max_chars:
        raise BookApiError(400, "field_invalid", field=name)
    return value


def expect_bool(payload, name, *, required=False, default=False):
    """A JSON boolean must be a real bool — not 0/1 and not a string."""
    if name not in payload:
        if required:
            raise BookApiError(400, "field_invalid", field=name)
        return default
    value = payload[name]
    if type(value) is not bool:
        raise BookApiError(400, "field_invalid", field=name)
    return value


def expect_int(payload, name, *, required=True, minimum=0, maximum=None):
    value = payload.get(name)
    if value is None:
        if required:
            raise BookApiError(400, "field_invalid", field=name)
        return None
    if type(value) is not int:
        raise BookApiError(400, "field_invalid", field=name)
    if value < minimum or (maximum is not None and value > maximum):
        raise BookApiError(400, "field_invalid", field=name)
    return value


def expect_revision(payload, name="expected_revision", *, required=True):
    return expect_int(payload, name, required=required, minimum=0, maximum=MAX_REVISION)


def expect_uuid(payload, name, *, required=True):
    """Accept 32 hexadecimal digits or the hyphenated equivalent."""
    value = payload.get(name)
    if value is None and not required:
        return None
    canonical = _uuid_text(value)
    if canonical is None:
        raise BookApiError(400, "field_invalid", field=name)
    return UUID(canonical)


def expect_decimal_string(value, *, field, allow_blank=False):
    """HTTP amounts are decimal strings. Draft slots may opt into empty values."""
    if value is None and allow_blank:
        return None
    if type(value) is not str or len(value) > MAX_PARAM_VALUE_CHARS:
        raise BookApiError(400, "field_invalid", field=field)
    text = value.strip(" \t")
    if not text and allow_blank:
        return None
    if not re.fullmatch(DECIMAL_PATTERN, text) or Decimal(text) <= 0:
        raise BookApiError(400, "field_invalid", field=field)
    return Decimal(text)


# ---------------------------------------------------------------- boundary


def guarded_view(view=None, *, resource="book"):
    """Map API failures. The route supplies its default authorization scope."""
    import functools

    if view is None:
        return functools.partial(guarded_view, resource=resource)

    @functools.wraps(view)
    def wrapper(request, *args, **kwargs):
        try:
            response = view(request, *args, **kwargs)
            return response if response is not None else _minimal_error_response()
        except (SuspiciousOperation, Http404):
            raise
        except BookApiError as exc:
            return error_response(exc)
        except PermissionDenied:
            return error_response(from_permission_denied(resource=resource))
        except ValidationError as exc:
            return error_response(from_validation_error(exc))
        except OperationalError as exc:
            if is_lock_contention(exc):
                return error_response(BookApiError(503, "book_busy"))
            return _minimal_error_response()
        except Exception:  # Boundary: do not publish unregistered exceptions.
            return _minimal_error_response()

    return wrapper


# ---------------------------------------------------------------- translation


def from_permission_denied(exc=None, *, resource):
    """Use the route's scope for unknown and unauthorized resources alike."""
    code = {
        "book": "book_not_found",
        "voucher": "voucher_not_found",
        "attachment": "attachment_not_found",
        "resource": "resource_not_found",
        "source": "resource_not_found",
    }.get(resource, "book_not_found")
    return BookApiError(404, code)


def from_validation_error(exc):
    """Map stable service codes and fixed field paths without reading messages."""
    if isinstance(exc, VoucherDiscarded):
        return BookApiError(409, "voucher_discarded", field="request_key", params={
            "same_content": exc.same_content, "discarded_at": exc.discarded_at,
        })
    if isinstance(exc, VoucherConflict):
        return BookApiError(409, "voucher_conflict", field="revision")
    if isinstance(exc, VoucherLocked):
        return BookApiError(409, "voucher_locked", field="status")

    fields = {}
    stable_fields = {"voucher_conflict": "revision", "voucher_locked": "status", "task_locked": "status",
                     "voucher_discarded": "request_key"}
    for field, item in _iter_errors(exc):
        code = getattr(item, "code", None)
        if type(code) is not str:
            code = "invalid"
        if code in {"book_busy", "voucher_busy", "book_request_conflict", "book_source_changed"}:
            return BookApiError(ERROR_STATUS[code][0], code)
        if code == "snapshot_capacity_exceeded":
            return BookApiError(422, code, field="book", params=item.params)
        if code == "payload_too_large_business":
            return BookApiError(400, code, field="payload", params=item.params)
        if code == "voucher_request_conflict" or (code == "voucher_conflict" and field == "request_key"):
            return BookApiError(409, "voucher_conflict", field="request_key")
        if code in stable_fields:
            return BookApiError(409, code, field=stable_fields[code])
        if public_field(field) is not None and field not in fields:
            fields[field] = {"code": code}
    return BookApiError(400, "field_invalid", fields=fields)


def _iter_errors(exc):
    if hasattr(exc, "error_dict"):
        for field, items in exc.error_dict.items():
            for item in items:
                yield field, item
    else:
        for item in exc.error_list:
            yield None, item
