"""HTTP interfaces for teacher accounting vouchers."""
import json
import ntpath
import re
import unicodedata
from decimal import Decimal
from urllib.parse import quote
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import connection
from django.db.models import Exists, FilteredRelation, Func, OuterRef, Q, TextField
from django.db.models.expressions import RawSQL
from django.db.models.functions import Cast, Length
from django.http import HttpResponse

from . import book_api as api
from . import dynamic_vouchers as vouchers
from .attachment_validation import ATTACHMENT_FORMATS, ATTACHMENT_LIMIT
from .book_storage import require_snapshot_backend
from .book_views import _page, _public_accounts, _success, _validated_context
from .case_design import (
    BUSINESS_NUMBER_PATTERN, BUSINESS_TYPES, DOCUMENT_FIELDS, DOCUMENT_TYPES, MAX_ENTRY_ROWS,
    decimal_value, document_fields,
)
from .models import CaseDocumentAttachment, DynamicVoucher, DynamicVoucherLine
from .student_access import StudentBookAccess


_ATTACHMENT_TYPES = frozenset(spec[0] for spec in ATTACHMENT_FORMATS.values())


def _internal_error():
    return api.BookApiError(500, "internal_error")


def _get_actor(request, parameters=(), *, allowed=api.METHODS_GET, student=False):
    api.check_method(request, allowed)
    actor = api.check_identity(request, student=student)
    return actor, api.check_query_guards(request, parameters)


def _snapshot_id(row, seen):
    value = api._uuid_text(row.get("id"))
    if value is None or value in seen:
        raise _internal_error()
    seen.add(value)
    return value


def _snapshot_value(value, field_type):
    if field_type == "date":
        value = api._public_date(value)
    elif field_type == "amount":
        amount = decimal_value(value)
        value = vouchers.encode_amount(amount) if amount else None
    if type(value) is not str or not value:
        raise _internal_error()
    return value


def _snapshot_records(snapshot):
    """Check public snapshot records and allow only fields for each document type."""
    business_ids = set()
    businesses = []
    for row in snapshot.transactions:
        number = row.get("number")
        kind = row.get("kind")
        if (type(number) is not str or not re.fullmatch(BUSINESS_NUMBER_PATTERN, number)
                or type(kind) is not str or kind not in BUSINESS_TYPES):
            raise _internal_error()
        businesses.append({
            "id": _snapshot_id(row, business_ids), "number": number, "kind": kind,
            "date": _snapshot_value(row.get("date"), "date"),
            "description": _snapshot_value(row.get("description"), "text"),
            "amount": _snapshot_value(row.get("amount"), "amount"),
        })
    documents = []
    document_ids = set()
    for row in snapshot.source_documents:
        business_id, kind, fields = api._uuid_text(row.get("business_id")), row.get("kind"), row.get("fields")
        if (business_id not in business_ids or type(kind) is not str or kind not in DOCUMENT_TYPES
                or type(fields) is not dict):
            raise _internal_error()
        documents.append({"id": _snapshot_id(row, document_ids), "business_id": business_id, "kind": kind,
                          "fields": {name: _snapshot_value(fields.get(name), DOCUMENT_FIELDS[name][1])
                                     for name in document_fields(kind)}})
    return businesses, documents


def _recording_context(books):
    book = vouchers.get_book(books)
    records = None

    def validate(snapshot):
        nonlocal records
        records = _snapshot_records(snapshot)

    context = _validated_context(book, validate_extra=validate)
    return book, context, records


def _scoped_attachments(books, snapshot, documents):
    # JSON is a single bound parameter even when a snapshot has many documents.
    sql = ("SELECT doc_id FROM JSON_TABLE(%s, '$[*]' COLUMNS(doc_id CHAR(32) PATH '$')) AS docs"
           if connection.vendor == "mysql" else "SELECT value FROM json_each(%s)")
    document_ids = RawSQL(sql,
                          (json.dumps([UUID(row["id"]).hex for row in documents]),))
    return CaseDocumentAttachment.objects.alias(
        snapshot_documents=Cast("content__source_documents", TextField()),
    ).filter(
        content_id=snapshot.content_id, content__book__in=books,
        snapshot_documents=snapshot.source_documents_storage, document_id__in=document_ids,
    )


