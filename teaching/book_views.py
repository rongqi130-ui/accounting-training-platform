"""Teacher-only accounting book collection and detail HTTP operations."""
import re
from itertools import chain

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.db.models import Count
from django.http import HttpResponse

from . import book_api as api
from . import ledger_api
from .accounting_books import initialize_book_with_result, owned_books
from .book_storage import read_period_scalars, require_snapshot_backend
from .case_design import read_date
from .dynamic_ledgers import money
from .ledger_guards import SNAPSHOT_FIELDS
from .models import AccountingBook, Case, CaseResource, DynamicVoucher


_SOURCE_FIELDS = {"resource_id", "request_key", "draft_revision", "version_id"}
_QUERY_FIELDS = ("page", "page_size")
_COMPANY_PUBLIC = ("name", "industry", "scope", "background")
_UNPAIRED_SURROGATE = re.compile(r"[\ud800-\udfff]")
_MAX_BOOK_RESPONSE_BYTES = 8 * 1024 * 1024


def _ready_books(actor):
    return owned_books(actor).filter(status=AccountingBook.Status.READY)


def _period(start, end):
    start, end = read_date(start), read_date(end)
    if start is None or end is None or start > end:
        return None
    return {"start": start.isoformat(), "end": end.isoformat()}


def _periods(ids):
    return {book_id: _period(start, end) for book_id, start, end in read_period_scalars(ids)}


def _voucher_counts(ids):
    counts = {pk: {"draft": 0, "ready": 0} for pk in ids}
    grouped = DynamicVoucher.objects.filter(book_id__in=ids, status__in=("draft", "ready")
                                            ).values("book_id", "status").annotate(total=Count("pk"))
    for row in grouped:
        counts[row["book_id"]][row["status"]] = row["total"]
    return counts


def _summary(book, period):
    return {"id": str(book.pk), "status": book.status, "source_revision": book.source_revision,
            "period": period, "created_at": book.created_at.isoformat().replace("+00:00", "Z")}


def _success(payload, status=200):
    try:
        body = api._encode_json(payload)
    except (TypeError, ValueError, OverflowError):
        raise api.BookApiError(500, "internal_error") from None
    if len(body) > _MAX_BOOK_RESPONSE_BYTES:
        raise api.BookApiError(422, "snapshot_capacity_exceeded")
    return api._apply_common_headers(HttpResponse(
        body, status=status, content_type="application/json; charset=utf-8"))


def _list(request, actor):
    arguments = api.check_query_guards(request, _QUERY_FIELDS)
    page, page_size = api.parse_pagination(arguments, "books")
    require_snapshot_backend()
    books = _ready_books(actor)
    page_rows, pagination = _page(books, page, page_size)
    items = []
    if page_rows is not None:
        rows = list(page_rows.select_related("resource").only(
            "resource__title", "source_version_id", "source_revision", "status", "created_at",
        ))
        ids = [book.pk for book in rows]
        periods, counts = _periods(ids), _voucher_counts(ids)
        for book in rows:
            item = _summary(book, periods.get(book.pk))
            item.update(resource_id=book.resource_id, title=book.resource.title,
                        source_version_id=book.source_version_id, voucher_counts=counts[book.pk])
            items.append(item)
    return _success({"items": items, "pagination": pagination})


def _page(queryset, page, page_size):
    total = queryset.count()
    pages = (total + page_size - 1) // page_size
    offset = (page - 1) * page_size
    rows = queryset.order_by("-created_at", "pk")[offset:offset + page_size] if page <= pages else None
    return rows, {
        "page": page, "page_size": page_size, "total": total, "pages": pages,
    }


def _max_model_integer(model, name):
    field = model._meta.get_field(name)
    return connection.ops.integer_field_range(field.get_internal_type())[1]


def _initialize(request, actor):
    api.check_query_guards(request, ())
    payload = api.require_object_keys(api.read_json_body(request), _SOURCE_FIELDS, {"resource_id", "request_key"})
    resource = api.expect_int(payload, "resource_id", minimum=1, maximum=_max_model_integer(CaseResource, "id"))
    key = api.expect_uuid(payload, "request_key")
    source_fields = payload.keys() & {"draft_revision", "version_id"}
    if len(source_fields) != 1:
        raise api.BookApiError(400, "field_invalid", field="payload")
    field = next(iter(source_fields))
    if field == "draft_revision":
        value = api.expect_int(payload, field, maximum=_max_model_integer(CaseResource, "revision"))
    else:
        value = api.expect_int(payload, field, minimum=1, maximum=_max_model_integer(Case, "id"))
    try:
        book, created = initialize_book_with_result(actor, resource, key, **{field: value})
    except PermissionDenied as exc:
        raise api.from_permission_denied(exc, resource="source") from None
    if created:
        period = _periods([book.pk]).get(book.pk)
    else:
        context = _validated_context(book, replay=True)
        period = None if context is None else _context_period(context)
    return _success({"book": _summary(book, period), "replayed": not created}, 201 if created else 200)


