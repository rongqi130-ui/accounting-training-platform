"""Calculate the K0 income statement from one already validated report state."""

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Literal

from .closing import ClosingAnalysis, analyze_closing
from .income_trace import (
    FormulaContribution, FormulaTermContribution, IncomeContributions, capture_contributions, record_scope,
)
from .mapping import PROFIT_LOSS_KINDS, MappingPlan, resolve_mapping
from .period_rules import AFTER_JANUARY_START, ANNUAL_ACTIVITY_INCOMPLETE, CROSS_YEAR, OPENING_INCOMPLETE
from .state import ReportState

_REPORT = "income_statement"
_NET_PROFIT = "IS_NET_PROFIT"
_INTEREST = "IS_INTEREST_EXPENSE"
_RETAINED_EARNINGS = "BS_UNDISTRIBUTED_PROFIT"
_CURRENT_PROFIT = "4103"
_PROFIT_DISTRIBUTION = "4104"
_CUMULATIVE_DIAGNOSTICS = {
    CROSS_YEAR: "C19a", AFTER_JANUARY_START: "C19b",
    OPENING_INCOMPLETE: "C19c", ANNUAL_ACTIVITY_INCOMPLETE: "C19d",
}


@dataclass(frozen=True)
class IncomeItem:
    id: str
    label: str
    type: str
    period_cents: int | None
    ytd_cents: int | None


@dataclass(frozen=True)
class IncomeDiagnostic:
    code: str
    severity: Literal["block_report", "degrade_item", "degrade_column", "warn", "info"]
    owner: Literal["teacher", "system"]
    reason: str
    account_code: str | None = None
    item_id: str | None = None
    voucher_id: str | None = None
    position: int | None = None


@dataclass(frozen=True)
class V12Check:
    status: Literal["passed", "not_applicable", "failed"]
    reasons: tuple[str, ...] = ()
    transfer_net_cents: int | None = None
    difference_cents: int | None = None


@dataclass(frozen=True)
class IncomeStatement:
    state_digest: str
    items: tuple[IncomeItem, ...]
    period_available: bool
    ytd_available: bool
    ytd_reason: str | None
    diagnostics: tuple[IncomeDiagnostic, ...]
    v12: V12Check
    contributions: IncomeContributions | None = field(default=None, repr=False, compare=False)

    @property
    def blocked(self):
        return not self.period_available


def _closing_diagnostics(closing):
    return [
        IncomeDiagnostic(entry.code, entry.severity, "system", entry.reason, entry.account_code,
                         voucher_id=entry.voucher_id, position=entry.line.position if entry.line else None)
        for entry in closing.diagnostics
    ]


def _unsupported_reason(code, accounts, unsupported):
    reason = None
    while code is not None:
        account = accounts[code]
        if code.upper() == "6117" or account["name"] == "其他收益":
            return "other_income_unsupported"
        if code.upper() in unsupported:
            reason = "unsupported_profit_loss_account"
        code = account["parent"]
    return reason


def _income_mapping_diagnostics(plan, active, state):
    unsupported = {code.upper() for code in state.template.options["unsupported_accounts"]}
    unsupported_active = set()
    for code in sorted(active):
        if reason := _unsupported_reason(code, state.accounts, unsupported):
            unsupported_active.add(code)
            yield IncomeDiagnostic("C03b", "block_report", "teacher", reason, code)
    for issue in plan.issues:
        if issue.reason == "account_unmapped":
            if issue.account not in unsupported_active:
                yield IncomeDiagnostic("C03", "block_report", "teacher", "unmapped_profit_loss", issue.account)
        elif issue.items == (_INTEREST,) or issue.reason in {"subset_outside_parent", "ambiguous_subset"}:
            yield IncomeDiagnostic("C17", "degrade_item", "teacher", issue.reason, issue.account, _INTEREST)
        else:
            yield IncomeDiagnostic("C04", "block_report", "teacher", issue.reason, issue.account)
    invalid = {(scope.item, code) for scope in plan.scopes if scope.item != _INTEREST
               for code in scope.accounts if state.accounts[code]["kind"] not in PROFIT_LOSS_KINDS}
    for item, code in sorted(invalid):
        yield IncomeDiagnostic("C04", "block_report", "teacher", "mapped_account_is_not_profit_loss", code, item)


def _calculate_details(state, plan: MappingPlan, closing: ClosingAnalysis, diagnostics):
    movements = closing.business_movements
    assert movements is not None
    amounts = {item["id"]: 0 for item in state.template.items[_REPORT] if item["type"] == "detail"}
    scopes = defaultdict(list)
    interest = None
    interest_invalid = any(entry.code == "C17" for entry in diagnostics)
    interest_scope = False
    impairment_enabled = any(state.template.options["switches"].values())
    for scope in plan.scopes:
        rule = state.template.mappings[scope.rule_index]
        contribution = record_scope(scope, rule, state.accounts, movements)
        net = sum(row.amount_cents for row in contribution.accounts)
        if scope.item == _INTEREST:
            interest_scope = True
            if interest_invalid:
                continue
            has_activity = any(code in movements for code in scope.accounts)
            if not has_activity or net < 0:
                reason = "interest_no_business_activity" if not has_activity else "interest_negative"
                diagnostics.append(IncomeDiagnostic("C17", "degrade_item", "system", reason, scope.root, _INTEREST))
            else:
                interest = net
                scopes[scope.item].append(contribution)
        elif rule["condition"] == "impairment_enabled" and not impairment_enabled:
            if net:
                diagnostics.append(IncomeDiagnostic("C03b", "block_report", "teacher",
                                                    "impairment_disabled_with_net_activity", scope.root, scope.item))
        else:
            amounts[scope.item] += net
            scopes[scope.item].append(contribution)
    if not interest_scope:
        diagnostics.append(IncomeDiagnostic("C17", "degrade_item", "teacher",
                                            "interest_detail_missing", item_id=_INTEREST))
    amounts[_INTEREST] = interest
    return amounts, scopes