def _safe_filename(value):
    if type(value) is not str:
        return "attachment"
    filename = ntpath.basename(value)
    filename = "".join(char for char in filename if not unicodedata.category(char).startswith("C")).strip()
    if not filename or filename in {".", ".."} or len(filename) > 180:
        return "attachment"
    return filename


@api.guarded_view
def context(request, book_id, *, student=False):
    actor, _ = _get_actor(request, student=student)
    books = vouchers.ready_books(actor, book_id)
    book, recording, (businesses, documents) = _recording_context(books)
    attachments = vouchers.context_attachment_metadata(_scoped_attachments(books, recording.snapshot, documents))
    for document_id, metadata in attachments.items():
        metadata.update(document_id=document_id, name=_safe_filename(metadata["name"]))
    start, end = recording.period
    return _success(vouchers.context_result(
        str(book.pk), start.isoformat(), end.isoformat(), _public_accounts(recording),
        businesses, documents, attachments,
    ))


def _page_items(page):
    # MySQL rejects LIMIT inside an IN/ALL/ANY subquery (ER_NOT_SUPPORTED_YET,
    # 1235). Resolve the already-sliced page identifiers first: one bounded
    # lookup for the page, then one bounded line join for the whole page. The
    # query count stays constant regardless of page size.
    page_ids = list(page.values_list("pk", flat=True))
    if not page_ids:
        return []
    # The unique (voucher, position) constraint caps the join at 30 lines per
    # voucher. Detect any out-of-range line in the same statement, even when
    # valid positions are all present. Never return partial statistics.
    positions = Q(lines__position__range=(1, MAX_ENTRY_ROWS))
    invalid_lines = DynamicVoucherLine.objects.filter(voucher_id=OuterRef("pk")).exclude(
        position__range=(1, MAX_ENTRY_ROWS))
    rows = DynamicVoucher.objects.filter(pk__in=page_ids).annotate(
        page_lines=FilteredRelation("lines", condition=positions),
        invalid_lines=Exists(invalid_lines),
    ).order_by("-created_at", "pk", "page_lines__position").values(
        *api.VOUCHER_SUMMARY_FIELDS, "invalid_lines", **vouchers.voucher_line_columns("page_lines", guarded=True),
    )

    items = []
    from itertools import groupby
    for _, group in groupby(rows.iterator(chunk_size=256), key=lambda row: row["id"]):
        group = list(group)
        item = api.project_voucher_summary(group[0])
        if item is None or group[0]["invalid_lines"]:
            raise _internal_error()
        lines = [vouchers.stored_line_result(row) for row in group if row["line_id"] is not None]
        if any(api.project_voucher_line(line, index) is None for index, line in enumerate(lines, 1)):
            raise _internal_error()
        _check_ready_lines(item, lines)
        item.update(line_count=len(lines))
        for side in ("debit", "credit"):
            total = sum((Decimal(line[side]) for line in lines if line[side] is not None), Decimal("0.00"))
            item[side + "_total"] = vouchers.encode_amount(total)
        items.append(item)
    return items


def _check_ready_lines(header, lines):
    if header["status"] == "ready" and (
        not all(header[field] for field in ("number", "date", "business_id", "memo"))
        or len(lines) < 2 or any(not line["account"] or (line["debit"] is None and line["credit"] is None)
                               for line in lines)
    ):
        raise _internal_error()


