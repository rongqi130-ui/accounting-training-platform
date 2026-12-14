"""GET-only formal K0 API. Service errors are projected through fixed public text."""

import logging
import re

from django.core.exceptions import PermissionDenied, TooManyFieldsSent, ValidationError
from django.db import DatabaseError
from django.http import Http404, JsonResponse
from django.utils.cache import patch_vary_headers
from django.views.decorators.csrf import csrf_exempt

from .accounting_books import require_teacher
from .dynamic_ledgers import MAX_GL_RESPONSE_BYTES
from .ledger_api import MAX_QUERY_STRING_BYTES, from_validation_error
from .student_access import StudentBookAccess
from .reports.report_service import (
    BALANCE, CALCULATORS, INCOME, ReportStateChanged, read_reports, report_payload, state_payload,
    template_payload,
)
from .reports.template import COLUMN_KEYS, ReportTemplateError, load_template
from .reports.trace import ReportTraceError, trace_payload

logger = logging.getLogger(__name__)
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
ERRORS = {
    "invalid_parameters": (400, "查询参数无效。"),
    "not_authenticated": (401, "请先登录。"),
    "book_not_found": (404, "无法访问该动态账套。"),
    "method_not_allowed": (405, "仅接受 GET 请求。"),
    "report_state_changed": (409, "数据已变化，请刷新后重试。"),
    "report_capacity_exceeded": (422, "本次查询超出系统处理能力。"),
    "report_source_invalid": (422, "账套含未通过校验的凭证。"),
    "report_column_unavailable": (422, "该项目或列不可用。"),
    "report_data_missing": (500, "报表数据缺失或损坏。"),
    "report_internal_inconsistency": (500, "报表数据校验未通过。"),
}


class InvalidQuery(ValueError):
    def __init__(self, field):
        self.field = field


def _json(data, status=200):
    response = JsonResponse(data, status=status, content_type="application/json; charset=utf-8",
                            json_dumps_params={"ensure_ascii": False})
    response["Cache-Control"] = "private, no-store"
    patch_vary_headers(response, ("Cookie",))
    return response


def _error(code, field, params=None, digest=None):
    status, message = ERRORS[code]
    details = {"code": code, "message": message, "field": field}
    if status < 500:
        details["params"] = params or {}
    payload = {"error": details}
    if digest is not None:
        payload["state"] = {"digest": digest}
    response = _json(payload, status)
    if status == 405:
        response["Allow"] = "GET"
    return response


def _parameters(request, action):
    allowed = {"state_digest"} if action in CALCULATORS else set()
    if action == "trace":
        allowed = {"report", "item", "column", "state_digest"}
    if len(request.META.get("QUERY_STRING", "").encode("utf-8")) > MAX_QUERY_STRING_BYTES:
        raise InvalidQuery("parameters")
    values = {}
    for key, options in request.GET.lists():
        if key not in allowed or len(options) != 1 or not 0 < len(options[0]) <= 128:
            raise InvalidQuery(key if key in allowed else "parameters")
        values[key] = options[0]
    if action == "trace":
        for key in ("report", "item", "column", "state_digest"):
            if key not in values:
                raise InvalidQuery(key)
        if values["report"] not in CALCULATORS:
            raise InvalidQuery("report")
        if values["column"] not in COLUMN_KEYS[values["report"]]:
            raise InvalidQuery("column")
    if "state_digest" in values and not DIGEST.fullmatch(values["state_digest"]):
        raise InvalidQuery("state_digest")
    return values


def _source_error(exc):
    translated = from_validation_error(exc)
    if translated.public_code == "ledger_capacity_exceeded":
        safe = translated.as_body()["error"].get("params", {})
        return _error("report_capacity_exceeded", "book",
                      {key: safe[key] for key in ("scope", "limit", "actual", "truncated") if key in safe})
    if translated.public_code in {"ledger_damaged_voucher", "ledger_unbalanced_voucher"}:
        return _error("report_source_invalid", "book")
    if translated.public_code in {"book_snapshot_missing", "ledger_snapshot_damaged"}:
        return _error("report_data_missing", "book")
    return _error("report_internal_inconsistency", "book")


@csrf_exempt  # There is no write method. Reject non-GET uniformly before any application work.
def report_endpoint(request, action, book_id=None, *, student=False):
    if request.method != "GET":
        return _error("method_not_allowed", "method")
    if not request.user.is_authenticated:
        return _error("not_authenticated", "book" if book_id else "template")
    try:
        actor = request.user
        if student:
            from .dynamic_training_views import automatic_book

            automatic_book(request, book_id)
            actor = StudentBookAccess(request.user)
        args = _parameters(request, action)
        if action == "template":
            require_teacher(request.user)
            payload = template_payload(load_template())
        else:
            kind = args.get("report", action)
            kinds = (BALANCE, INCOME) if action == "state" else (kind,)
            calculation = read_reports(actor, book_id, kinds, args.get("state_digest"))
            if action == "state":
                payload = state_payload(calculation)
            elif action == "trace":
                payload = trace_payload(calculation, kind, args["item"], args["column"], args["state_digest"])
            else:
                payload = report_payload(calculation, kind)
        response = _json(payload)
        if len(response.content) > MAX_GL_RESPONSE_BYTES:
            return _error("report_capacity_exceeded", "response",
                          {"scope": "response", "limit": MAX_GL_RESPONSE_BYTES, "actual": len(response.content)})
        return response
    except TooManyFieldsSent:
        return _error("invalid_parameters", "parameters")
    except InvalidQuery as error:
        return _error("invalid_parameters", error.field)
    except (Http404, PermissionDenied):
        return _error("book_not_found", "book" if book_id else "template")
    except ReportStateChanged as error:
        return _error("report_state_changed", "state_digest", digest=error.digest)
    except ReportTraceError as error:
        digest = calculation.state.state_digest if error.code == "report_state_changed" else None
        return _error(error.code, error.field, digest=digest)
    except ReportTemplateError:
        logger.exception("K0 template loading failed")
        return _error("report_data_missing", "template")
    except ValidationError as error:
        return _source_error(error)
    except (DatabaseError, ValueError, KeyError, TypeError, OverflowError):
        logger.exception("K0 report processing failed")
        return _error("report_internal_inconsistency", "book")
