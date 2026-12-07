import json
import re
from datetime import date
from decimal import Decimal
from hashlib import sha256
from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .accounting_books import owned_books
from .case_design import BUSINESS_NUMBER_PATTERN, MAX_ENTRY_ROWS, decimal_value, read_date
from .models import AccountingBook, CaseContent, DynamicVoucher, DynamicVoucherLine
from .services import retry_sqlite_write


VOUCHER_FIELDS = {"number", "date", "business_id", "memo", "document_ids", "lines"}
LINE_FIELDS = {"account", "debit", "credit"}
RESULT_HEADER = (
    "id", "book_id", "number", "date", "business_id", "memo", "document_ids",
    "status", "revision", "created_at", "updated_at",
)


def identifier(value):
    if isinstance(value, UUID):
        return value
    try:
        return UUID(value)
    except (AttributeError, ValueError, TypeError):
        return None


def ready_books(actor, book_id):
    return owned_books(actor).filter(pk=identifier(book_id), status=AccountingBook.Status.READY)


def get_book(books):
    book = books.first()
    if book is None:
        raise PermissionDenied("无法访问该动态账套。")
    return book


def get_snapshot(book):
    try:
        return book.content_snapshot
    except CaseContent.DoesNotExist as error:
        raise ValidationError({"book": "该账套缺少录入所需的内容快照。"}) from error


def read_voucher_context(actor, book_id):
    snapshot = get_snapshot(get_book(ready_books(actor, book_id)))
    metadata = snapshot.document_attachments.values("id", "document_id", "name", "content_type")
    attachments = {str(item.pop("document_id")): item for item in metadata}
    parents = {row.get("parent_code") for row in snapshot.accounts}
    return {
        "book_id": snapshot.book_id,
        "period_start": snapshot.company["period_start"],
        "period_end": snapshot.company["period_end"],
        "accounts": [{**row, "postable": row["code"] not in parents} for row in snapshot.accounts],
        "businesses": snapshot.transactions,
        "documents": [{**row, "attachment": attachments.get(row["id"])} for row in snapshot.source_documents],
    }


def read_voucher_attachment(actor, book_id, attachment_id):
    snapshot = get_snapshot(get_book(ready_books(actor, book_id)))
    if type(attachment_id) is not int:
        raise PermissionDenied("无法访问该账套附件。")
    documents = {row["id"] for row in snapshot.source_documents}
    attachment = snapshot.document_attachments.filter(pk=attachment_id).first()
    if attachment is None or str(attachment.document_id) not in documents:
        raise PermissionDenied("无法访问该账套附件。")
    return {"name": attachment.name, "content_type": attachment.content_type, "data": bytes(attachment.data)}


def clean_header(snapshot, payload, ready, errors):
    number = payload.get("number", "")
    if not isinstance(number, str) or (number.strip() and not re.fullmatch(BUSINESS_NUMBER_PATTERN, number.strip())):
        errors["number"] = "凭证编号最多 30 位，使用字母、数字、短横线或下划线。"
        number = ""
    number = number.strip().upper()
    if ready and not number and "number" not in errors:
        errors["number"] = "请输入凭证编号。"

    memo = payload.get("memo", "")
    if not isinstance(memo, str) or len(memo.strip()) > 120:
        errors["memo"] = "摘要最多 120 个字符。"
        memo = ""
    memo = memo.strip()
    if ready and not memo and "memo" not in errors:
        errors["memo"] = "请输入凭证摘要。"

    raw_date = payload.get("date")
    voucher_date = raw_date if type(raw_date) is date else read_date(raw_date)
    if voucher_date is None and (ready or raw_date not in (None, "")):
        errors["date"] = "请输入有效的凭证日期。"
    if voucher_date is not None:
        start = read_date(snapshot.company.get("period_start"))
        end = read_date(snapshot.company.get("period_end"))
        if not start or not end or not start <= voucher_date <= end:
            errors["date"] = "凭证日期须在账套会计期间内。"

    raw_business = payload.get("business_id")
    business = identifier(raw_business)
    businesses = {row["id"] for row in snapshot.transactions}
    if (business is not None and str(business) not in businesses
            or business is None and (ready or raw_business not in (None, ""))):
        errors["business_id"] = "请选择本账套内的经济业务。"

    document_ids = []
    documents = {row["id"]: row["business_id"] for row in snapshot.source_documents}
    choices = payload.get("document_ids", [])
    if not isinstance(choices, list) or len(choices) > len(documents):
        errors["document_ids"] = "请选择有效的账套原始凭证。"
    else:
        seen = set()
        for index, value in enumerate(choices):
            document = str(identifier(value))
            field = f"document_ids.{index}"
            if document not in documents or documents[document] != str(business):
                errors[field] = "原始凭证须属于本账套的所选经济业务。"
            elif document in seen:
                errors[field] = "原始凭证重复。"
            seen.add(document)
            document_ids.append(document)
    return {"number": number, "date": voucher_date, "business_id": business, "memo": memo,
            "document_ids": document_ids, "status": DynamicVoucher.Status.READY if ready else DynamicVoucher.Status.DRAFT}


