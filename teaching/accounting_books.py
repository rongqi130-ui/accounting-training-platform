import re
from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F
from django.db.models.functions import Length

from .attachment_validation import ATTACHMENT_LIMIT, validate_attachment
from .book_storage import read_source_assessment, read_source_content, require_snapshot_backend
from .case_design import (
    ACCOUNT_CODE_PATTERN, BUSINESS_FIELDS, BUSINESS_NUMBER_PATTERN, COMPANY_FIELDS, DOCUMENT_FIELDS,
    DOCUMENT_TYPES, completeness_issues, decimal_value, document_fields,
)
from .ledger_guards import (
    account_name_problem, check_snapshot_storage, storage_capacity_error,
)
from .models import AccountingBook, Case, CaseAssessment, CaseContent, CaseDocumentAttachment, CaseResource
from .scoring_rules import bind_rules, default_rules, scoring_issues
from .services import is_teacher, retry_sqlite_write


BOOK_FIELDS = ("company", "accounts", "opening_balances", "transactions", "source_documents")

# Same ceilings the whole-book read path applies, enforced before anything is
# persisted so a new book can never be created that the ledger cannot read
# (3B-2H-I1, F04). `MAX_GL_ACCOUNTS` and `MAX_ACCOUNT_DEPTH` are imported lazily
# inside `_check_new_book_capacity` because `dynamic_ledgers` imports this module.
LEDGER_NAME_REASONS = {
    "blank": "名称为空",
    "invalid_unicode": "名称包含无法存储的字符",
    "too_many_chars": "名称超过 120 个字符",
    "too_many_bytes": "名称超过 480 字节",
}


def require_teacher(actor):
    if not is_teacher(actor):
        raise PermissionDenied("仅教师可以初始化及访问自有案例账套。")


def invalid(message):
    return ValidationError(message, code="invalid_book_source")


def records(value, description):
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise invalid(f"{description}的数据结构无效。")
    return value


def select_fields(row, fields):
    return {field: row.get(field) for field in fields}


def check_unique_codes(values, pattern, description):
    seen = set()
    for value in values:
        if not isinstance(value, str) or not re.fullmatch(pattern, value):
            raise invalid(f"{description}无效：{value or '（空）'}。")
        if value.upper() in seen:
            raise invalid(f"{description}重复：{value}。")
        seen.add(value.upper())


def check_identifier(value, seen, description):
    try:
        canonical = str(UUID(value))
    except (ValueError, AttributeError, TypeError):
        raise invalid(f"{description}的标识无效。") from None
    if canonical != value or canonical in seen:
        raise invalid(f"{description}的标识无效或重复。")
    seen.add(canonical)


def snapshot_accounts(rows):
    accounts = [select_fields(row, ("code", "name", "kind", "normal_side")) for row in rows]
    check_unique_codes((row["code"] for row in accounts), ACCOUNT_CODE_PATTERN, "科目编码")
    local_codes = {row["code"].upper(): row["code"] for row in accounts}
    parents = {}
    for account, row in zip(accounts, rows, strict=True):
        code = account["code"]
        if any(not isinstance(account[field], str) or not account[field].strip()
               for field in ("name", "kind", "normal_side")):
            raise invalid(f"科目 {code} 的名称、类型或余额方向无效。")
        parent = row.get("parent_code")
        if parent is None or parent == "":
            continue
        if not isinstance(parent, str) or not re.fullmatch(ACCOUNT_CODE_PATTERN, parent):
            raise invalid(f"科目 {code} 的父级标识无效，必须使用本账套科目编码。")
        target = local_codes.get(parent.upper())
        if target is None:
            raise invalid(f"科目 {code} 的父级科目 {parent} 在本账套不存在。")
        if target == code:
            raise invalid(f"科目 {code} 不能引用自身作为父级。")
        parents[code] = account["parent_code"] = target

    checked = set()
    for code in parents:
        path = set()
        current = code
        while current in parents and current not in checked:
            if current in path:
                raise invalid(f"科目 {code} 的父级链在科目 {current} 形成循环引用。")
            path.add(current)
            current = parents[current]
        checked.update(path)
    return accounts


def _check_ledger_name(accounts):
    """Reject a new book whose account names the ledger guard would refuse.

    The 120-character form limit already covers the editor, but a draft copied
    from historical data or written by a direct service call can carry a longer
    name. Historical snapshots are never rewritten; only the creation of a *new*
    book or version is refused (3B-2H-I1, F03).
    """
    problem = account_name_problem(accounts)
    if problem is None:
        return
    code, reason = problem
    label = f"科目 {code} " if code else "会计科目"
    raise invalid(f"{label}的{LEDGER_NAME_REASONS.get(reason, '名称无效')}，请修正后再初始化账套。")


