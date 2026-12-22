"""Freeze and grade one student submission under the same lock as draft writes."""
import json
import logging
from collections import defaultdict
from decimal import Decimal
from re import fullmatch

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction
from django.db.models import F
from django.utils.timezone import now

from . import dynamic_ledgers as ledgers
from .case_design import MAX_CASE_ENTRY_ROWS
from .dynamic_grading import InvalidScoringInput, grade_case
from .models import DynamicAssignment, DynamicReportDraft, DynamicVoucher, Task
from .report_grading import (
    PRIMARY, REPORTS, STUDENT_BLOCKS, grade_reports, report_blockers, rounded, validate_weights,
)
from .reports.closing import analyze_closing
from .reports.report_service import calculate_reports, report_payload
from .reports.state import read_report_state
from .reports.template import load_template
from .services import is_teacher, retry_sqlite_write
from .student_access import StudentBookAccess, require_open
from .teaching_publish import assigned_task, standard_reports

logger = logging.getLogger(__name__)


def json_data(value):
    return json.loads(json.dumps(value, cls=DjangoJSONEncoder, allow_nan=False))


def own_book(user, task, *, lock=False):
    books = StudentBookAccess(user).books().filter(student_task=task)
    if lock and connection.vendor == "mysql":
        # Same per-book row lock as `dynamic_vouchers.write_voucher`. Submit
        # already holds the Task row lock (`lock_task`), so the global order is
        # Task -> AccountingBook for every writer of the same task/book.
        books = books.select_for_update(of=("self",))
    book = books.first()
    if book is None:
        raise ValidationError("请先开始实训。")
    return book


def assignment_rules(task):
    assignment = task.publication.dynamic_assignment
    return {
        "assignment_id": assignment.pk, "report_mode": assignment.report_mode, "mode": assignment.mode,
        "voucher_weight": assignment.voucher_weight, "report_weight": assignment.report_weight,
        "attempt_limit": assessment_limit(assignment), "score_policy": score_policy(assignment),
        "report_scoring": assignment.report_scoring,
    }


def assessment_limit(assignment):
    return assignment.attempt_limit if assignment.mode == DynamicAssignment.Mode.ASSESSMENT else 0


def score_policy(assignment):
    if assignment.mode == DynamicAssignment.Mode.PRACTICE:
        return DynamicAssignment.ScorePolicy.HIGHEST
    return assignment.score_policy


def teacher_task(actor, task_id):
    if not is_teacher(actor):
        raise PermissionDenied
    return Task.objects.select_related("publication__dynamic_assignment", "publication__case", "student").get(
        pk=task_id, publication__classroom__teacher=actor, student__isnull=False,
        publication__dynamic_assignment__isnull=False, publication__case__teaching_release__isnull=False,
    )


def submission_for_grade(submissions, assignment):
    if score_policy(assignment) == DynamicAssignment.ScorePolicy.HIGHEST:
        return max((row for row in submissions if row.score is not None),
                   key=lambda row: (row.score, row.attempt), default=None)
    return submissions[0] if submissions else None


def check_revision(task, revision):
    if revision != task.revision:
        raise ValidationError("作答状态已在其他页面更新，请刷新后继续。", code="stale_task")


def write_task(operation):
    def write(*args, **kwargs):
        @transaction.atomic
        def atomic():
            return operation(*args, **kwargs)

        return retry_sqlite_write(atomic, busy=ValidationError("任务暂时繁忙，请重试。"))

    return write


def lock_task(task):
    # Shares the SQLite writer lock with the voucher lifecycle and serializes
    # the report draft, submission and return transitions on the same task.
    # On MySQL the UPDATE takes the Task row X lock; submit then locks the
    # AccountingBook row, while voucher writes take only the book lock.
    Task.objects.filter(pk=task.pk).update(revision=F("revision"))
    task.refresh_from_db(fields=["revision", "status"])


def report_draft(task):
    draft = getattr(task, "report_draft", None)
    return draft.amounts if draft else {}