def _check_v12(state, closing, net_profit):
    # Reuse the public template's equity scopes solely to select book inputs.
    # Sum direct changes once per source account, including any parent posting
    # balance in the frozen opening. Do not reconstruct closing vouchers or T.
    equity_plan = resolve_mapping(state.template, "balance_sheet", state.accounts, state.direct)
    groups = defaultdict(set)
    for scope in equity_plan.scopes:
        if scope.item == _RETAINED_EARNINGS:
            groups[scope.root.upper()].update(scope.accounts)
    current = groups[_CURRENT_PROFIT]
    distribution = groups[_PROFIT_DISTRIBUTION]
    profit_loss = {code for code, row in state.accounts.items() if row["kind"] in PROFIT_LOSS_KINDS}

    reasons = []
    opening = state.opening
    if not opening or opening.keys() != state.accounts.keys():
        reasons.append("opening_incomplete")
    elif sum(row["debit_cents"] - row["credit_cents"] for row in opening.values()):
        reasons.append("opening_unbalanced")
    # The snapshot has opening amounts, but no evidence of the origin of a
    # carried 4103 balance. A zero in every 4103 account is conclusive here.
    if any(state.direct[code]["opening_net"] for code in current):
        reasons.append("current_profit_opening_origin_unverified")
    if current & distribution or profit_loss & (current | distribution):
        reasons.append("profit_account_scope_ambiguous")
    transfer = closing.transfer_net_cents
    if transfer is None:
        reasons.append("closing_transfer_unavailable")
    if any(state.direct[code]["opening_net"] != row["debit_cents"] - row["credit_cents"]
           for code, row in opening.items()):
        reasons.append("opening_ledger_basis_mismatch")
    if reasons:
        return V12Check("not_applicable", tuple(reasons))
    assert transfer is not None
    observed = transfer + sum(state.direct[code]["opening_net"] - state.direct[code]["closing_net"]
                              for code in current | profit_loss)
    difference = net_profit - observed
    if difference:
        return V12Check("failed", ("unexplained_v12_difference",), transfer, difference)
    return V12Check("passed", transfer_net_cents=transfer, difference_cents=0)


def _result(state, amounts, diagnostics, v12, contributions=None):
    period_available = amounts is not None
    ytd_available = (period_available and state.flags["cumulative_available"]
                     and state.flags["cumulative_source"] == "period")
    ytd_reason = None
    if not period_available:
        ytd_reason = "income_statement_blocked"
    elif not ytd_available:
        ytd_reason = state.flags["cumulative_reason"] or ANNUAL_ACTIVITY_INCOMPLETE
        diagnostics.append(IncomeDiagnostic(_CUMULATIVE_DIAGNOSTICS.get(ytd_reason, "C19"),
                                            "degrade_column", "system", ytd_reason))
    items = tuple(
        IncomeItem(row["id"], row["label"], row["type"],
                   amounts[row["id"]] if period_available else None,
                   amounts[row["id"]] if ytd_available else None)
        for row in state.template.items[_REPORT]
    )
    return IncomeStatement(state.state_digest, items, period_available, ytd_available,
                           ytd_reason, tuple(diagnostics), v12, contributions)


def calculate_income_statement(state: ReportState) -> IncomeStatement:
    """Return ordered K0 items in integer cents. Unavailable amounts are None."""
    closing = analyze_closing(state)
    diagnostics = _closing_diagnostics(closing)
    if closing.business_movements is None:
        return _result(state, None, diagnostics, V12Check("not_applicable", ("closing_blocked",)))

    if not state.vouchers:
        missing = sorted(code for code, account in state.accounts.items()
                         if account["kind"] in PROFIT_LOSS_KINDS and code not in state.opening)
        if missing:
            diagnostics.extend(IncomeDiagnostic("C20", "block_report", "system",
                                                "missing_profit_loss_opening_without_ready_vouchers", code)
                               for code in missing)
            return _result(state, None, diagnostics, V12Check("not_applicable", ("opening_incomplete",)))

    active = {code for code, movement in closing.business_movements.items()
              if movement.debit_cents or movement.credit_cents}
    plan = resolve_mapping(state.template, _REPORT, state.accounts, state.direct, required_accounts=active)
    diagnostics.extend(_income_mapping_diagnostics(plan, active, state))
    if any(entry.severity == "block_report" for entry in diagnostics):
        return _result(state, None, diagnostics, V12Check("not_applicable", ("income_mapping_unreliable",)))

    amounts, scopes = _calculate_details(state, plan, closing, diagnostics)
    if any(entry.severity == "block_report" for entry in diagnostics):
        return _result(state, None, diagnostics, V12Check("not_applicable", ("income_mapping_unreliable",)))

    formulas = {}
    for formula in state.template.calculations:
        if not formula["id"].startswith("F-IS-"):
            continue
        terms = tuple(FormulaTermContribution(term["item"], term["sign"], term["sign"] * amounts[term["item"]])
                      for term in formula["terms"])
        amounts[formula["item"]] = sum(term.amount_cents for term in terms)
        formulas[formula["item"]] = FormulaContribution(formula["id"], terms)

    v12 = _check_v12(state, closing, amounts[_NET_PROFIT])
    if v12.status == "failed":
        diagnostics.append(IncomeDiagnostic("C12", "block_report", "system", v12.reasons[0], item_id=_NET_PROFIT))
        return _result(state, None, diagnostics, v12)
    evidence = capture_contributions(state, closing, scopes, formulas)
    return _result(state, amounts, diagnostics, v12, evidence)
