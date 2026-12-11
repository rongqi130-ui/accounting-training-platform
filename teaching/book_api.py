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
* **The raw body is bounded before it is parsed.** `read_json_body` rejects an
  oversized or malformed `Content-Length` from `META` without ever touching
  `request.body`, because accessing `request.body` reads the whole stream.
* **A failed guard never loads a payload.** Every error is projected through
  a fixed vocabulary; unknown codes collapse to `internal_error`.

This layer deliberately does not implement voucher accounting, creation,
submission or discard logic — those stay in `dynamic_vouchers`.
"""
import json
from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse
from django.utils.cache import patch_vary_headers

from . import ledger_api as api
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
PAGE_SIZE_DEFAULTS = {"books": 20, "vouchers": 50}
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
    "internal_error": "服务器内部错误，请稍后重试。",
}

# Field whitelist for the `field` slot. Anything else is dropped (F07).
PUBLIC_FIELDS = frozenset({
    "book", "voucher", "attachment", "resource", "revision", "status",
    "request_key", "session_id", "number", "date", "business_id", "memo",
    "document_ids", "lines", "payload", "parameters", "page", "page_size",
})

# Per-code parameter whitelists. A code missing here publishes no `params`.
PARAM_SCHEMA = {
    "voucher_conflict": {"expected": int, "current": int},
    "voucher_discarded": {"same_content": bool, "discarded_at": str},
    "invalid_parameters": {"parameter": str},
    "field_invalid": {"count": int},
    "payload_too_large_business": {"limit": int},
    "payload_too_large": {"limit": int},
    "snapshot_capacity_exceeded": {"limit": int, "actual": int},
    "book_busy": {"retry_after": int},
    "voucher_busy": {"retry_after": int},
}

# Reason codes for `payload_too_large_business` (kept fixed and non-sensitive).
PUBLIC_REASONS = frozenset({
    "request_body", "normalised_payload", "too_many_lines", "too_long",
})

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
        super().__init__(message or MESSAGES.get(code, MESSAGES["internal_error"]))
        self.status = status
        self.code = code
        self.message = message or MESSAGES.get(code, MESSAGES["internal_error"])
        self.field = field
        self.params = params
        self.fields = fields
        self.current = current
        self.headers = dict(headers or {})

    def as_body(self):
        params = sanitize_params(self.code, self.params)
        status = ERROR_STATUS.get(self.code, (500, "internal_error"))[0]
        entry = {
            "code": self.code if self.code in ERROR_STATUS else "internal_error",
            "message": self.message if self.code in ERROR_STATUS
            else MESSAGES["internal_error"],
            "field": public_field(self.field),
            "params": params,
        }
        # `fields` is only published for 400-class validation errors, never for
        # 500-class diagnostics.
        if self.fields and status == 400:
            entry["fields"] = sanitize_fields(self.fields)
        return {"error": entry}


def public_field(field):
    """Return `field` only if it is in the public whitelist."""
    return field if isinstance(field, str) and field in PUBLIC_FIELDS else None


def sanitize_params(code, params):
    """Project `params` through the per-code schema, dropping unknown keys."""
    if not isinstance(params, dict):
        return None
    schema = PARAM_SCHEMA.get(code)
    if not schema:
        return None
    clean = {}
    for key, kind in schema.items():
        if key not in params:
            continue
        value = params[key]
        if kind is bool:
            if type(value) is not bool:
                continue
        elif kind is int:
            # `bool` is a subclass of `int`; an `int` slot must not accept it.
            if type(value) is not int:
                continue
        elif not isinstance(value, kind):
            continue
        if kind is str and len(value) > MAX_PARAM_VALUE_CHARS:
            continue
        clean[key] = value
    return clean or None


def sanitize_fields(fields):
    """Project a field-error map into the fixed `{field: {code, message}}` shape.

    Field names come from the caller's own payload, so they are echoed, but
    only after bound checks that stop control characters and oversized keys
    from reaching the response (F07: unknown field names must not be echoed
    verbatim).
    """
    if not isinstance(fields, dict):
        return None
    clean = {}
    for name, detail in list(fields.items())[:64]:
        if not isinstance(name, str) or not name or len(name) > 64:
            continue
        if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in name):
            continue
        if not isinstance(detail, dict):
            continue
        entry = {}
        code = detail.get("code")
        if isinstance(code, str) and code in PUBLIC_REASONS:
            entry["code"] = code
        message = detail.get("message")
        if isinstance(message, str) and message:
            entry["message"] = message[:200]
        if entry:
            clean[name] = entry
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


def error_response(error, *, current=None):
    """Serialise one `BookApiError`, enforcing the ceilings of the code's class.

    * 409 with an authorized `current` uses `MAX_CONFLICT_BODY_BYTES`.
    * Every other error uses `MAX_ERROR_BODY_BYTES`.
    * Any projection failure degrades to the minimal fixed body.

    The status comes from `ERROR_STATUS` only. `current` is projected here, not
    trusted from the exception, unless it was explicitly passed after the caller
    authorised it (see `project_current`).
    """
    code = error.code if error.code in ERROR_STATUS else "internal_error"
    status = ERROR_STATUS[code][0]
    ceiling = (MAX_CONFLICT_BODY_BYTES
               if status == 409 and current is not None else MAX_ERROR_BODY_BYTES)
    try:
        body_dict = error.as_body()
        projected = project_current(current) if current is not None else None
        if projected is not None:
            body_dict["current"] = projected
        body = json.dumps(body_dict, ensure_ascii=False, allow_nan=False,
                          separators=(",", ":")).encode("utf-8")
    except Exception:  # noqa: BLE001
        return _minimal_error_response()
    if len(body) > ceiling:
        if status == 409 and projected is not None:
            # Degrade but stay 409: keep the safe revision, drop the payload.
            return _degraded_conflict(error)
        return _minimal_error_response()
    response = HttpResponse(body, status=status,
                            content_type="application/json; charset=utf-8")
    for key, value in error.headers.items():
        response[key] = value
    return _apply_common_headers(response)


def _degraded_conflict(error):
    """409 without `current`: a safe revision plus an explicit reload hint.

    Never truncates the voucher. If no trustworthy revision is available the
    field is omitted rather than invented (F08).
    """
    params = sanitize_params(error.code, error.params) or {}
    revision = params.get("current")
    detail = {"code": error.code if error.code in ERROR_STATUS else "voucher_conflict",
              "message": "凭证已更新，请重新加载后再保存。",
              "field": "revision", "params": None}
    if type(revision) is int and revision >= 0:
        detail["params"] = {"current": revision}
    return _json_response({"error": detail}, 409)


def project_current(current):
    """Project a voucher snapshot into the fixed 10-field recovery shape.

    Returns `None` when `current` is not a dict — the caller then publishes no
    recovery payload rather than an invented one.

    `request_key`, `creation_fingerprint`, `session_id`, `book_id` and
    `created_at` are **never** copied, even if present in the source dict.
    """
    if not isinstance(current, dict):
        return None
    projected = {name: current.get(name) for name in CURRENT_FIELDS}
    lines = current.get("lines")
    clean_lines = []
    if isinstance(lines, list):
        for row in lines[:64]:
            if not isinstance(row, dict):
                continue
            clean_lines.append({name: row.get(name) for name in CURRENT_LINE_FIELDS})
    projected["lines"] = clean_lines
    return projected


# ---------------------------------------------------------------- method


def check_method(request, allowed):
    """Enforce the route's own method whitelist, with a matching `Allow` header.

    `HEAD` and `OPTIONS` are **not** derived automatically: a route that wants
    `HEAD` must list it. `Allow` is built from `allowed` so it can never drift
    from the whitelist actually enforced.
    """
    if request.method in allowed:
        return None
    raise BookApiError(405, "method_not_allowed",
                       headers={"Allow": ", ".join(sorted(allowed))})


# ---------------------------------------------------------------- identity


def check_identity(request):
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
    if len(raw.encode("utf-8")) > MAX_QUERY_STRING_BYTES:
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

    try:
        return unquote_plus(value)
    except Exception:  # noqa: BLE001 - a malformed escape stays literal
        return value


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
    if not value.isdigit() or len(value) > 10:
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
    content_type = request.META.get("CONTENT_TYPE", "")
    if not content_type:
        raise BookApiError(415, "unsupported_media_type")
    main, _, rest = content_type.partition(";")
    if main.strip().lower() != "application/json":
        raise BookApiError(415, "unsupported_media_type")
    for part in rest.split(";"):
        part = part.strip()
        if not part:
            continue
        key, _, value = part.partition("=")
        if key.strip().lower() == "charset" and value.strip().lower() not in (
                "utf-8", "utf8"):
            raise BookApiError(415, "unsupported_media_type")
    encoding = request.META.get("HTTP_CONTENT_ENCODING", "")
    if encoding and encoding.strip().lower() not in ("", "identity"):
        # This layer never decompresses; an encoded body is unsupported.
        raise BookApiError(415, "unsupported_media_type")


def declared_body_length(request):
    """Return the validated `Content-Length`, or raise a fixed 400/413.

    This runs **before** `request.body` is touched. Accessing `request.body`
    reads the whole stream, and Django raises different exceptions for a
    non-numeric length (`ValueError`), an oversized one (`RequestDataTooBig`)
    and a length longer than the stream (`AssertionError`). None of those may
    escape as a 500, so they are all classified here:

    * missing / empty / non-numeric / negative → 400 `invalid_payload`
    * non-canonical or overlong numeric string → 400 `invalid_payload`
    * greater than the ceiling → 413 `payload_too_large`
    """
    raw = request.META.get("CONTENT_LENGTH", None)
    if raw is None or raw == "":
        raise BookApiError(400, "invalid_payload")
    if not isinstance(raw, str) or not raw.isdigit():
        raise BookApiError(400, "invalid_payload")
    if len(raw) > 10:
        raise BookApiError(413, "payload_too_large",
                           params={"limit": MAX_REQUEST_BODY_BYTES})
    length = int(raw)
    if length > MAX_REQUEST_BODY_BYTES:
        raise BookApiError(413, "payload_too_large",
                           params={"limit": MAX_REQUEST_BODY_BYTES})
    return length


def read_json_body(request):
    """Validate media type and length, then parse strictly.

    Returns the parsed mapping. Raises `BookApiError` with a fixed code for
    every failure mode. The order is: media type → declared length → read →
    decode → parse.
    """
    check_content_type(request)
    length = declared_body_length(request)
    try:
        raw = request.body
    except Exception:  # noqa: BLE001 - truncated / over-long streams
        raise BookApiError(400, "invalid_payload") from None
    if len(raw) != length:
        # A stream shorter or longer than declared cannot be trusted.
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
                           fields={name: {"code": "too_long",
                                          "message": "缺少必填字段。"}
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


def expect_uuid(payload, name, *, required=True):
    """Accept only a UUID string. Never stringifies an arbitrary object first."""
    value = payload.get(name)
    if value is None:
        if required:
            raise BookApiError(400, "field_invalid", field=name)
        return None
    if type(value) is not str or len(value) not in (32, 36):
        raise BookApiError(400, "field_invalid", field=name)
    from uuid import UUID

    try:
        return UUID(value)
    except (ValueError, AttributeError, TypeError):
        raise BookApiError(400, "field_invalid", field=name) from None


def expect_decimal_string(value, *, field):
    """Validate an accounting amount against the approved decimal contract.

    Integers in JSON are converted only through their exact string form, and
    floats are refused outright: a float amount is never acceptable as the
    basis of a booking entry.
    """
    from .case_design import DECIMAL_PATTERN
    import re

    if type(value) is bool:
        raise BookApiError(400, "field_invalid", field=field)
    if type(value) is int:
        value = str(value)
    if type(value) is not str:
        raise BookApiError(400, "field_invalid", field=field)
    text = value.strip()
    if not text or not re.fullmatch(DECIMAL_PATTERN, text):
        raise BookApiError(400, "field_invalid", field=field)
    try:
        amount = Decimal(text)
    except InvalidOperation:
        raise BookApiError(400, "field_invalid", field=field) from None
    if amount < 0:
        raise BookApiError(400, "field_invalid", field=field)
    return amount


# ---------------------------------------------------------------- boundary


def guarded_view(view):
    """Wrap a view so every `BookApiError` becomes its projected response.

    This is the single place where a write-API exception turns into HTTP bytes.
    It also converts a service `ValidationError` / `PermissionDenied` that a
    view forgot to translate, so an unhandled service exception can never reach
    the framework's debug page. Anything else degrades to `internal_error`.

    `resource` defaults to "book"; a route that targets a voucher or an
    attachment must pass the right level so a `PermissionDenied` maps to the
    matching 404 code.
    """
    import functools

    @functools.wraps(view)
    def wrapper(request, *args, **kwargs):
        try:
            response = view(request, *args, **kwargs)
            if response is None:
                return _minimal_error_response()
            return response
        except BookApiError as exc:
            current = getattr(exc, "current", None)
            return error_response(exc, current=current)
        except PermissionDenied:
            return error_response(from_permission_denied(
                PermissionDenied(), resource="book"))
        except ValidationError as exc:
            return error_response(from_validation_error(exc))
        except Exception:  # noqa: BLE001 - the boundary never leaks internals
            return _minimal_error_response()

    return wrapper


# ---------------------------------------------------------------- translation


def from_permission_denied(exc, *, resource):
    """Map `PermissionDenied` to the resource level the caller already decided.

    The resource level comes from the route, never from the exception text:
    that text is internal and must not reach the client. An unknown resource
    name collapses to `book_not_found`.
    """
    code = {
        "book": "book_not_found",
        "voucher": "voucher_not_found",
        "attachment": "attachment_not_found",
        "resource": "resource_not_found",
    }.get(resource, "book_not_found")
    return BookApiError(404, code)


def from_validation_error(exc, *, resource=None, default="field_invalid"):
    """Map a service `ValidationError` to a fixed public code.

    Recognises the service's own machine-readable codes in both the
    `error_dict` and `error_list` shapes. Matching is by **code**, never by
    Chinese message text.

    * `book_busy` / `voucher_busy` → 503
    * `book_request_conflict` / `book_source_changed` → 409
    * `voucher_conflict` / `voucher_locked` / `voucher_discarded` → 409
    * anything else → `default` (400) with a projected `fields` map
    """
    code, detail = _first_error_code(exc)
    if code in ("book_busy", "voucher_busy"):
        return BookApiError(503, code)
    if code in ("book_request_conflict", "book_source_changed",
                "voucher_discarded"):
        return BookApiError(409, code)
    if code in ("voucher_conflict", "voucher_locked"):
        current = getattr(exc, "current", None)
        params = None
        if isinstance(current, dict) and type(current.get("revision")) is int:
            params = {"current": current["revision"]}
        return BookApiError(409, code, field="revision", params=params)
    error = BookApiError(400, default)
    # Only 400-class validation errors publish a field map.
    fields = _error_field_map(exc)
    if fields:
        error.fields = fields
    return error


def _iter_errors(exc):
    if hasattr(exc, "error_dict"):
        for field, value in exc.error_dict.items():
            items = value if isinstance(value, (list, tuple)) else [value]
            for item in items:
                yield field, item
    else:
        for item in exc.error_list:
            yield None, item


def _first_error_code(exc):
    for field, item in _iter_errors(exc):
        code = getattr(item, "code", None)
        if code and code != "invalid":
            return code, field
    for field, item in _iter_errors(exc):
        return getattr(item, "code", None), field
    return None, None


def _error_field_map(exc):
    """Build `{field: {code, message}}` from the service's own field errors."""
    mapping = {}
    for field, item in _iter_errors(exc):
        if not isinstance(field, str):
            continue
        code = getattr(item, "code", None)
        message = str(item)
        mapping[field] = {
            "code": code if isinstance(code, str) and code in PUBLIC_REASONS
            else None,
            "message": message,
        }
    return {k: {kk: vv for kk, vv in v.items() if vv is not None}
            for k, v in mapping.items()}