def report_schema(task, *, state=None):
    """Only public K0 labels and availability cross the independent-entry boundary."""
    frozen = task.publication.case.teaching_release.standard_reports
    template = load_template()
    result = []
    for kind, label in REPORTS.items():
        standard = frozen[kind]
        flags = {"year_opening": "year_opening_available", "ytd": "cumulative_available"}
        columns = [col for col in standard["columns"] if col["available"]
                   and (state is None or col["key"] not in flags or state.flags[flags[col["key"]]])]
        rows = [
            {"label": row["label"], "cells": [
                {"key": f'{row["id"]}.{col["key"]}', "label": col["label"]} for col in columns
            ]} for row in template.items[kind]
        ]
        result.append({"label": label, "columns": columns, "rows": rows})
    return result


def clean_report(task, amounts):
    schema = report_schema(task)
    keys = {cell["key"] for table in schema for row in table["rows"] for cell in row["cells"]}
    if not isinstance(amounts, dict) or not amounts.keys() <= keys:
        raise ValidationError("报表包含无效项目。")
    result = {}
    for key, value in amounts.items():
        if value in (None, ""):
            continue
        if not isinstance(value, str) or not fullmatch(r"-?[0-9]{1,15}(?:\.[0-9]{1,2})?", value):
            raise ValidationError("金额最多 15 位整数和两位小数，可填写负数。")
        result[key] = format(Decimal(value).quantize(Decimal("0.01")), "f")
    return result


@write_task
def save_report(user, task_id, revision, amounts):
    task = assigned_task(user, task_id)
    lock_task(task)
    require_open(task)
    check_revision(task, revision)
    own_book(user, task)
    if task.publication.dynamic_assignment.report_mode != DynamicAssignment.ReportMode.INDEPENDENT:
        raise PermissionDenied
    amounts = clean_report(task, amounts)
    if amounts != report_draft(task):
        DynamicReportDraft.objects.update_or_create(task=task, defaults={"amounts": amounts})
        task.revision += 1
        task.save(update_fields=["revision"])
    return task.revision


def reports_for_book(user, book):
    state = read_report_state(StudentBookAccess(user), book.pk)
    calculated = calculate_reports(state)
    payloads = {kind: report_payload(calculated, kind) for kind in REPORTS}
    return state, payloads


def standard_amounts(payload):
    return {kind: {
        "template_digest": payload[kind]["meta"]["template_digest"],
        "columns": payload[kind]["columns"],
        "items": [(row["id"], row["amounts"]) for row in payload[kind]["items"]],
    } for kind in REPORTS}


def voucher_evidence(book):
    rows = book.vouchers.order_by("date", "created_at", "id").values(
        "id", "number", "date", "memo", "business_id", "document_ids", "revision", "status", "created_at",
        "lines__position", "lines__account_code", "lines__debit", "lines__credit",
    )[:ledgers.MAX_JOIN_ROWS + 1]
    rows = list(rows)
    if len(rows) > ledgers.MAX_JOIN_ROWS:
        raise ValidationError("凭证数量超过实训提交容量，请整理后重试。")
    result = {}
    for row in rows:
        line = {"position": row.pop("lines__position"), "account": row.pop("lines__account_code"),
                "debit": row.pop("lines__debit"), "credit": row.pop("lines__credit")}
        voucher = result.setdefault(row["id"], {**row, "lines": []})
        if line["position"] is not None:
            voucher["lines"].append(line)
    for voucher in result.values():
        voucher["lines"].sort(key=lambda line: line["position"])
    return json_data(list(result.values()))


def voucher_answers(vouchers, state):
    """Translate persisted vouchers to the existing dynamic scorer's answer shape."""
    adjustments = closing_reversals(state) if state else {}
    answers = defaultdict(lambda: {"entries": []})
    for voucher in vouchers:
        lines = []
        for line in voucher["lines"]:
            amounts = {}
            for side in ("debit", "credit"):
                value = Decimal(line[side] or "0") - Decimal(
                    adjustments.get((voucher["id"], line["position"], side), 0)
                ) / 100
                if value:
                    amounts[side] = format(value, ".2f")
            if amounts:
                lines.append({"account": line["account"], **amounts})
        if lines:
            answers[voucher["business_id"]]["entries"].append(
                {"id": voucher["id"], "memo": voucher["memo"], "lines": lines},
            )
    return dict(answers)