def _check_new_book_capacity(snapshot, *, guarded=False):
    """Apply the ledger read ceilings before the new book is persisted (F04).

    Accounts are tested first so a payload over both ceilings always reports the
    accounts ceiling, matching the read path. `MAX_GL_ACCOUNTS` and
    `MAX_ACCOUNT_DEPTH` live in `dynamic_ledgers`, which imports this module, so
    they are imported here to avoid a cycle.
    """
    from . import dynamic_ledgers as ledgers

    accounts = snapshot.accounts
    _check_ledger_name(accounts)
    if len(accounts) > ledgers.MAX_GL_ACCOUNTS:
        raise invalid(f"会计科目 {len(accounts)} 个，超过上限 {ledgers.MAX_GL_ACCOUNTS} 个。")
    depth = ledgers._chart_depth(ledgers.ledger_chart(snapshot)[0])
    if depth > ledgers.MAX_ACCOUNT_DEPTH:
        raise invalid(f"科目层级 {depth} 层，超过上限 {ledgers.MAX_ACCOUNT_DEPTH} 层。")
    exceeded = check_snapshot_storage({field: getattr(snapshot, field)
                                       for field in BOOK_FIELDS})
    if exceeded is not None:
        scope, limit, actual = exceeded
        code = "snapshot_capacity_exceeded" if guarded else "invalid_book_source"
        raise storage_capacity_error(scope, limit, actual, code=code)


def source_payload(source):
    if not isinstance(source.company, dict):
        raise invalid("企业资料的数据结构无效。")
    company = select_fields(source.company, COMPANY_FIELDS)
    if any(value is not None and not isinstance(value, str) for value in company.values()):
        raise invalid("企业资料或会计期间的字段格式无效。")
    company = {key: value.strip() if value is not None else None for key, value in company.items()}

    accounts = snapshot_accounts(records(source.accounts, "会计科目"))
    balances = [select_fields(row, ("account", "debit", "credit"))
                for row in records(source.opening_balances, "期初余额")]
    check_unique_codes((row["account"] for row in balances), ACCOUNT_CODE_PATTERN, "期初余额科目")

    businesses = [select_fields(row, ("id", "number", *BUSINESS_FIELDS))
                  for row in records(source.transactions, "经济业务")]
    check_unique_codes((row["number"] for row in businesses), BUSINESS_NUMBER_PATTERN, "业务编号")
    business_ids = set()
    for business in businesses:
        number = business["number"]
        check_identifier(business["id"], business_ids, f"业务 {number}")
        for field in ("date", "kind", "description"):
            value = business[field]
            if value is not None and not isinstance(value, str):
                raise invalid(f"业务 {number} 的{BUSINESS_FIELDS[field]}格式无效。")
            if isinstance(value, str):
                business[field] = value.strip()

    documents = []
    document_ids = set()
    for doc in records(source.source_documents, "原始凭证"):
        identity = select_fields(doc, ("id", "business_id", "kind"))
        check_identifier(identity["id"], document_ids, "原始凭证")
        business_id, kind = identity["business_id"], identity["kind"]
        if not isinstance(business_id, str) or business_id not in business_ids:
            raise invalid(f"原始凭证 {identity['id']} 未关联来源版本中的经济业务。")
        if not isinstance(kind, str) or kind not in DOCUMENT_TYPES or not isinstance(doc.get("fields"), dict):
            raise invalid(f"原始凭证 {identity['id']} 的类型或字段格式无效。")
        fields = select_fields(doc["fields"], document_fields(kind))
        for key, value in fields.items():
            if DOCUMENT_FIELDS[key][1] != "amount" and value is not None:
                if not isinstance(value, str):
                    raise invalid(f"原始凭证 {identity['id']} 的{DOCUMENT_FIELDS[key][0]}格式无效。")
                fields[key] = value.strip()
        attachment_declared = doc.get("has_attachment", False)
        if not isinstance(attachment_declared, bool):
            raise invalid(f"原始凭证 {identity['id']} 的附件关联标记无效。")
        document = {**identity, "fields": fields}
        if attachment_declared:
            document["has_attachment"] = True
        documents.append(document)
    return CaseContent(company=company, accounts=accounts, opening_balances=balances,
                       transactions=businesses, source_documents=documents)


