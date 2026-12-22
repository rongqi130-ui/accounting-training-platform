"""Publishing and assignment for teacher-authored dynamic cases."""

from datetime import datetime, time, timezone
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F, Max

from . import dynamic_ledgers as ledgers
from .accounting_books import (
    _check_new_book_capacity, normalize_money, require_teacher, save_snapshot,
    source_payload, validated_assessment, validated_attachments,
)
from .book_storage import read_source_content
from .case_design import decimal_value, read_date
from .dynamic_grading import InvalidScoringInput, prepare_scoring
from .models import (
    AccountingBook, Case, CaseContent, Classroom, DynamicAssignment, Publication, PublishedCase, Task,
)
from .reports.period_rules import activity_manifest
from .reports.report_service import BALANCE, INCOME, calculate_reports, report_payload
from .reports.state import _consistent_read, build_report_state
from .resource_forms import ResourceForm
from .resource_views import editable_drafts
from .services import create_classroom_tasks, retry_sqlite_write
from .student_access import require_open, require_student


def standard_rows(snapshot, answers):
    # The case editor records entries under a dated business. Generate stable
    # internal voucher numbers and identities from that ordered source.
    line_id = 0
    voucher_sequence = 0
    for business in snapshot.transactions:
        day = read_date(business["date"])
        for index, entry in enumerate(answers[business["id"]]["entries"], 1):
            voucher_sequence += 1
            header = {
                "id": f"{business['id']}/{entry['id']}", "number": f"{business['number']}-{index}",
                "date": day, "revision": 0,
                "created_at": datetime.combine(day, time(microsecond=voucher_sequence), timezone.utc),
                "memo": entry["memo"].strip(), "business_id": business["id"],
            }
            for position, line in enumerate(entry["lines"], 1):
                line_id += 1
                yield {
                    **header, "line_id": line_id, "position": position, "account_code": line["account"],
                    "debit": decimal_value(line.get("debit")) or None,
                    "credit": decimal_value(line.get("credit")) or None,
                }


def standard_reports(resource, snapshot, answers):
    context = ledgers.build_context(AccountingBook(id=f"draft-{resource.pk}-r{resource.revision}"), snapshot)
    resolved = ledgers.ledger_range(context.period)
    rows = list(standard_rows(snapshot, answers))
    counts = ledgers.check_ledger_capacity(rows, resolved)
    vouchers = ledgers.check_vouchers(ledgers.group_vouchers(rows), context.chart, context.period[0])
    evidence = {"businesses": activity_manifest(snapshot.transactions, *context.period),
                "has_drafts": False, "has_late_ready": False}
    state = build_report_state(context, resolved, rows, counts, vouchers, evidence)
    _, totals = ledgers._trial_balance_rows(context, state.direct)
    balance = ledgers._trial_balance_balance(totals)
    if any(not block["balanced"] for block in balance.values()):
        raise ValidationError("标准账簿的期初、本期或期末试算不平衡。")
    calculation = calculate_reports(state)
    reports = {}
    diagnostics = []
    for kind in (BALANCE, INCOME):
        payload = report_payload(calculation, kind)
        reports[kind] = {key: payload[key] for key in ("state", "report", "columns", "items", "checks")}
        reports[kind]["meta"] = {key: value for key, value in payload["meta"].items() if key != "duration_ms"}
        for check in payload["checks"]:
            severity = check["severity"]
            optional_interest = severity == "degrade_item" and check.get("reason") in {
                "interest_detail_missing", "interest_no_business_activity",
            }
            if severity == "degrade_column" or optional_interest:
                level = "degraded"
            elif severity in {"warn", "info"}:
                level = "notice"
            else:
                level = "blocking"
            diagnostics.append({**check, "level": level})
        if not payload["columns"][0]["available"] and not any(
            check["level"] == "blocking" and check["target"]["report"] == kind for check in diagnostics
        ):
            diagnostics.append(issue("K0", "K0 报表必需列不可用。", report=kind))
    reports["trial_balance"] = {
        "totals": {key: ledgers.serialize_cents(value) for key, value in totals.items()},
        "balance": balance,
    }
    return reports, diagnostics


def issue(code, message, **target):
    return {"code": code, "message": message, "level": "blocking", "target": target}


def inspect_draft(resource):
    """Internal validation of a revision held by the caller's transaction."""
    try:
        source = read_source_content(CaseContent.objects.filter(draft=resource))
        if source is None:
            raise ValidationError("请先填写案例的会计内容。")
        snapshot = source_payload(source)
        answers, rules = validated_assessment(source, snapshot, guarded=True)
        for answer in answers.values():
            if not answer.get("explanation", "").strip():
                raise ValidationError("标准答案的知识点解析不能为空。")
        prepare_scoring(source, answers, rules)
        normalize_money(snapshot)
        _check_new_book_capacity(snapshot, guarded=True)
        attachments = {str(file.document_id) for file in validated_attachments(source, snapshot, guarded=True)}
        for document in snapshot.source_documents:
            if document["id"] in attachments:
                document["has_attachment"] = True
        reports, diagnostics = standard_reports(resource, snapshot, answers)
    except ValidationError as error:
        return None, [issue("CASE", message) for message in error.messages]
    except InvalidScoringInput as error:
        return None, [issue("SCORE", message) for message in error.issues]
    return (source, snapshot, answers, rules, reports), diagnostics


