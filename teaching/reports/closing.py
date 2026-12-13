"""Classify K0 vouchers and separate profit/loss activity from closing entries."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal

from .mapping import PROFIT_LOSS_KINDS, resolve_mapping
from .state import ReportState

VoucherKind = Literal["T1", "T2", "T3", "T4"]
Direction = Literal["debit", "credit"]

_CURRENT_PROFIT = "4103"
_PROFIT_DISTRIBUTION = "4104"
_RETAINED_EARNINGS = "BS_UNDISTRIBUTED_PROFIT"


@dataclass(frozen=True)
class VoucherClassification:
    voucher_id: str
    number: str
    kind: VoucherKind


@dataclass(frozen=True)
class BusinessMovement:
    debit_cents: int
    credit_cents: int


@dataclass(frozen=True)
class ClosingLine:
    voucher_id: str
    number: str
    date: str
    voucher_index: int
    position: int
    account_code: str
    direction: Direction
    amount_cents: int
    pending_before_cents: int
    reversible_before_cents: int


@dataclass(frozen=True)
class ClosingEvent:
    operation: Literal["forward", "reversal"]
    line: ClosingLine
    pending_after_cents: int


@dataclass(frozen=True)
class ClosingDiagnostic:
    code: str
    severity: Literal["block_report", "warn", "info"]
    reason: str
    voucher_id: str | None = None
    number: str | None = None
    account_code: str | None = None
    error_code: str | None = None
    line: ClosingLine | None = None
    pending_cents: int | None = None


@dataclass(frozen=True)
class ClosingAnalysis:
    state_digest: str
    vouchers: tuple[VoucherClassification, ...]
    business_movements: Mapping[str, BusinessMovement] | None
    transfer_net_cents: int | None
    events: tuple[ClosingEvent, ...]
    diagnostics: tuple[ClosingDiagnostic, ...]

    @property
    def blocked(self):
        return self.business_movements is None


@dataclass
class _Pending:
    net: int
    outstanding: dict[int, int] = field(default_factory=lambda: {1: 0, -1: 0})
    reversed_directions: set[int] = field(default_factory=set)
    forward_vouchers: set[str] = field(default_factory=set)


def _closing_accounts(state):
    profit_loss = {code for code, row in state.accounts.items() if row["kind"] in PROFIT_LOSS_KINDS}
    plan = resolve_mapping(state.template, "balance_sheet", state.accounts, state.direct)
    groups = {_CURRENT_PROFIT: set(), _PROFIT_DISTRIBUTION: set()}
    for scope in plan.scopes:
        if scope.item == _RETAINED_EARNINGS and scope.root.upper() in groups:
            groups[scope.root.upper()].update(scope.accounts)
    return profit_loss, groups[_CURRENT_PROFIT], groups[_PROFIT_DISTRIBUTION]


def _classify(voucher, profit_loss, current_profit, profit_distribution):
    codes = {line["account_code"] for line in voucher["lines"]}
    if not codes & current_profit:
        return "T4"
    ordinary = codes - current_profit
    if codes & (current_profit & (profit_loss | profit_distribution)):
        return "T3"
    if ordinary and ordinary <= profit_distribution - profit_loss:
        return "T2"
    if ordinary and ordinary <= profit_loss - profit_distribution:
        return "T1"
    return "T3"


def _signed(line):
    return line["debit_cents"] - line["credit_cents"]


def _classify_closing_line(pending, line, voucher, voucher_index):
    change = _signed(line)
    direction = 1 if change > 0 else -1
    amount = abs(change)
    reversible = pending.outstanding[-direction]
    location = ClosingLine(
        voucher_id=voucher["id"], number=voucher["number"], date=voucher["date"],
        voucher_index=voucher_index, position=line["position"], account_code=line["account_code"],
        direction="debit" if direction == 1 else "credit", amount_cents=amount,
        pending_before_cents=pending.net, reversible_before_cents=reversible,
    )
    # The model has no reversal link. Prefer an entry that entirely reduces
    # the actual pending balance. Otherwise an entire line can undo an
    # observed, still-unreversed closing in the opposite posting direction.
    reduces_pending = pending.net * direction < 0
    if reduces_pending and amount <= abs(pending.net):
        pending.outstanding[direction] += amount
        pending.forward_vouchers.add(voucher["id"])
        pending.net += change
        reworked = direction in pending.reversed_directions
        pending.reversed_directions.discard(direction)
        return ClosingEvent("forward", location, pending.net), (
            ClosingDiagnostic("C06b", "info", "closing_redone", voucher["id"], voucher["number"],
                              location.account_code, line=location) if reworked else None
        )
    if amount <= reversible:
        pending.outstanding[-direction] -= amount
        pending.reversed_directions.add(-direction)
        pending.net += change
        return ClosingEvent("reversal", location, pending.net), None

    exceeds_pending = reduces_pending or (pending.net == 0 and reversible == 0
                                           and pending.outstanding[direction] > 0)
    reason = "closing_exceeds_pending" if exceeds_pending else "reversal_exceeds_forward"
    return None, ClosingDiagnostic(
        "C06a", "block_report", reason, voucher["id"], voucher["number"],
        location.account_code, "E02", location,
    )


def _pending_diagnostics(accounts):
    for code, pending in sorted(accounts.items()):
        if pending.net:
            closing_direction = -1 if pending.net > 0 else 1
            if pending.outstanding[closing_direction]:
                yield ClosingDiagnostic("C06c", "warn", "partial_closing",
                                        account_code=code, pending_cents=pending.net)
            else:
                yield ClosingDiagnostic("C08", "info", "unclosed_balance",
                                        account_code=code, pending_cents=pending.net)
        if len(pending.forward_vouchers) > 1:
            yield ClosingDiagnostic("C06d", "info", "closing_in_batches", account_code=code)


def analyze_closing(state: ReportState) -> ClosingAnalysis:
    """Read only B1's validated state. Amounts use integer cents, debit positive.

    The T4 movement map contains only profit/loss account movements. The V12
    transfer is the signed net debit of current profit in T2. Both are absent
    when income-statement activity cannot be safely calculated.
    """
    profit_loss, current_profit, profit_distribution = _closing_accounts(state)
    # B1 supplies this order and its positions. Do not sort display numbers
    # lexically or let line processing reorder vouchers created on one date.
    classified = tuple(
        VoucherClassification(voucher["id"], voucher["number"],
                              _classify(voucher, profit_loss, current_profit, profit_distribution))
        for voucher in state.vouchers
    )
    structural = tuple(
        ClosingDiagnostic("C05", "block_report", "unrecognized_closing_structure",
                          row.voucher_id, row.number, error_code="E01")
        for row in classified if row.kind == "T3"
    )
    if structural:
        return ClosingAnalysis(state.state_digest, classified, None, None, (), structural)

    # B1 has already normalized and checked the book opening and ledger. The
    # per-account running balance here exists only to interpret closing lines.
    pending = {code: _Pending(state.direct[code]["opening_net"]) for code in profit_loss}
    debits, credits, events, diagnostics = {}, {}, [], []
    transfer = 0
    for voucher_index, (voucher, classification) in enumerate(zip(state.vouchers, classified), start=1):
        for line in voucher["lines"]:
            code = line["account_code"]
            if classification.kind == "T2" and code in current_profit:
                transfer += _signed(line)
            if code not in pending:
                continue
            if classification.kind == "T4":
                debits[code] = debits.get(code, 0) + line["debit_cents"]
                credits[code] = credits.get(code, 0) + line["credit_cents"]
                pending[code].net += _signed(line)
            elif classification.kind == "T1":
                event, diagnostic = _classify_closing_line(pending[code], line, voucher, voucher_index)
                if diagnostic is not None:
                    diagnostics.append(diagnostic)
                if event is None:
                    return ClosingAnalysis(state.state_digest, classified, None, None,
                                           tuple(events), tuple(diagnostics))
                events.append(event)

    diagnostics.extend(_pending_diagnostics(pending))
    movements = {code: BusinessMovement(debits[code], credits[code]) for code in sorted(debits)}
    return ClosingAnalysis(state.state_digest, classified, MappingProxyType(movements), transfer,
                           tuple(events), tuple(diagnostics))