def validated_assessment(source, snapshot, *, guarded=False):
    candidates = CaseAssessment.objects.filter(content=source)
    assessment = read_source_assessment(candidates) if guarded else candidates.first()
    answers = assessment.reference_answers if assessment else {}
    business_ids = {business["id"] for business in snapshot.transactions}
    if not isinstance(answers, dict) or answers.keys() - business_ids:
        raise invalid("标准答案结构无效或引用了不存在的经济业务。")
    for business in snapshot.transactions:
        answer = answers.get(business["id"], {})
        number = business["number"]
        if not isinstance(answer, dict) or not isinstance(answer.get("explanation", ""), str):
            raise invalid(f"业务 {number} 的标准答案格式无效。")
        entry_ids = set()
        for entry in records(answer.get("entries", []), f"业务 {number} 的标准分录"):
            check_identifier(entry.get("id"), entry_ids, f"业务 {number} 的标准分录")
            if not isinstance(entry.get("memo", ""), str):
                raise invalid(f"业务 {number} 的标准分录摘要格式无效。")
            for line in records(entry.get("lines", []), f"业务 {number} 的标准分录行"):
                if not isinstance(line.get("account"), str):
                    raise invalid(f"业务 {number} 的标准分录科目格式无效。")

    issues = [message for _, _, _, message in completeness_issues(snapshot, answers)]
    rules = assessment.scoring_rules if assessment and assessment.scoring_rules != {} else default_rules(source)
    issues.extend(message for _, message in scoring_issues(source, rules))
    if issues:
        raise ValidationError(issues, code="invalid_book_source")
    return answers, rules


def normalize_money(snapshot):
    for balance in snapshot.opening_balances:
        for side in ("debit", "credit"):
            balance[side] = format(decimal_value(balance[side]), ".2f")
    for business in snapshot.transactions:
        business["amount"] = format(decimal_value(business["amount"]), ".2f")
    for document in snapshot.source_documents:
        for field, value in document["fields"].items():
            if DOCUMENT_FIELDS[field][1] == "amount":
                document["fields"][field] = format(decimal_value(value), ".2f")


def validated_attachments(source, snapshot, *, guarded=False):
    documents = {doc["id"]: doc for doc in snapshot.source_documents}
    attachments = source.document_attachments.all()
    if guarded:
        attachments = attachments.annotate(stored_bytes=Length("data"))
        if attachments.filter(stored_bytes__gt=ATTACHMENT_LIMIT).exists():
            raise invalid("原始凭证附件超过大小上限。")
        attachments = attachments.filter(stored_bytes__lte=ATTACHMENT_LIMIT)
    attached = set()
    for item in attachments.iterator(chunk_size=1):
        doc = documents.get(str(item.document_id))
        if doc is None:
            raise invalid(f"附件 {item.name} 未关联原始凭证 {item.document_id}。")
        try:
            validate_attachment(item.name, item.data, item.content_type)
        except ValidationError as error:
            reason = " ".join(error.messages)
            raise invalid(f"原始凭证 {doc['fields']['number']} 的附件 {item.name}：{reason}") from error
        attached.add(doc["id"])
        yield item
    for doc in documents.values():
        if doc.get("has_attachment") and doc["id"] not in attached:
            raise invalid(f"原始凭证 {doc['fields']['number']} 已关联的附件文件缺失。")


def initialize_book(actor, resource_id, request_key, *, draft_revision=None, version_id=None):
    """Initialize one teacher-owned book. Replay the same source and key, or use a new key for a new book."""
    book, _ = _initialize(actor, resource_id, request_key, draft_revision, version_id, guarded=False)
    return book


def initialize_book_with_result(actor, resource_id, request_key, *, draft_revision=None, version_id=None):
    """Return the book and the actual transaction's creation flag for W2."""
    return _initialize(actor, resource_id, request_key, draft_revision, version_id, guarded=True)


def _initialize(actor, resource_id, request_key, draft_revision, version_id, *, guarded):
    require_teacher(actor)
    if type(resource_id) is not int or resource_id < 1:
        raise invalid("来源案例标识无效。")
    if (draft_revision is None) == (version_id is None):
        raise invalid("请明确选择案例版本或草稿修订号。")
    if draft_revision is not None and (type(draft_revision) is not int or draft_revision < 0):
        raise invalid("草稿修订号无效。")
    if version_id is not None and (type(version_id) is not int or version_id < 1):
        raise invalid("案例版本标识无效。")
    try:
        request_key = UUID(str(request_key))
    except (ValueError, AttributeError, TypeError):
        raise invalid("需要有效的初始化请求标识。") from None

    if guarded:
        require_snapshot_backend()
    return retry_sqlite_write(
        lambda: _initialize_book(actor, resource_id, request_key, draft_revision, version_id, guarded=guarded),
        busy=ValidationError("账套初始化暂时繁忙，请使用同一请求标识重试。", code="book_busy"),
    )