@api.guarded_view
def collection(request, book_id, *, student=False):
    actor, query = _get_actor(request, ("page", "page_size", "status", "number"), allowed=api.METHODS_GET_POST, student=student)
    if request.method == "POST":
        return _create(request, actor, book_id)
    page, page_size = api.parse_pagination(query, "vouchers")
    status = query.get("status")
    if status is not None and status not in DynamicVoucher.Status.values:
        raise api.BookApiError(400, "invalid_parameters", field="status")
    require_snapshot_backend()
    books = vouchers.ready_books(actor, book_id)
    vouchers.get_book(books)
    query_set = DynamicVoucher.objects.filter(book__in=books)
    if status is not None:
        query_set = query_set.filter(status=status)
    if "number" in query:
        query_set = query_set.filter(number=query["number"])
    rows, pagination = _page(query_set, page, page_size)
    return _success({"items": [] if rows is None else _page_items(rows), "pagination": pagination})


@api.guarded_view(resource="voucher")
def detail(request, book_id, voucher_id, *, student=False):
    actor, _ = _get_actor(request, allowed=api.METHODS_GET_PATCH, student=student)
    if request.method == "PATCH":
        return _update(request, actor, book_id, voucher_id)
    require_snapshot_backend()
    current = api.project_voucher_detail(vouchers.read_voucher_with_positions(actor, book_id, voucher_id))
    if current is None:
        raise _internal_error()
    _check_ready_lines(current, current["lines"])
    return _success(current)


def _write_payload(request, *, editing):
    body = api.read_json_body(request)
    controls = {"expected_revision", "replay"} if editing else {"request_key"}
    required = vouchers.VOUCHER_FIELDS | {"expected_revision"} if editing else {"request_key"}
    api.require_object_keys(body, vouchers.VOUCHER_FIELDS | controls | {"ready", "session_id"}, sorted(required))
    ready = api.expect_bool(body, "ready")
    session = api.expect_uuid(body, "session_id", required=False)
    payload = {name: value for name, value in body.items() if name in vouchers.VOUCHER_FIELDS}
    vouchers.check_payload_size(payload, guarded=True)

    if payload.get("business_id") not in (None, ""):
        api.expect_uuid(payload, "business_id")
    if "document_ids" in payload:
        documents = payload["document_ids"]
        if type(documents) is not list:
            raise api.BookApiError(400, "field_invalid", field="document_ids")
        for index, value in enumerate(documents):
            field = f"document_ids.{index}"
            api.expect_uuid({field: value}, field)
    rows = payload.get("lines", [])
    if type(rows) is not list:
        raise api.BookApiError(400, "field_invalid", field="lines")
    for index, row in enumerate(rows):
        if type(row) is not dict or row.keys() - vouchers.LINE_FIELDS:
            raise api.BookApiError(400, "field_invalid", field=f"lines.{index}")
        for side in ("debit", "credit"):
            api.expect_decimal_string(row.get(side), field=f"lines.{index}.{side}", allow_blank=True)
    return body, payload, ready, session


def _saved_voucher(result):
    projected = api.project_voucher_detail(result)
    if projected is None:
        raise _internal_error()
    _check_ready_lines(projected, projected["lines"])
    return projected


def _create(request, actor, book_id):
    body, payload, ready, session = _write_payload(request, editing=False)
    key = api.expect_uuid(body, "request_key")

    def prepare(result, created):
        return _success({"voucher": _saved_voucher(result), "replayed": not created}, 201 if created else 200)

    return vouchers.create_voucher_with_result(actor, book_id, key, payload, ready=ready, session_id=session,
                                               prepare=prepare)


def _update(request, actor, book_id, voucher_id):
    body, payload, ready, session = _write_payload(request, editing=True)
    revision = api.expect_revision(body)
    replay = api.expect_bool(body, "replay")
    outcome = vouchers.update_voucher_with_recovery(
        actor, book_id, voucher_id, revision, payload, ready=ready, session_id=session, replay=replay,
        prepare=lambda result: _success({"voucher": _saved_voucher(result)}),
    )
    return _write_response(request, actor, book_id, voucher_id, outcome)


