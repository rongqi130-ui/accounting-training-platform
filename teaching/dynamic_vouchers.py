import json
import re
from datetime import date
from decimal import Decimal
from hashlib import sha256
from uuid import UUID

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, OperationalError, connection, transaction
from django.db.models import BinaryField, CharField, F, Func, IntegerField
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from .accounting_books import owned_books
from .case_design import BUSINESS_NUMBER_PATTERN, MAX_ENTRY_ROWS, decimal_value, read_date
from .models import (
    AccountingBook, CaseContent, DiscardedVoucherRequest, DynamicVoucher, DynamicVoucherLine,
)
from .services import is_teacher, retry_sqlite_write
from .student_access import StudentBookAccess, require_open, require_student


VOUCHER_FIELDS = {"number", "date", "business_id", "memo", "document_ids", "lines"}
LINE_FIELDS = {"account", "debit", "credit"}
RESULT_HEADER = (
    "id", "book_id", "number", "date", "business_id", "memo", "document_ids",
    "status", "revision", "session_id", "created_at", "updated_at",
)
# 一份完整凭证远小于该上限：30 行分录加表头约 3 KB。上限只用于挡住异常输入。
MAX_DRAFT_PAYLOAD_BYTES = 65536
MAX_REVISION = connection.ops.integer_field_range(
    DynamicVoucher._meta.get_field("revision").get_internal_type()
)[1]


class VoucherConflict(ValidationError):
    """修订号已过期。`current` 是服务器当前版本，供调用方安全恢复。"""

    def __init__(self, message="凭证已更新，请重新加载后保存。", *, current=None):
        super().__init__({"revision": ValidationError(message, code="voucher_conflict")})
        self.current = current


class VoucherLocked(ValidationError):
    """已校验通过的凭证不允许被草稿保存或放弃操作静默改变状态。"""

    def __init__(self, message="该凭证已校验通过，请先恢复为未完成状态再保存草稿。", *, current=None):
        super().__init__({"status": ValidationError(message, code="voucher_locked")})
        self.current = current


class VoucherDiscarded(ValidationError):
    """该创建请求已被成功放弃，不得用同一请求标识重新生成凭证。

    字段 `request_key`，错误代码 `voucher_discarded`。`same_content` 说明重放的
    内容是否与被放弃的那份相同；`discarded_at` 是放弃时间。调用方应改用新的请求
    标识重新创建，凭证编号此时已释放、可继续使用。
    """

    SAME = "该创建请求已被放弃，不会重新生成凭证；如需新建请使用新的请求标识。"
    DIFFERENT = "该创建请求已被放弃，不能用于不同的凭证内容；如需新建请使用新的请求标识。"

    def __init__(self, *, same_content=True, discarded_at=None):
        super().__init__({"request_key": ValidationError(
            self.SAME if same_content else self.DIFFERENT, code="voucher_discarded")})
        self.same_content = same_content
        self.discarded_at = discarded_at


def identifier(value):
    if isinstance(value, UUID):
        return value
    try:
        return UUID(value)
    except (AttributeError, ValueError, TypeError):
        return None


def ready_books(actor, book_id):
    if isinstance(actor, StudentBookAccess):
        return actor.books().filter(pk=identifier(book_id))
    return owned_books(actor).filter(pk=identifier(book_id), status=AccountingBook.Status.READY)


def session_identifier(value):
    """编辑会话标识只做归属记录，不参与授权；缺失时按无会话处理。"""
    if value in (None, ""):
        return None
    session = identifier(value)
    if session is None:
        raise ValidationError({"session_id": "请提供有效的编辑会话标识。"})
    return session