def check_case(actor, resource_id):
    require_teacher(actor)
    with _consistent_read():
        resource = editable_drafts(actor).get(pk=resource_id)
        return resource, inspect_draft(resource)[1]


class PublicationBlocked(ValidationError):
    def __init__(self, diagnostics):
        self.diagnostics = diagnostics
        super().__init__([row["message"] for row in diagnostics if row["level"] == "blocking"])


def publish_case(actor, resource_id, revision):
    require_teacher(actor)

    @transaction.atomic
    def publish():
        drafts = editable_drafts(actor).filter(pk=resource_id)
        if not drafts.update(revision=F("revision")):
            raise PermissionDenied
        resource = drafts.get()
        previous = resource.teaching_releases.filter(draft_revision=revision).select_related("version").defer(
            "metadata", "standard_reports",
        ).first()
        if previous is not None:
            return previous.version
        if resource.revision != revision:
            raise ValidationError("草稿已更新，请重新检查后发布。", code="stale_draft")
        prepared, diagnostics = inspect_draft(resource)
        if any(row["level"] == "blocking" for row in diagnostics):
            raise PublicationBlocked(diagnostics)
        source, snapshot, answers, rules, reports = prepared
        latest = Case.objects.filter(code=resource.code).aggregate(value=Max("version"))["value"]
        version = Case.objects.create(
            resource=resource, code=resource.code, version=(latest or 0) + 1, title=resource.title,
            instructions=resource.description, mode=resource.mode,
        )
        snapshot.version = version
        save_snapshot(snapshot, validated_attachments(source, snapshot, guarded=True), assessment=(answers, rules))
        metadata = {field: getattr(resource, field) for field in ResourceForm.Meta.fields if field != "category"}
        metadata["category"] = resource.category.name if resource.category_id else None
        PublishedCase.objects.create(
            version=version, resource=resource, draft_revision=revision, metadata=metadata, standard_reports=reports,
        )
        return version

    return retry_sqlite_write(publish, busy=ValidationError("发布暂时繁忙，请重试。"))


def released_versions(actor):
    return Case.objects.filter(teaching_release__resource__creator=actor).order_by("code", "-version")


def assign_case(actor, classroom, case, request_key, **settings):
    require_teacher(actor)

    @transaction.atomic
    def assign():
        owned = Classroom.objects.filter(pk=classroom.pk, teacher=actor, archived_at__isnull=True)
        if not owned.update(name=F("name")) or not released_versions(actor).filter(pk=case.pk).exists():
            raise PermissionDenied
        publication, created = Publication.objects.get_or_create(
            request_key=request_key, defaults={"classroom": classroom, "case": case},
        )
        if not created:
            assignment = DynamicAssignment.objects.filter(
                publication=publication, publication__classroom=classroom, publication__case=case,
            ).first()
            if assignment is None or any(getattr(assignment, key) != value for key, value in settings.items()):
                raise ValidationError("此提交已用于其他任务。请刷新后新建任务。")
            return assignment
        assignment = DynamicAssignment(publication=publication, **settings)
        assignment.full_clean()
        assignment.save()
        create_classroom_tasks(publication, individual=True)
        return assignment

    return retry_sqlite_write(assign, busy=ValidationError("任务分配暂时繁忙，请重试。"))


def assigned_task(actor, task_id):
    require_student(actor)
    return Task.objects.select_related("publication__dynamic_assignment", "publication__case").get(
        pk=task_id, student=actor, publication__dynamic_assignment__isnull=False,
        publication__case__teaching_release__isnull=False,
    )


def initialize_student_book(actor, task_id):
    @transaction.atomic
    def initialize():
        task = assigned_task(actor, task_id)
        # Also acquires the SQLite writer lock before the frozen snapshot is read.
        Task.objects.filter(pk=task.pk).update(revision=F("revision"))
        existing = AccountingBook.objects.filter(student_task=task).first()
        if existing is not None:
            return existing, False
        require_open(task)
        case = task.publication.case
        book, created = AccountingBook.objects.get_or_create(
            student_task=task, defaults={"resource_id": case.resource_id, "created_by": actor,
                                         "source_version": case, "request_key": uuid4()},
        )
        if created:
            source = case.content_snapshot
            snapshot = source_payload(source)
            snapshot.book = book
            save_snapshot(snapshot, source.document_attachments.all().iterator(chunk_size=1))
        return book, created

    return retry_sqlite_write(initialize, busy=ValidationError("账套初始化暂时繁忙，请重试。"))