def _initialize_book(actor, resource_id, request_key, draft_revision, version_id, *, guarded):
    with transaction.atomic():
        owned = CaseResource.objects.filter(pk=resource_id, creator=actor)
        # Acquire the SQLite writer lock before reading any source rows. On
        # PostgreSQL this UPDATE locks the resource row used by the editor.
        if not owned.update(revision=F("revision")):
            raise PermissionDenied("无法初始化该案例账套。")
        if guarded and version_id is not None and not Case.objects.filter(
                pk=version_id, resource_id=resource_id).exists():
            raise PermissionDenied("无法访问该案例版本。")
        book = AccountingBook.objects.filter(created_by=actor, request_key=request_key).first()
        selection = (resource_id, version_id, draft_revision)
        if book:
            if (book.resource_id, book.source_version_id, book.source_revision) != selection:
                raise ValidationError("此请求标识已用于其他来源。", code="book_request_conflict")
            return book, False

        resource = owned.get()
        if guarded and resource.status == CaseResource.Status.ARCHIVED:
            raise ValidationError("来源案例已归档，请重新选择来源。", code="book_source_changed")
        if draft_revision is not None:
            if resource.status != CaseResource.Status.DRAFT or resource.revision != draft_revision:
                raise ValidationError("草稿已更新或归档，请重新选择修订版本。", code="book_source_changed")
            candidates = CaseContent.objects.filter(draft=resource)
        else:
            candidates = CaseContent.objects.filter(version_id=version_id, version__resource=resource)
        source = read_source_content(candidates) if guarded else candidates.first()
        if source is None:
            raise invalid("所选案例版本没有可用的内容快照。")

        snapshot = source_payload(source)
        answers, rules = validated_assessment(source, snapshot, guarded=guarded)
        normalize_money(snapshot)
        attachments = validated_attachments(source, snapshot, guarded=guarded)
        if not guarded:
            attachments = list(attachments)
        # Refuse before any row is written: a rejected book leaves no book, no
        # snapshot, no assessment and no request key behind (F04).
        _check_new_book_capacity(snapshot, guarded=guarded)

        book, created = AccountingBook.objects.get_or_create(
            created_by=actor, request_key=request_key,
            defaults={"resource": resource, "source_version_id": version_id, "source_revision": draft_revision},
        )
        if not created:
            # The unique constraint also resolves simultaneous reuse across different resources.
            if (book.resource_id, book.source_version_id, book.source_revision) != selection:
                raise ValidationError("此请求标识已用于其他来源。", code="book_request_conflict")
            return book, False
        snapshot.book = book
        save_snapshot(snapshot, attachments, assessment=(answers, rules), stream=guarded)
        return book, True


def save_snapshot(snapshot, attachments, *, assessment=None, stream=True):
    # The caller owns the transaction, including rollback of any earlier copies.
    snapshot.save()
    if assessment is not None:
        answers, rules = assessment
        CaseAssessment.objects.create(content=snapshot, reference_answers=answers,
                                      scoring_rules=bind_rules(snapshot, rules))
    copies = (CaseDocumentAttachment(content=snapshot, document_id=item.document_id,
                                     name=item.name, content_type=item.content_type, data=item.data)
              for item in attachments)
    if stream:
        for copy in copies:
            CaseDocumentAttachment.objects.bulk_create([copy])
    else:
        CaseDocumentAttachment.objects.bulk_create(list(copies))


def owned_books(actor):
    require_teacher(actor)
    return AccountingBook.objects.filter(created_by=actor, resource__creator=actor, student_task__isnull=True)


def _owned_book_content(actor, book_id):
    snapshot = CaseContent.objects.filter(book__in=owned_books(actor).filter(pk=book_id)).first()
    if snapshot is None:
        raise PermissionDenied("无法访问该案例账套。")
    return snapshot


def read_book_content(actor, book_id):
    snapshot = _owned_book_content(actor, book_id)
    return {field: getattr(snapshot, field) for field in BOOK_FIELDS}


def read_book_assessment(actor, book_id):
    """Private scoring data for the teacher who owns this book and its source."""
    snapshot = _owned_book_content(actor, book_id)
    assessment = snapshot.assessment
    return {"reference_answers": assessment.reference_answers, "scoring_rules": assessment.scoring_rules}