@api.guarded_view
def collection(request):
    api.check_method(request, api.METHODS_GET_POST)
    actor = api.check_identity(request)
    try:
        return _list(request, actor) if request.method == "GET" else _initialize(request, actor)
    except ValidationError as exc:
        if getattr(exc, "code", None) == "internal_error":
            raise api.BookApiError(500, "internal_error") from None
        raise


def _validated_context(book, *, replay=False, validate_extra=None):
    def validate(snapshot):
        _validate_snapshot_data(snapshot)
        if validate_extra is not None:
            validate_extra(snapshot)

    try:
        return ledger_api.authorized_context(book, validate_snapshot=validate)
    except ledger_api.SnapshotCapacityExceeded as exc:
        if replay:
            if isinstance(exc, ledger_api.SnapshotStorageExceeded):
                return None
            raise api.BookApiError(500, "internal_error") from None
        raise api.BookApiError(422, "snapshot_capacity_exceeded",
                               field="book", params=exc.capacity) from None
    except ValidationError as exc:
        if not replay and any(getattr(item, "code", None) == "ledger_capacity_exceeded"
                              for _, item in api._iter_errors(exc)):
            raise api.BookApiError(422, "snapshot_capacity_exceeded", field="book") from None
        raise api.BookApiError(500, "internal_error") from None


def _validate_snapshot_data(snapshot):
    """Validate book data shared by detail and replay, including unprojected text."""
    if not isinstance(snapshot.company, dict):
        raise api.BookApiError(500, "internal_error")
    company_fields = (snapshot.company.get(name) for name in _COMPANY_PUBLIC)
    if any(value is not None and type(value) is not str for value in company_fields):
        raise api.BookApiError(500, "internal_error")
    if any(not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows)
           for rows in (snapshot.transactions, snapshot.source_documents)):
        raise api.BookApiError(500, "internal_error")

    # JSON decoding combines valid escaped pairs. Check the decoded keys and
    # values, including nested data that neither HTTP response projects.
    levels = [iter(getattr(snapshot, field) for field in SNAPSHOT_FIELDS)]
    while levels:
        for value in levels[-1]:
            if isinstance(value, str) and _UNPAIRED_SURROGATE.search(value):
                raise api.BookApiError(500, "internal_error")
            if isinstance(value, dict):
                levels.append(iter(chain(value, value.values())))
                break
            if isinstance(value, list):
                levels.append(iter(value))
                break
        else:
            levels.pop()


def _context_period(context):
    start, end = context.period
    return {"start": start.isoformat(), "end": end.isoformat()}


def _public_accounts(context):
    accounts, parents = context.chart
    return [
        {"code": code, "name": account["name"], "kind": account["kind"],
         "normal_side": account["normal_side"], "parent_code": account["parent"],
         "postable": code not in parents}
        for code, account in accounts.items()
    ]


def _detail_payload(book, context):
    snapshot = context.snapshot
    company = {name: snapshot.company.get(name) for name in _COMPANY_PUBLIC}
    payload = _summary(book, _context_period(context))
    del payload["source_revision"]
    payload.update(resource_id=book.resource_id, title=book.resource.title, company=company,
                   accounts=_public_accounts(context), opening_balances=[
        {"account": code, "debit": money(debit), "credit": money(credit)}
        for code, (debit, credit) in context.openings.items()
    ], counts={"accounts": len(context.chart[0]), "businesses": len(snapshot.transactions),
               "documents": len(snapshot.source_documents), "vouchers": _voucher_counts([book.pk])[book.pk]})
    return payload


@api.guarded_view(resource="book")
def detail(request, book_id, *, student=False):
    api.check_method(request, api.METHODS_GET)
    actor = api.check_identity(request, student=student)
    api.check_query_guards(request, ())
    books = actor.books() if student else _ready_books(actor)
    book = books.select_related("resource").filter(pk=book_id).first()
    if book is None:
        raise PermissionDenied
    payload = _detail_payload(book, _validated_context(book))
    if student:
        payload["title"] = book.source_version.title
    return _success(payload)