def _write_response(request, actor, book_id, voucher_id, outcome):
    kind, result = outcome
    if kind == "saved":
        return result

    def load_authorized_conflict(current_actor, current_book_id, current_voucher_id):
        # The result originated from the very operation that checked revision
        # and locked the authorized book. Do not query or trust an exception.
        if (current_actor.pk, current_book_id, current_voucher_id) != (actor.pk, book_id, voucher_id):
            raise PermissionDenied
        return kind, result

    return api.recover_voucher_conflict(
        request, book_id=book_id, voucher_id=voucher_id, load_authorized_conflict=load_authorized_conflict,
        identity=lambda current: api.check_identity(current, student=isinstance(actor, StudentBookAccess)),
    )


def _state_controls(request, *, student):
    actor, _ = _get_actor(request, allowed=api.METHODS_POST, student=student)
    body = api.read_json_body(request)
    api.require_object_keys(body, {"expected_revision", "session_id"}, ("expected_revision",))
    return actor, api.expect_revision(body), api.expect_uuid(body, "session_id", required=False)


@api.guarded_view(resource="voucher")
def reopen(request, book_id, voucher_id, *, student=False):
    actor, revision, session = _state_controls(request, student=student)
    outcome = vouchers.reopen_voucher_with_recovery(
        actor, book_id, voucher_id, revision, session_id=session,
        prepare=lambda result, already: _success({"voucher": _saved_voucher(result), "already_draft": already}),
    )
    return _write_response(request, actor, book_id, voucher_id, outcome)


@api.guarded_view
def discard(request, book_id, voucher_id, *, student=False):
    actor, revision, session = _state_controls(request, student=student)
    outcome = vouchers.discard_draft_with_recovery(
        actor, book_id, voucher_id, revision, session_id=session,
        prepare=lambda result: _success({**result, "id": str(result["id"])}),
    )
    return _write_response(request, actor, book_id, voucher_id, outcome)


@api.guarded_view(resource="attachment")
def attachment(request, book_id, attachment_id, *, student=False):
    actor, _ = _get_actor(request, student=student)
    books = vouchers.ready_books(actor, book_id)
    _, recording, (_, documents) = _recording_context(books)
    # The type, ownership, MIME, non-empty and size predicates are all
    # evaluated in the single statement returning the bytes. No prior
    # attachment probe can be raced, including by same-length updates.
    scope = _scoped_attachments(books, recording.snapshot, documents)
    if connection.vendor == "mysql":
        # MySQL stores the attachment as LONGBLOB: every non-NULL value is
        # binary and LENGTH() counts bytes. The range predicate keeps the
        # non-empty and 2 MiB checks in the same statement that returns bytes.
        row = scope.alias(stored_bytes=Length("data")).filter(
            pk=attachment_id, content_type__in=_ATTACHMENT_TYPES,
            stored_bytes__range=(1, ATTACHMENT_LIMIT),
        ).values_list("name", "content_type", "data").first()
    else:
        # SQLite is dynamically typed: require an actual BLOB value as well.
        row = scope.alias(
            stored_bytes=Length("data"), storage_type=Func("data", function="typeof", output_field=TextField()),
        ).filter(
            pk=attachment_id, content_type__in=_ATTACHMENT_TYPES,
            storage_type="blob", stored_bytes__range=(1, ATTACHMENT_LIMIT),
        ).values_list("name", "content_type", "data").first()
    if row is None:
        raise PermissionDenied
    name, content_type, data = row
    response = HttpResponse(data, content_type=content_type)
    response["Content-Disposition"] = "inline; filename*=UTF-8''" + quote(_safe_filename(name), safe="")
    response["Content-Length"] = len(data)
    response["X-Content-Type-Options"] = "nosniff"
    return api._apply_common_headers(response)