def clean_lines(snapshot, rows, ready, errors):
    if not isinstance(rows, list) or len(rows) > MAX_ENTRY_ROWS:
        errors["lines"] = f"凭证最多可录入 {MAX_ENTRY_ROWS} 行分录。"
        return []
    if ready and len(rows) < 2:
        errors["lines"] = "有效凭证至少需要两行分录。"
    accounts = {row["code"] for row in snapshot.accounts}
    parents = {row.get("parent_code") for row in snapshot.accounts}
    lines = []
    for index, raw in enumerate(rows):
        field = f"lines.{index}"
        if not isinstance(raw, dict) or raw.keys() - LINE_FIELDS:
            errors[field] = "分录行格式无效。"
            continue
        code = raw.get("account", "")
        if not isinstance(code, str) or (code and code not in accounts) or (ready and not code):
            errors[field + ".account"] = "请选择本账套内的会计科目。"
        elif code in parents:
            errors[field + ".account"] = "请选择末级科目录入分录。"
        amounts = {}
        for side in ("debit", "credit"):
            value = raw.get(side)
            if value is None or (isinstance(value, str) and not value.strip(" \t")):
                amounts[side] = None
                continue
            amount = decimal_value(value)
            if amount is None or amount <= 0:
                errors[field + "." + side] = "请输入正十进制金额，整数最多 12 位，小数最多两位。"
            amounts[side] = amount
        if amounts["debit"] and amounts["credit"]:
            errors[field + ".credit"] = "同一行只能填写借方或贷方。"
        elif ready and not (amounts["debit"] or amounts["credit"]) and not any(
            field + "." + side in errors for side in ("debit", "credit")
        ):
            errors[field + ".debit"] = "请在借方或贷方填写金额。"
        lines.append({"position": index + 1, "account_code": code, **amounts})
    if ready and "lines" not in errors and not any(key.startswith("lines.") for key in errors):
        debit, credit = (sum((line[side] or Decimal("0.00") for line in lines)) for side in ("debit", "credit"))
        if debit != credit:
            errors["lines"] = f"借贷不平衡，借方 {debit:.2f}，贷方 {credit:.2f}。"
    return lines


def clean_input(snapshot, payload, ready):
    if not isinstance(payload, dict) or payload.keys() - VOUCHER_FIELDS or type(ready) is not bool:
        raise ValidationError({"payload": "凭证输入格式无效。"})
    errors = {}
    header = clean_header(snapshot, payload, ready, errors)
    lines = clean_lines(snapshot, payload.get("lines", []), ready, errors)
    if errors:
        raise ValidationError(errors)
    return header, lines


def encode_amount(value):
    return None if value is None else format(value, ".2f")


def encode_lines(lines):
    return [{"account": row["account_code"], "debit": encode_amount(row["debit"]),
             "credit": encode_amount(row["credit"])} for row in lines]


