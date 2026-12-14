"""HTTP views for the dynamic ledger family (3B-2H-I2, F02–F07).

The accounting, the guards and the response bytes all belong to
`ledger_api`/`dynamic_ledgers`; this module only does what an HTTP endpoint must
do and nothing else:

    method → login → resource-independent parameters → authorize →
    guarded snapshot → resource-dependent parameters → accounting → response

Every refusal is a JSON body from `ledger_api`, so the three endpoints never
emit a redirect, the login page or Django's HTML 404 for an authenticated
request. Only the framework-level paths that must stay framework-level
(`SuspiciousOperation`, CSRF failure, a genuinely unrouted URL) are left to
Django — see the module notes at the bottom.
"""
from uuid import UUID

from django.core.exceptions import PermissionDenied, SuspiciousOperation, ValidationError
from django.http import HttpResponse

from . import ledger_api as api
from .student_access import StudentBookAccess


# URL kind -> the ledger kind `ledger_api.ledger_response` expects.
LEDGER_KINDS = {
    "account": "account",
    "general": "general",
    "trial_balance": "trial",
}


def _not_authenticated():
    return api.error_response(
        api.LedgerApiError(401, "not_authenticated", field="parameters"))


def _book_not_found():
    # 3B-2H-I2 (F03): an unknown book and a book the caller may not touch are the
    # same response — identical status, body and headers — so nothing about
    # existence, capacity or damage can leak through the refusal.
    return api.error_response(
        api.LedgerApiError(404, "book_not_found", field="book"))


def _service_failure(exc):
    """Translate a service `ValidationError` into its public response."""
    return api.error_response(api.from_validation_error(exc))


def ledger_view(request, book_id, kind, *, student=False):
    """Shared implementation behind the three named endpoint functions.

    `kind` is the URL kind (`account` / `general` / `trial_balance`); the
    ledger kind passed to the safety layer is mapped through `LEDGER_KINDS`, so
    the URL spelling and the service vocabulary stay decoupled.
    """
    ledger_kind = LEDGER_KINDS[kind]

    # 1. method — before everything else, so an anonymous HEAD/POST is 405.
    # 3B-2H-A-R1 (F02): the method check is separated from the query-parameter
    # guards so identity can be resolved before `request.GET` is parsed.
    try:
        api.check_method(request)
    except api.LedgerApiError as error:
        return api.error_response(error)

    # 2. login — 401, never a redirect to the login page. This now precedes the
    # parameter rules, so an anonymous request with a malformed query string is
    # still 401 and never learns anything about the parameter contract.
    user = getattr(request, "user", None)
    if user is None or not getattr(user, "is_authenticated", False):
        return _not_authenticated()

    # 3. resource-independent parameters — still before any book lookup, so the
    # verdict cannot depend on whether the book exists.
    try:
        raw_arguments = api.check_query_guards(request, ledger_kind)
    except api.LedgerApiError as error:
        return api.error_response(error)

    # 4. authorize; an unknown id and a foreign book are indistinguishable.
    try:
        result = api.ledger_response(ledger_kind, StudentBookAccess(user) if student else user, book_id, raw_arguments)
    except PermissionDenied:
        return _book_not_found()
    except ValidationError as exc:
        return _service_failure(exc)
    except SuspiciousOperation:
        # Framework-owned boundary (e.g. TooManyFieldsSent) must keep its own
        # handling; re-raise instead of turning it into a JSON 500.
        raise
    return result


def account_ledger(request, book_id):
    """GET /ledgers/books/<uuid>/account/ — one postable account's ledger."""
    return ledger_view(request, book_id, "account")


def general_ledger(request, book_id):
    """GET /ledgers/books/<uuid>/general/ — whole-book general ledger."""
    return ledger_view(request, book_id, "general")


def trial_balance(request, book_id):
    """GET /ledgers/books/<uuid>/trial-balance/ — whole-book trial balance."""
    return ledger_view(request, book_id, "trial_balance")