def closing_reversals(state):
    """Remove only paired K0-validated reversal amounts within the same business."""
    analysis = analyze_closing(state)
    vouchers = {voucher["id"]: voucher for voucher in state.vouchers}
    events = defaultdict(list)
    outstanding = defaultdict(list)
    removed = defaultdict(int)
    for event in analysis.events:
        events[event.line.voucher_id].append(event)
    for voucher_id, group in events.items():
        voucher = vouchers[voucher_id]
        keys = {(event.line.position, event.line.direction) for event in group}
        counterparts = [line for line in voucher["lines"]
                        if (line["position"], "debit" if line["debit_cents"] else "credit") not in keys]
        if len(counterparts) != 1 or len({event.operation for event in group}) != 1:
            continue
        counterpart = counterparts[0]
        counter_side = "debit" if counterpart["debit_cents"] else "credit"
        if any(event.line.direction == counter_side for event in group):
            continue
        for event in group:
            line = event.line
            side = line.direction
            opposite = "credit" if side == "debit" else "debit"
            key = (voucher["business_id"], line.account_code, counterpart["account_code"])
            item_keys = ((voucher_id, line.position, side), (voucher_id, counterpart["position"], counter_side))
            if event.operation == "forward":
                outstanding[key, side].append([line.amount_cents, item_keys])
                continue
            candidates = outstanding[key, opposite]
            if sum(amount for amount, _ in candidates) < line.amount_cents:
                continue
            remaining = line.amount_cents
            for candidate in reversed(candidates):
                cancelled = min(candidate[0], remaining)
                candidate[0] -= cancelled
                remaining -= cancelled
                for item_key in (*item_keys, *candidate[1]):
                    removed[item_key] += cancelled
                if not remaining:
                    break
    return removed


def voucher_diagnostics(vouchers, result):
    incorrect = {row["business_id"] for row in result["businesses"] if not row["correct"]}
    seen = {}
    diagnostics = []
    for voucher in vouchers:
        if voucher["business_id"] not in incorrect:
            continue
        amounts = defaultdict(Decimal)
        for line in voucher["lines"]:
            for side in ("debit", "credit"):
                if line[side] is not None:
                    amounts[line["account"], side] += Decimal(line[side])
        key = (voucher["business_id"], voucher["date"], tuple(sorted(amounts.items())))
        if key in seen:
            diagnostics.append(f'{voucher["number"]} 与 {seen[key]} 的业务、日期和分录金额相同，请核查重复记账。')
        else:
            seen[key] = voucher["number"]
    return diagnostics


def grade_submission(user, book, task, snapshot):
    case = task.publication.case
    config = snapshot["config"]
    grading = {"reasons": []}
    scores = {"voucher_score": None, "report_score": None, "score": None}
    try:
        source = case.content_snapshot
        assessment = source.assessment
        standard = case.teaching_release.standard_reports
        snapshot.update(voucher_rules=assessment.scoring_rules, standard_reports=standard,
                        opening_balances=source.opening_balances, period=source.company)
        if config["report_weight"]:
            validate_weights(config["report_scoring"])
        recomputed, diagnostics = standard_reports(case.teaching_release.resource, source, assessment.reference_answers)
        errors = [row["message"] for row in diagnostics if row["level"] == "blocking"]
        if standard_amounts(standard) != standard_amounts(recomputed):
            errors.append("冻结标准报表与标准凭证重新计算的结果不一致。")
        if errors:
            raise InvalidScoringInput(errors)
    except (InvalidScoringInput, ValidationError, ObjectDoesNotExist) as error:
        grading["reasons"] = [{"owner": "teacher", "message": reason}
                              for reason in getattr(error, "issues", getattr(error, "messages", [str(error)]))]
        return scores, grading
    except (ValueError, KeyError, TypeError, ArithmeticError, RuntimeError):
        logger.exception("Invalid frozen reporting basis for task %s", task.pk)
        grading["reasons"] = [{"owner": "system", "message": "无法核验冻结的标准报表数据。"}]
        return scores, grading

    try:
        state, actual = reports_for_book(user, book)
        snapshot["book_state"] = {"digest": state.state_digest, "opening": state.opening, "period": state.period}
        snapshot["derived_reports"] = actual
    except (ValidationError, ValueError, KeyError, TypeError, ArithmeticError, RuntimeError):
        logger.exception("K0 student calculation failed for task %s", task.pk)
        state, actual = None, None
        grading["reasons"].append({"owner": "system", "message": "学生账套的核算数据无法可靠计算。"})
    try:
        result = grade_case(case, assessment.reference_answers, voucher_answers(snapshot["vouchers"], state),
                            assessment.scoring_rules)
    except InvalidScoringInput as error:
        grading["reasons"].extend({"owner": "teacher", "message": reason} for reason in error.issues)
        return scores, grading
    grading["vouchers"] = result
    grading["voucher_diagnostics"] = voucher_diagnostics(snapshot["vouchers"], result)
    scores["voucher_score"] = rounded(Decimal(100) * result["score"] / result["maximum"])
    if actual:
        errors = []
        for kind, report in actual.items():
            blockers = report_blockers(report)
            errors.extend(blockers)
            if not blockers and not any(col["key"] == PRIMARY[kind] and col["available"]
                                        for col in report["columns"]):
                grading["reasons"].append({"owner": "system", "message": f"{REPORTS[kind]}的必需列无法核验。"})
        for row in errors:
            if row["code"] not in STUDENT_BLOCKS:
                grading["reasons"].append({**row, "owner": "system" if row["owner"] != "teacher" else "teacher"})
        if not grading["reasons"] and config["report_weight"]:
            try:
                scores["report_score"], grading["reports"] = grade_reports(
                    standard, actual, snapshot["amounts"], config["report_scoring"],
                )
            except (ValueError, KeyError, TypeError, ArithmeticError):
                logger.exception("Report scoring failed for task %s", task.pk)
                grading["reasons"].append({"owner": "system", "message": "报表评分配置或评分数据无效。"})
    if not grading["reasons"]:
        scores["score"] = rounded((scores["voucher_score"] * config["voucher_weight"]
                                   + (scores["report_score"] or 0) * config["report_weight"]) / 100)
    return scores, grading