def check_payload_size(payload, *, guarded=False):
    lines = payload.get("lines")
    if isinstance(lines, list) and len(lines) > MAX_ENTRY_ROWS:
        raise ValidationError({"lines": f"凭证最多可录入 {MAX_ENTRY_ROWS} 行分录。"})
    try:
        size = len(json.dumps(payload, default=str, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError) as error:
        raise ValidationError({"payload": "凭证输入格式无效。"}) from error
    if size > MAX_DRAFT_PAYLOAD_BYTES:
        raise ValidationError({"payload": ValidationError(
            f"凭证内容超过 {MAX_DRAFT_PAYLOAD_BYTES} 字节上限。",
            code="payload_too_large_business" if guarded else None,
            params={"limit": MAX_DRAFT_PAYLOAD_BYTES} if guarded else None,
        )})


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
    attachments = context_attachment_metadata(snapshot.document_attachments)
    parents = {row.get("parent_code") for row in snapshot.accounts}
    return context_result(
        snapshot.book_id, snapshot.company["period_start"], snapshot.company["period_end"],
        [{**row, "postable": row["code"] not in parents} for row in snapshot.accounts],
        snapshot.transactions, snapshot.source_documents, attachments,
    )


def context_attachment_metadata(attachments):
    metadata = attachments.values("id", "document_id", "name", "content_type")
    attachments = {str(item.pop("document_id")): item for item in metadata}
    return attachments


def context_result(book_id, period_start, period_end, accounts, businesses, documents, attachments):
    return {
        "book_id": book_id, "period_start": period_start, "period_end": period_end,
        "accounts": accounts, "businesses": businesses,
        "documents": [{**row, "attachment": attachments.get(row["id"])} for row in documents],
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


def clean_input(snapshot, payload, ready, *, guarded=False):
    if not isinstance(payload, dict) or payload.keys() - VOUCHER_FIELDS or type(ready) is not bool:
        raise ValidationError({"payload": "凭证输入格式无效。"})
    check_payload_size(payload, guarded=guarded)
    errors = {}
    header = clean_header(snapshot, payload, ready, errors)
    lines = clean_lines(snapshot, payload.get("lines", []), ready, errors)
    if errors:
        raise ValidationError(errors)
    return header, lines


def encode_amount(value):
    return None if value is None else format(value, ".2f")


def encode_lines(lines, *, include_position=False):
    encoded = [{"account": row["account_code"], "debit": encode_amount(row["debit"]),
                "credit": encode_amount(row["credit"])} for row in lines]
    if include_position:
        for line, row in zip(encoded, lines):
            line["position"] = row["position"]
    return encoded


class StoredVoucherAmount(Func):
    """Validate a stored numeric amount before converting it to decimal text."""

    output_field = CharField()
    # SQLite numeric affinity stores valid 14-digit amounts as integer/real.
    # ROUND is only an equality check on scale; CAST then emits decimal text.
    template = (
        "CASE WHEN %(expressions)s IS NULL THEN NULL "
        "WHEN typeof(%(expressions)s) IN ('integer', 'real') "
        "AND %(expressions)s > 0 AND %(expressions)s < 1000000000000 "
        "AND %(expressions)s = round(%(expressions)s, 2) "
        "THEN CAST(%(expressions)s AS TEXT) ELSE 'invalid' END"
    )

    def as_mysql(self, compiler, connection, **extra_context):
        # MySQL stores the amount in DECIMAL(14,2): NULL stays NULL, and the
        # value is exact decimal (no float conversion). The range/scale checks
        # keep the same rejection semantics for out-of-contract stored values;
        # CAST(... AS CHAR) preserves the two-decimal scale.
        return self.as_sql(compiler, connection, template=(
            "CASE WHEN %(expressions)s IS NULL THEN NULL "
            "WHEN %(expressions)s > 0 AND %(expressions)s < 1000000000000 "
            "AND %(expressions)s = ROUND(%(expressions)s, 2) "
            "THEN CAST(%(expressions)s AS CHAR) ELSE 'invalid' END"
        ), **extra_context)


def voucher_line_columns(relation, *, guarded, include_position=False):
    columns = {"line_id": F(f"{relation}__id"), "account_code": F(f"{relation}__account_code")}
    for side in ("debit", "credit"):
        ref = f"{relation}__{side}"
        columns[side] = StoredVoucherAmount(ref) if guarded else F(ref)
    if guarded or include_position:
        columns["position"] = F(f"{relation}__position")
    return columns


def _voucher_result(vouchers, voucher_id, *, guarded, expected_lines=None):
    """Serialize one scoped voucher with its ordered lines from a single statement."""
    verify_lines = expected_lines is not None
    include_position = guarded or verify_lines
    # SQLite's DecimalField conversion can round off unexpected stored precision.
    check_stored_amounts = guarded or (verify_lines and connection.vendor == "sqlite")
    # A LEFT JOIN preserves empty drafts. Reading the header or related manager
    # separately would allow a concurrent commit between the two statements.
    query = vouchers.filter(pk=identifier(voucher_id)).order_by("lines__position").values(
        *RESULT_HEADER, **voucher_line_columns(
            "lines", guarded=check_stored_amounts, include_position=include_position))
    rows = list(query[:MAX_ENTRY_ROWS + 1] if include_position else query)
    if not rows:
        raise PermissionDenied("无法访问该账套凭证。")
    lines = [row for row in rows if row["line_id"] is not None]
    saved_lines = ([stored_line_result(row) for row in lines] if check_stored_amounts
                   else encode_lines(lines, include_position=include_position))
    if verify_lines and saved_lines != encode_lines(expected_lines, include_position=True):
        raise DatabaseError("Stored voucher lines differ from the requested write.")
    if verify_lines and not guarded:
        # The legacy services expose the same line dictionaries as before.
        for line in saved_lines:
            del line["position"]
    return {**{field: rows[0][field] for field in RESULT_HEADER}, "lines": saved_lines}


def stored_line_result(row):
    """Preserve empty slots and leave invalid values for the HTTP validator."""
    result = {"position": row["position"], "account": row["account_code"]}
    for side in ("debit", "credit"):
        value = row[side]
        result[side] = value if value in (None, "invalid") else encode_amount(Decimal(value))
    return result


def voucher_result(vouchers, voucher_id):
    return _voucher_result(vouchers, voucher_id, guarded=False)


def get_voucher(book, voucher_id):
    voucher = book.vouchers.filter(pk=identifier(voucher_id)).first()
    if voucher is None:
        raise PermissionDenied("无法访问该账套凭证。")
    return voucher


def read_voucher(actor, book_id, voucher_id):
    return _read_voucher(actor, book_id, voucher_id, guarded=False)


def read_voucher_with_positions(actor, book_id, voucher_id):
    """HTTP read using the legacy scope and result query, with bounded stored lines."""
    return _read_voucher(actor, book_id, voucher_id, guarded=True)


def _read_voucher(actor, book_id, voucher_id, *, guarded):
    books = ready_books(actor, book_id)
    if guarded:
        # Authorize the book before touching voucher rows. The joined voucher
        # read must never run for a book the actor may not read, even though its
        # scope would return nothing: the statement is the leak, not the row.
        get_book(books)
    try:
        vouchers = DynamicVoucher.objects.filter(book__in=books)
        if guarded:
            return _voucher_result(vouchers, voucher_id, guarded=True)
        return voucher_result(vouchers, voucher_id)
    except PermissionDenied:
        if guarded:
            raise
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


def lock_book_for_write(books):
    """Acquire the single writer lock for one authorized accounting book.

    SQLite serializes writers with the database write lock taken by the no-op
    UPDATE. MySQL uses an explicit row lock on only the accounting book row:
    all voucher mutations for that book share it, while other books/students
    stay independent. The joined authorization tables are deliberately not
    locked so the global lock order stays Task -> AccountingBook.
    """
    if connection.vendor == "mysql":
        try:
            book = books.select_for_update(of=("self",)).first()
        except OperationalError as error:
            if error.args[:1] == (1205,):
                raise ValidationError({"book": ValidationError(
                    "账套暂时繁忙，请重试保存。", code="voucher_busy")}) from error
            raise
        if book is None:
            raise PermissionDenied("无法访问该动态账套。")
        return book
    if not books.update(status=F("status")):
        raise PermissionDenied("无法访问该动态账套。")
    return None


def write_voucher(books, operation, *, actor=None, prepare=None):
    def with_book_lock():
        with transaction.atomic():
            locked = lock_book_for_write(books)
            if actor is not None:
                # The writer lock precedes this fresh role check. A revocation
                # committed since request authentication cannot authorize a read.
                principal = get_user_model()._default_manager.only("id", "is_active").filter(pk=actor.pk).first()
                if principal is None:
                    raise PermissionDenied("无法访问该动态账套。")
                if isinstance(actor, StudentBookAccess):
                    require_student(principal)
                elif not is_teacher(principal):
                    raise PermissionDenied("无法访问该动态账套。")
            book = locked if locked is not None else get_book(books)
            if isinstance(actor, StudentBookAccess):
                require_open(book.student_task)
            result = operation(book)
            # HTTP prepares the success response before the write can commit.
            return prepare(*result) if prepare is not None else result

    return retry_sqlite_write(with_book_lock, busy=ValidationError(
        {"book": ValidationError("账套暂时繁忙，请重试保存。", code="voucher_busy")}
    ))


def _write_snapshot(book):
    # Share W3's recording validation with the writer. The book comes only
    # from write_voucher's scoped lookup under the writer lock.
    from .book_views import _validated_context
    from .voucher_views import _snapshot_records

    if connection.vendor == "mysql":
        # Lock only the scoped snapshot identity, after the book, before measuring bytes.
        CaseContent.objects.select_for_update().filter(book_id=book.pk).values_list("pk", flat=True).first()
    return _validated_context(book, validate_extra=_snapshot_records).snapshot


def _write_input(snapshot, payload, ready, *, guarded):
    header, lines = clean_input(snapshot, payload, ready, guarded=guarded)
    if guarded:
        # UUIDs, amounts and omitted draft slots can expand when normalized.
        normalized = {name: value for name, value in header.items() if name != "status"}
        check_payload_size({**normalized, "lines": encode_lines(lines)}, guarded=True)
    return header, lines


def create_voucher(actor, book_id, request_key, payload, *, ready=False, session_id=None):
    result, _ = _create_voucher(actor, book_id, request_key, payload,
                                ready=ready, session_id=session_id, guarded=False)
    return result


def create_voucher_with_result(actor, book_id, request_key, payload, *, ready=False, session_id=None,
                               prepare=None):
    """Return the guarded voucher result and whether this transaction created it."""
    return _create_voucher(actor, book_id, request_key, payload,
                           ready=ready, session_id=session_id, guarded=True, prepare=prepare)


def _create_voucher(actor, book_id, request_key, payload, *, ready, session_id, guarded, prepare=None):
    books = ready_books(actor, book_id)
    key = identifier(request_key)
    if key is None:
        raise ValidationError({"request_key": "请提供有效的创建请求标识。"})
    session = session_identifier(session_id)

    def create(book):
        snapshot = _write_snapshot(book) if guarded else get_snapshot(book)
        header, lines = _write_input(snapshot, payload, ready, guarded=guarded)
        canonical = json.dumps([header, encode_lines(lines)], default=str, sort_keys=True, ensure_ascii=False)
        fingerprint = sha256(canonical.encode()).hexdigest()

        def reject_discarded_key():
            tombstone = book.discarded_voucher_requests.filter(request_key=key).first()
            if tombstone is not None:
                raise VoucherDiscarded(same_content=tombstone.creation_fingerprint == fingerprint,
                                       discarded_at=tombstone.discarded_at)

        if guarded:
            reject_discarded_key()
        voucher = book.vouchers.filter(request_key=key).first()
        if voucher is not None:
            if voucher.creation_fingerprint != fingerprint:
                raise ValidationError({"request_key": ValidationError(
                    "此创建请求标识已用于不同的凭证内容。",
                    code="voucher_request_conflict" if guarded else None,
                )})
            result = _voucher_result(book.vouchers, voucher.pk, guarded=guarded)
            if guarded:
                transaction.set_rollback(True)  # Release the lock without committing the no-op UPDATE.
            return result, False
        # 放弃过的请求键仍留墓碑：旧创建请求不能把已放弃的草稿重新建出来。
        if not guarded:
            reject_discarded_key()
        ensure_number_available(book, header["number"])
        voucher = book.vouchers.create(
            request_key=key, creation_fingerprint=fingerprint, session_id=session, **header,
        )
        replace_lines(voucher, lines)
        return _voucher_result(book.vouchers, voucher.pk, guarded=guarded, expected_lines=lines), True

    return write_voucher(books, create, actor=actor if guarded or isinstance(actor, StudentBookAccess) else None, prepare=prepare)


def matches_saved(voucher, header, lines):
    """判断服务器当前版本是否正是这份输入保存后的结果，用于重放确认。"""
    if (voucher.number, voucher.date, voucher.business_id, voucher.memo,
            list(voucher.document_ids), voucher.status) != (
            header["number"], header["date"], header["business_id"], header["memo"],
            header["document_ids"], header["status"]):
        return False
    stored = [(row.account_code, row.debit, row.credit) for row in voucher.lines.all()]
    return stored == [(row["account_code"], row["debit"], row["credit"]) for row in lines]


def update_voucher(actor, book_id, voucher_id, expected_revision, payload, *,
                   ready=False, session_id=None, replay=False):
    """按修订号保存凭证。

    `replay=True` 时，若服务器已接受同一份内容（修订号恰好多 1 且内容一致），
    返回该结果而不是冲突，用于响应丢失后的重试。

    普通修改不能把已校验凭证退回未完成：`ready=False` 命中 `ready` 凭证时抛
    `VoucherLocked`；显式退回只走 `reopen_voucher`。
    """
    return _update_voucher(actor, book_id, voucher_id, expected_revision, payload,
                           ready=ready, session_id=session_id, replay=replay, guarded=False)


def update_draft_with_recovery(actor, book_id, voucher_id, expected_revision, payload, *,
                               session_id=None, replay=False):
    return update_voucher_with_recovery(actor, book_id, voucher_id, expected_revision, payload,
                                        session_id=session_id, replay=replay)


def update_voucher_with_recovery(actor, book_id, voucher_id, expected_revision, payload, *,
                                 ready=False, session_id=None, replay=False, prepare=None):
    """Return (kind, result) from the authorized write transaction."""
    return _update_voucher(actor, book_id, voucher_id, expected_revision, payload,
                           ready=ready, session_id=session_id, replay=replay, guarded=True, prepare=prepare)


class _InvalidRecoveryBody(Exception):
    """Stored optional data cannot produce a complete recovery snapshot."""


class _RecoveryPosition(Func):
    """Project a stored line position only when it is a valid integer."""

    output_field = IntegerField()
    template = "CASE WHEN typeof(%(expressions)s) = 'integer' THEN %(expressions)s END"

    def as_mysql(self, compiler, connection, **extra_context):
        # MySQL stores `position` as an unsigned smallint column; the raw
        # column value is already an integer (no typeof() function exists).
        return self.as_sql(compiler, connection, template="%(expressions)s", **extra_context)


class _RecoveryText(Func):
    """Project bounded SQLite TEXT as bytes, before driver or ORM decoding."""

    def as_mysql(self, compiler, connection, **extra_context):
        return self.as_sql(compiler, connection, template=(
            "CASE WHEN %(expressions)s IS NULL THEN NULL "
            "WHEN OCTET_LENGTH(%(expressions)s) <= %(limit)s "
            "THEN CAST(%(expressions)s AS BINARY) ELSE X'FF' END"
        ), **extra_context)

    output_field = BinaryField()
    template = (
        "CASE WHEN %(expressions)s IS NULL THEN NULL "
        "WHEN typeof(%(expressions)s) = 'text' AND length(CAST(%(expressions)s AS BLOB)) <= %(limit)s "
        "THEN CAST(%(expressions)s AS BLOB) ELSE -1 END"
    )


def _decode_recovery_text(raw):
    if raw is None:
        return None
    if type(raw) is not bytes:
        raise _InvalidRecoveryBody
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise _InvalidRecoveryBody from error


def _recovery_documents(text, max_ids):
    # UUIDs can use standard JSON Unicode escapes. Reject nesting, other token
    # types and excess elements before letting the JSON decoder see the input.
    space = r"[ \t\r\n]*"
    token = r'"(?:[0-9a-fA-F-]|\\u[0-9a-fA-F]{4}){32,36}"'
    tail = rf"(?:{space},{space}{token}){{0,{max_ids - 1}}}"
    if text is None or re.fullmatch(rf"{space}\[{space}(?:{token}{tail}{space})?\]{space}", text) is None:
        raise _InvalidRecoveryBody
    return json.loads(text)


def _read_recovery_body(voucher, metadata):
    from .book_api import MAX_DOCUMENT_IDS, project_voucher_detail

    # One header, then at most one extra line to detect overflow. Never repeat
    # the potentially large document array in every row of a line join.
    header = DynamicVoucher.objects.filter(book_id=voucher.book_id, pk=voucher.pk).values(
        recovery_number=_RecoveryText("number", limit=30 * 4),
        recovery_memo=_RecoveryText("memo", limit=120 * 4),
        recovery_date=_RecoveryText("date", limit=32),
        recovery_business_id=_RecoveryText("business_id", limit=36),
        recovery_session_id=_RecoveryText("session_id", limit=36),
        recovery_created_at=_RecoveryText("created_at", limit=64),
        recovery_updated_at=_RecoveryText("updated_at", limit=64),
        # Six bytes per fully escaped UUID character, plus quotes and separator.
        recovery_document_ids=_RecoveryText("document_ids", limit=MAX_DOCUMENT_IDS * (36 * 6 + 4) + 2),
    ).first()
    if header is None:
        raise PermissionDenied("无法访问该账套凭证。")
    body = {key.removeprefix("recovery_"): _decode_recovery_text(value) for key, value in header.items()}
    body["document_ids"] = _recovery_documents(body["document_ids"], MAX_DOCUMENT_IDS)

    try:
        for key in ("business_id", "session_id"):
            if body[key] is not None:
                body[key] = UUID(body[key])
        if body["date"] is not None:
            body["date"] = parse_date(body["date"])
            if body["date"] is None:
                raise _InvalidRecoveryBody
        for key in ("created_at", "updated_at"):
            value = parse_datetime(body[key]) if body[key] is not None else None
            if value is None:
                raise _InvalidRecoveryBody
            body[key] = value if timezone.is_aware(value) else timezone.make_aware(value, connection.timezone)
    except ValueError as error:
        raise _InvalidRecoveryBody from error

    rows = list(DynamicVoucherLine.objects.filter(voucher_id=voucher.pk, voucher__book_id=voucher.book_id)
                .order_by("position").values(
                    recovery_position=_RecoveryPosition("position"),
                    recovery_account=_RecoveryText("account_code", limit=20 * 4),
                    recovery_debit=StoredVoucherAmount("debit"),
                    recovery_credit=StoredVoucherAmount("credit"),
                )[:MAX_ENTRY_ROWS + 1])
    if len(rows) > MAX_ENTRY_ROWS:
        raise _InvalidRecoveryBody
    body["lines"] = [
        stored_line_result({"position": row["recovery_position"],
                            "account_code": _decode_recovery_text(row["recovery_account"]),
                            "debit": row["recovery_debit"], "credit": row["recovery_credit"]})
        for row in rows
    ]
    saved = {**body, **metadata, "status": voucher.status}
    if project_voucher_detail(saved) is None:
        raise _InvalidRecoveryBody
    return saved


def _conflict_snapshot(book, voucher):
    metadata = {"book_id": book.pk, "id": voucher.pk, "revision": voucher.revision}
    try:
        return _read_recovery_body(voucher, metadata)
    except _InvalidRecoveryBody:
        return metadata


def _guarded_target(book, voucher_id):
    return book.vouchers.only("id", "book_id", "status", "revision").filter(pk=identifier(voucher_id)).first()


def _guarded_conflict(book, voucher, kind, saved=None):
    if saved is None:
        saved = _conflict_snapshot(book, voucher)
    transaction.set_rollback(True)
    return kind, saved


def _guarded_outcome(prepare):
    """Prepare a success while rollback is still possible. Conflicts carry their scoped snapshot."""
    def finish(kind, result):
        return kind, prepare(*result) if kind == "saved" else result

    return finish if prepare is not None else None


def _update_voucher(actor, book_id, voucher_id, expected_revision, payload, *,
                    ready, session_id, replay, guarded, prepare=None):
    books = ready_books(actor, book_id)
    if type(expected_revision) is not int or expected_revision < 0:
        raise ValidationError({"revision": "请提供有效的凭证修订号。"})
    session = session_identifier(session_id)

    def update(book):
        def guarded_target():
            target = _guarded_target(book, voucher_id)
            if target is None:
                raise PermissionDenied("无法访问该账套凭证。")
            return target

        if guarded:
            voucher = guarded_target()
        else:
            voucher = get_voucher(book, voucher_id)
        snapshot = _write_snapshot(book) if guarded else get_snapshot(book)

        def result():
            return _voucher_result(book.vouchers, voucher.pk, guarded=guarded)

        def success(saved, *, replayed=False):
            if guarded:
                if replayed:
                    transaction.set_rollback(True)
                return "saved", (saved,) if prepare is not None else saved
            return saved

        def conflict(kind, saved=None):
            if not guarded:
                error = VoucherLocked if kind == "locked" else VoucherConflict
                raise error(current=result())
            return _guarded_conflict(book, voucher, kind, saved)

        if voucher.revision != expected_revision:
            if replay and voucher.revision == expected_revision + 1:
                header, lines = _write_input(snapshot, payload, ready, guarded=guarded)
                if not guarded and matches_saved(voucher, header, lines):
                    return success(result(), replayed=True)
                if guarded:
                    saved = _conflict_snapshot(book, voucher)
                    expected_lines = encode_lines(lines, include_position=True)
                    if ("lines" in saved
                            and all(saved[name] == value for name, value in header.items())
                            and saved["lines"] == expected_lines):
                        return success(saved, replayed=True)
                    return conflict("revision", saved)
            return conflict("revision")
        if not ready and voucher.status == DynamicVoucher.Status.READY:
            return conflict("locked")
        if guarded and voucher.revision == MAX_REVISION:
            raise ValidationError({"revision": "凭证修订号已达到上限。"})
        header, lines = _write_input(snapshot, payload, ready, guarded=guarded)
        ensure_number_available(book, header["number"], voucher.pk)
        changes = {**header, "revision": F("revision") + 1, "updated_at": timezone.now()}
        if session is not None:
            changes["session_id"] = session
        changed = book.vouchers.filter(pk=voucher.pk, revision=expected_revision).update(**changes)
        if not changed:
            if guarded:
                voucher = guarded_target()
                if voucher.revision == expected_revision:
                    raise DatabaseError("Voucher update affected no row at the expected revision.")
            return conflict("revision")
        replace_lines(voucher, lines)
        return success(_voucher_result(book.vouchers, voucher.pk, guarded=guarded, expected_lines=lines))

    return write_voucher(books, update, actor=actor if guarded or isinstance(actor, StudentBookAccess) else None, prepare=_guarded_outcome(prepare))


def reopen_voucher(actor, book_id, voucher_id, expected_revision, *, session_id=None):
    """把已校验凭证明确退回未完成，内容与分录保持不变。已是草稿时直接返回当前版本。"""
    return _reopen_voucher(actor, book_id, voucher_id, expected_revision, session_id=session_id, guarded=False)


def reopen_voucher_with_recovery(actor, book_id, voucher_id, expected_revision, *, session_id=None, prepare=None):
    return _reopen_voucher(actor, book_id, voucher_id, expected_revision, session_id=session_id,
                           guarded=True, prepare=prepare)


def _reopen_voucher(actor, book_id, voucher_id, expected_revision, *, session_id, guarded, prepare=None):
    books = ready_books(actor, book_id)
    if type(expected_revision) is not int or expected_revision < 0:
        raise ValidationError({"revision": "请提供有效的凭证修订号。"})
    session = session_identifier(session_id)

    def reopen_book(book):
        voucher = _guarded_target(book, voucher_id) if guarded else get_voucher(book, voucher_id)
        if voucher is None:
            raise PermissionDenied("无法访问该账套凭证。")

        def result(already_draft):
            saved = _voucher_result(book.vouchers, voucher.pk, guarded=guarded)
            if guarded:
                if already_draft:
                    transaction.set_rollback(True)
                return "saved", (saved, already_draft)
            return saved

        if voucher.status == DynamicVoucher.Status.DRAFT:
            return result(True)
        if guarded and voucher.status != DynamicVoucher.Status.READY:
            raise DatabaseError("Invalid stored voucher status.")
        if voucher.revision != expected_revision:
            if guarded:
                return _guarded_conflict(book, voucher, "revision")
            raise VoucherConflict(current=voucher_result(book.vouchers, voucher.pk))
        if guarded and voucher.revision == MAX_REVISION:
            raise ValidationError({"revision": "凭证修订号已达到上限。"})
        changes = {"status": DynamicVoucher.Status.DRAFT, "revision": F("revision") + 1,
                   "updated_at": timezone.now()}
        if session is not None:
            changes["session_id"] = session
        changed = book.vouchers.filter(
            pk=voucher.pk, revision=expected_revision, status=DynamicVoucher.Status.READY,
        ).update(**changes)
        if not changed:
            if guarded:
                raise DatabaseError("Reopen did not update the locked voucher.")
            raise VoucherConflict(current=voucher_result(book.vouchers, voucher.pk))
        return result(False)

    return write_voucher(books, reopen_book, actor=actor if guarded or isinstance(actor, StudentBookAccess) else None, prepare=_guarded_outcome(prepare))


def discard_draft(actor, book_id, voucher_id, expected_revision, *, session_id=None):
    """放弃未完成草稿。有效凭证必须先退回未完成；重复放弃同一草稿不报错。

    删除分录与写入请求键墓碑在同一个事务里完成：要么草稿与留痕一起生效，要么
    两者都不变。墓碑只保留请求键、内容指纹与放弃时间，不保留被放弃的会计数据。
    """
    return _discard_draft(actor, book_id, voucher_id, expected_revision, session_id=session_id, guarded=False)


def discard_draft_with_recovery(actor, book_id, voucher_id, expected_revision, *, session_id=None, prepare=None):
    return _discard_draft(actor, book_id, voucher_id, expected_revision, session_id=session_id,
                          guarded=True, prepare=prepare)


def _discard_draft(actor, book_id, voucher_id, expected_revision, *, session_id, guarded, prepare=None):
    books = ready_books(actor, book_id)
    if type(expected_revision) is not int or expected_revision < 0:
        raise ValidationError({"revision": "请提供有效的凭证修订号。"})
    session_identifier(session_id)
    voucher_key = identifier(voucher_id)
    if voucher_key is None:
        raise PermissionDenied("无法访问该账套凭证。")

    def discard(book):
        def result(deleted):
            saved = {"id": voucher_key, "deleted": deleted}
            return ("saved", (saved,)) if guarded else saved

        voucher = _guarded_target(book, voucher_key) if guarded else book.vouchers.filter(pk=voucher_key).first()
        if voucher is None:
            # 已放弃、从未存在或属于其他账套，都按“没有删除任何内容”处理，
            # 使重复放弃请求可以安全重试且不泄露其他账套的凭证归属。
            if guarded:
                transaction.set_rollback(True)
            return result(False)
        if voucher.status != DynamicVoucher.Status.DRAFT:
            if guarded:
                if voucher.status != DynamicVoucher.Status.READY:
                    raise DatabaseError("Invalid stored voucher status.")
                return _guarded_conflict(book, voucher, "locked")
            raise VoucherLocked("有效凭证不能放弃，请先恢复为未完成状态。",
                                current=voucher_result(book.vouchers, voucher.pk))
        if voucher.revision != expected_revision:
            if guarded:
                return _guarded_conflict(book, voucher, "revision")
            raise VoucherConflict(current=voucher_result(book.vouchers, voucher.pk))
        target = book.vouchers.filter(
            pk=voucher.pk, revision=expected_revision, status=DynamicVoucher.Status.DRAFT,
        )
        if guarded:
            request_key, fingerprint = target.values_list("request_key", "creation_fingerprint").get()
            target = target.only("pk")
        else:
            request_key, fingerprint = voucher.request_key, voucher.creation_fingerprint
        _, by_model = target.delete()
        if by_model.get(DynamicVoucher._meta.label) != 1:
            raise DatabaseError("Discard did not delete the locked voucher.")
        if (DynamicVoucher.objects.filter(pk=voucher.pk).exists()
                or DynamicVoucherLine.objects.filter(voucher_id=voucher.pk).exists()):
            raise DatabaseError("Discard left the voucher or its lines in storage.")

        DiscardedVoucherRequest.objects.get_or_create(
            book=book, request_key=request_key,
            defaults={"creation_fingerprint": fingerprint},
        )
        # A generated UUID and an ORM result do not prove an INSERT took effect.
        if not book.discarded_voucher_requests.filter(
            request_key=request_key, creation_fingerprint=fingerprint,
        ).exists():
            raise DatabaseError("Discard did not persist the original request tombstone.")
        return result(True)

    return write_voucher(books, discard, actor=actor if guarded or isinstance(actor, StudentBookAccess) else None, prepare=_guarded_outcome(prepare))


def save_draft(actor, book_id, payload, *, voucher_id=None, request_key=None,
               expected_revision=None, session_id=None, replay=False):
    """自动保存入口：只持久化未完成凭证，不做正式凭证校验。

    新建草稿需要 `request_key`；继续编辑需要 `voucher_id` 与 `expected_revision`。
    该入口永远不会把已校验凭证退回未完成，也不会把草稿升级为有效凭证；状态变化
    只由 `reopen_voucher` 与 `ready=True` 的保存显式触发。返回 `voucher_result`
    结构，调用方据 `revision` 与 `session_id` 判断归属。
    """
    if voucher_id is None:
        return create_voucher(actor, book_id, request_key, payload, ready=False, session_id=session_id)
    return update_voucher(actor, book_id, voucher_id, expected_revision, payload, ready=False,
                          session_id=session_id, replay=replay)
