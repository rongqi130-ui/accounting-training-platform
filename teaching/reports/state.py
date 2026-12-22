"""Read one authorized, bounded ledger snapshot for K0."""

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass

from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.db.models import Q
from django.http import Http404

from .. import dynamic_ledgers as ledgers
from ..ledger_api import _vendor_guard, authorized_context
from ..models import DynamicVoucher
from .mapping import resolve_mapping
from .period_rules import activity_is_complete, activity_manifest, annual_column_flags
from .state_version import build_state_digest
from .template import ReportTemplate, load_template


@dataclass(frozen=True)
class ReportState:
    book_id: str
    period: dict
    accounts: dict
    opening: dict
    direct: dict
    aggregate: dict
    vouchers: tuple
    counts: dict
    flags: dict
    diagnostics: tuple
    template: ReportTemplate
    state_digest: str
    has_draft_vouchers: bool = False


def _report_vouchers(vouchers):
    result = []
    for voucher in sorted(vouchers, key=lambda v: (v["date"], v["created_at"], v["id"])):
        result.append({
            "id": str(voucher["id"]),
            "number": voucher["number"],
            "date": voucher["date"].isoformat(),
            "created_at": voucher["created_at"].isoformat(),
            "revision": voucher["revision"],
            "memo": voucher["memo"],
            "business_id": str(voucher["business_id"]),
            "lines": tuple({
                "id": line["id"],
                "position": line["position"],
                "account_code": line["account_code"],
                "debit_cents": line["debit_cents"],
                "credit_cents": line["credit_cents"],
            } for line in voucher["lines"]),
        })
    return tuple(result)


def _annual_evidence(context, period_end):
    draft, ready = DynamicVoucher.Status.DRAFT, DynamicVoucher.Status.READY
    unresolved = (context.book.vouchers
                  .filter(Q(status=draft) | Q(status=ready, date__gt=period_end))
                  .order_by().values_list("status", flat=True).distinct())
    statuses = set(unresolved)
    return {
        "businesses": activity_manifest(context.snapshot.transactions, *context.period),
        "has_drafts": draft in statuses,
        "has_late_ready": ready in statuses,
    }


# MySQL transaction-scoped isolation for one report read. `SET TRANSACTION`
# without SESSION/GLOBAL applies to the next transaction only, so the
# connection's configured isolation (settings_mysql: READ COMMITTED) and the
# server default stay untouched.
MYSQL_READ_ISOLATION = "REPEATABLE READ"


@contextmanager
def _consistent_read():
    """Read every report input from one committed database state.

    SQLite keeps its original mechanism: a DEFERRED read transaction (WAL
    snapshot) while production writes use IMMEDIATE.

    MySQL is configured READ COMMITTED by Django (``init_connection_state``
    applies ``OPTIONS["isolation_level"]``), where each statement takes a new
    snapshot; the probe, snapshot load, voucher join and annual evidence could
    therefore mix states committed between statements. A transaction-scoped
    REPEATABLE READ gives InnoDB one consistent read view for the whole read
    without changing the session or global isolation. When a transaction is
    already open, MySQL refuses to change its isolation
    (ER_CANT_CHANGE_TX_CHARACTERISTICS, 1568) and this read must neither commit
    nor roll back the caller's transaction; a savepoint keeps exception
    recovery local to this read and leaves the enclosing transaction usable.
    """
    _vendor_guard()
    if connection.vendor == "mysql":
        with _mysql_consistent_read():
            yield
        return
    with _sqlite_consistent_read():
        yield


@contextmanager
def _sqlite_consistent_read():
    with ExitStack() as scope:
        # Production writes use IMMEDIATE. A report only needs a read snapshot.
        write_mode = connection.transaction_mode
        try:
            connection.transaction_mode = "DEFERRED"
            scope.enter_context(transaction.atomic())
        finally:
            connection.transaction_mode = write_mode
        yield


@contextmanager
def _mysql_consistent_read():
    if connection.in_atomic_block or not connection.get_autocommit():
        # An enclosing transaction owns the isolation level and its outcome.
        # Nested `atomic()` is a savepoint on MySQL: an exception rolls back
        # only this read and the outer transaction stays usable.
        with transaction.atomic():
            yield
        return
    with connection.cursor() as cursor:
        cursor.execute(f"SET TRANSACTION ISOLATION LEVEL {MYSQL_READ_ISOLATION}")
    # `transaction.atomic()` disables autocommit and starts the transaction on
    # the first statement, which consumes the one-transaction isolation set
    # above. On exit (commit or rollback) Django restores autocommit and MySQL
    # is back on the session isolation for the next transaction.
    with transaction.atomic():
        yield


def read_report_state(actor, book_id):
    """Compute direct, aggregate and version from one consistent read view."""
    with _consistent_read():
        try:
            book = ledgers.load_book(actor, book_id)
        except PermissionDenied:
            raise Http404("无法访问该动态账套。") from None
        context = authorized_context(book)
        resolved = ledgers.ledger_range(context.period)
        rows, counts, vouchers = ledgers.fetch_validated_vouchers(context, resolved)
        evidence = _annual_evidence(context, resolved["end"])
        return build_report_state(context, resolved, rows, counts, vouchers, evidence)


def build_report_state(context, resolved, rows, counts, vouchers, evidence):
    """Build K0 input using the shared ledger and closure checks on bounded rows."""
    direct, consumed = ledgers._calculate_direct_accounts(context, resolved, vouchers)
    ledgers._verify_direct_closure(context, resolved, vouchers, direct, consumed, counts, rows)
    aggregate, processed, depths, contributions = ledgers._calculate_aggregate_accounts(context, direct)
    ledgers._verify_aggregate_closure(context, direct, aggregate, processed, contributions, depths)
    book = context.book
    template = load_template()
    start, end = context.period
    period = {"start": start.isoformat(), "end": end.isoformat()}
    chart, parents = context.chart
    accounts = {code: {**chart[code], "postable": code not in parents} for code in sorted(chart)}
    opening = {code: {"debit_cents": debit, "credit_cents": credit}
               for code, (debit, credit) in sorted(context.openings.items())}
    vouchers = _report_vouchers(vouchers)

    # A sparse snapshot can be valid for ledger arithmetic. Its omitted opening
    # rows are still unknown evidence for a year-opening figure.
    opening_plan = resolve_mapping(template, "balance_sheet", accounts, direct, required_accounts=(
        code for code, entry in opening.items() if entry["debit_cents"] or entry["credit_cents"]
    ))
    flags = annual_column_flags(
        start, end,
        opening_complete=bool(opening) and opening.keys() == accounts.keys() and not opening_plan.issues,
        activity_complete=activity_is_complete(
            evidence["businesses"], vouchers, has_drafts=evidence["has_drafts"],
            has_late_ready=evidence["has_late_ready"],
        ),
    )
    diagnostics = []
    if evidence["has_late_ready"]:
        diagnostics.append({
            "code": "C18", "owner": "system", "severity": "warn",
            "message": "存在晚于账套截止日的 ready 凭证，未计入本期。",
        })

    return ReportState(
        book_id=str(book.pk), period=period, accounts=accounts, opening=opening, direct=direct,
        aggregate=aggregate, vouchers=vouchers, counts=counts, flags=flags,
        diagnostics=tuple(diagnostics), template=template, has_draft_vouchers=evidence["has_drafts"],
        state_digest=build_state_digest(template=template, book_id=str(book.pk), period=period,
                                        accounts=accounts, opening=opening, vouchers=vouchers,
                                        annual_evidence=evidence, flags=flags),
    )