@write_task
def submit(user, task_id, revision, request_key):
    task = assigned_task(user, task_id)
    lock_task(task)
    previous = task.dynamic_submissions.filter(request_key=request_key).first()
    if previous is not None:
        return previous
    require_open(task)
    check_revision(task, revision)
    book = own_book(user, task, lock=True)
    # A student voucher transaction may have held the book lock until after
    # the assignment deadline. Validate the window again at the actual
    # consistency boundary, before any scoring evidence is captured.
    require_open(task)
    attempt = task.dynamic_submissions.count() + 1
    config = assignment_rules(task)
    if config["attempt_limit"] and attempt > config["attempt_limit"]:
        raise ValidationError("已用完本任务的考核提交次数。")
    if book.vouchers.filter(status=DynamicVoucher.Status.DRAFT).exists():
        raise ValidationError("请先校验通过或废弃未完成的凭证草稿。")
    vouchers = voucher_evidence(book)
    if sum(len(voucher["lines"]) for voucher in vouchers) > MAX_CASE_ENTRY_ROWS:
        raise ValidationError(f"一次提交最多包含 {MAX_CASE_ENTRY_ROWS} 行会计分录。")
    snapshot = {"book_id": str(book.pk), "case_version": task.publication.case.version, "config": config,
                "task_revision": task.revision, "amounts": report_draft(task), "vouchers": vouchers}
    scores, grading = grade_submission(user, book, task, snapshot)
    event = task.events.create(actor=user, status=Task.Status.SUBMITTED)
    submission = task.dynamic_submissions.create(
        event=event, request_key=request_key, attempt=attempt, case_version=task.publication.case,
        snapshot=json_data(snapshot), grading=json_data(grading), **scores,
    )
    task.revision += 1
    task.status = Task.Status.SUBMITTED
    task.save(update_fields=["revision", "status"])
    return submission


def available_return(task, count):
    cap = assessment_limit(task.publication.dynamic_assignment)
    return (task.status == Task.Status.SUBMITTED and (not cap or count < cap)
            and now() < task.publication.dynamic_assignment.ends_at)


@write_task
def return_to_student(actor, task_id, revision, reason):
    task = teacher_task(actor, task_id)
    lock_task(task)
    check_revision(task, revision)
    reason = reason.strip()
    if not reason or len(reason) > 2000:
        raise ValidationError("请输入退回原因，最多 2000 个字符。")
    if not available_return(task, task.dynamic_submissions.count()):
        raise ValidationError("此任务当前不能退回重新提交，请检查开放时间及考核次数。")
    task.events.create(actor=actor, status=Task.Status.RETURNED, body=reason)
    task.revision += 1
    task.status = Task.Status.RETURNED
    task.save(update_fields=["revision", "status"])