def voucher_result(vouchers, voucher_id):
    """Serialize one scoped voucher with its ordered lines from a single statement."""
    # A LEFT JOIN preserves empty drafts. Reading the header or related manager
    # separately would allow a concurrent commit between the two statements.
    rows = list(vouchers.filter(pk=identifier(voucher_id)).order_by("lines__position").values(
        *RESULT_HEADER,
        line_id=F("lines__id"),
        account_code=F("lines__account_code"),
        debit=F("lines__debit"),
        credit=F("lines__credit"),
    ))
    if not rows:
        raise PermissionDenied("无法访问该账套凭证。")
    return {**{field: rows[0][field] for field in RESULT_HEADER},
            "lines": encode_lines(row for row in rows if row["line_id"] is not None)}


def get_voucher(book, voucher_id):
    voucher = book.vouchers.filter(pk=identifier(voucher_id)).first()
    if voucher is None:
        raise PermissionDenied("无法访问该账套凭证。")
    return voucher


def read_voucher(actor, book_id, voucher_id):
    books = ready_books(actor, book_id)
    try:
        return voucher_result(DynamicVoucher.objects.filter(book__in=books), voucher_id)
    except PermissionDenied:
        # Only reached when nothing matched, so the extra lookup cannot split a
        # successful read. It keeps the book-level error distinct from the
        # voucher-level one.
        get_book(books)
        raise


def ensure_number_available(book, number, voucher_id=None):
    if number and book.vouchers.filter(number=number).exclude(pk=voucher_id).exists():
        raise ValidationError({"number": "该账套内已使用此凭证编号。"})


def replace_lines(voucher, lines):
    voucher.lines.all().delete()
    DynamicVoucherLine.objects.bulk_create([DynamicVoucherLine(voucher=voucher, **row) for row in lines])


def write_voucher(books, operation):
    def with_book_lock():
        with transaction.atomic():
            # The first statement obtains the SQLite writer lock (or the book row lock on PostgreSQL).
            if not books.update(status=F("status")):
                raise PermissionDenied("无法访问该动态账套。")
            return operation(get_book(books))

    return retry_sqlite_write(with_book_lock, busy=ValidationError(
        {"book": ValidationError("账套暂时繁忙，请重试保存。", code="voucher_busy")}
    ))


def create_voucher(actor, book_id, request_key, payload, *, ready=False):
    books = ready_books(actor, book_id)
    key = identifier(request_key)
    if key is None:
        raise ValidationError({"request_key": "请提供有效的创建请求标识。"})

    def create(book):
        header, lines = clean_input(get_snapshot(book), payload, ready)
        canonical = json.dumps([header, encode_lines(lines)], default=str, sort_keys=True, ensure_ascii=False)
        fingerprint = sha256(canonical.encode()).hexdigest()
        voucher = book.vouchers.filter(request_key=key).first()
        if voucher is not None:
            if voucher.creation_fingerprint != fingerprint:
                raise ValidationError({"request_key": "此创建请求标识已用于不同的凭证内容。"})
            return voucher_result(book.vouchers, voucher.pk)
        ensure_number_available(book, header["number"])
        voucher = book.vouchers.create(request_key=key, creation_fingerprint=fingerprint, **header)
        replace_lines(voucher, lines)
        return voucher_result(book.vouchers, voucher.pk)

    return write_voucher(books, create)


def update_voucher(actor, book_id, voucher_id, expected_revision, payload, *, ready=False):
    books = ready_books(actor, book_id)
    if type(expected_revision) is not int or expected_revision < 0:
        raise ValidationError({"revision": "请提供有效的凭证修订号。"})

    def update(book):
        voucher = get_voucher(book, voucher_id)
        conflict = ValidationError(
            {"revision": ValidationError("凭证已更新，请重新加载后保存。", code="voucher_conflict")}
        )
        if voucher.revision != expected_revision:
            raise conflict
        header, lines = clean_input(get_snapshot(book), payload, ready)
        ensure_number_available(book, header["number"], voucher.pk)
        changed = book.vouchers.filter(pk=voucher.pk, revision=expected_revision).update(
            **header, revision=F("revision") + 1, updated_at=timezone.now(),
        )
        if not changed:
            raise conflict
        replace_lines(voucher, lines)
        return voucher_result(book.vouchers, voucher.pk)

    return write_voucher(books, update)
