"""B9 projection of the two calculators' actual contribution evidence."""

from collections import defaultdict

from .balance_trace import BalanceTraceError, trace_balance_sheet
from .checks import report_checks
from .income_trace import IncomeTraceError, trace_income_statement
from .report_service import BALANCE, columns_for, context_payload, format_amount, report_identity


class ReportTraceError(ValueError):
    def __init__(self, code, field=None):
        self.code = code
        self.field = field


def _voucher(voucher_id, number, date, line_id, position, debit, credit, contribution):
    return {"id": voucher_id, "number": number, "date": date, "line_id": line_id, "position": position,
            "debit": format_amount(debit) if debit else None, "credit": format_amount(credit) if credit else None,
            "contribution": format_amount(contribution)}


def _rule(name, basis, sign, contribution, vouchers, **fields):
    # WorkBuddy's viewer displays the formula sign beside the source amount.
    # Keep the actual signed contribution explicit for machine reconciliation.
    return {"name": name, "basis": basis, "sign": sign, "amount": format_amount(sign * contribution),
            "contribution": format_amount(contribution), "vouchers": vouchers, **fields}


def _balance_rules(trace):
    rules = [
        _rule(row.label, "formula", row.sign, row.sign * row.amount_cents, [], item=row.item_id)
        for row in trace.terms
    ]
    for row in trace.accounts:
        excluded = ((row.condition == "debit_balance" and row.net_cents <= 0)
                    or (row.condition == "credit_balance" and row.net_cents >= 0))
        vouchers = [
            _voucher(v.voucher_id, v.number, v.date, v.line_id, v.position,
                     v.debit_cents, v.credit_cents, None if excluded else v.signed_cents)
            for v in row.vouchers
        ]
        basis = "opening_net" if trace.column == "year_opening" else "closing_net"
        rules.append(_rule(
            row.name, basis, row.sign, row.amount_cents, vouchers, account=row.code, kind=row.kind,
            mode=row.mode, condition=row.condition, reclass=row.reclass, contra=row.contra,
            opening_net=format_amount(row.opening_net_cents), period_debit=format_amount(row.period_debit_cents),
            period_credit=format_amount(row.period_credit_cents), net=format_amount(row.net_cents),
            excluded=format_amount(row.excluded_cents),
        ))
    return rules


def _income_rules(trace, labels):
    if trace.formula:
        return [_rule(labels[term.item_id], "formula", term.sign, term.amount_cents, [], item=term.item_id)
                for term in trace.formula.terms]

    refs = defaultdict(list)
    for header in trace.vouchers:
        for line in header.lines:
            refs[line.account_code].append(_voucher(
                header.id, header.number, header.date, line.line_id, line.position,
                line.debit_cents, line.credit_cents, line.amount_cents,
            ))
    return [_rule(account.name, scope.basis, scope.sign, account.amount_cents, refs[account.code],
                  account=account.code, kind=account.kind, mode=scope.mode, condition=scope.condition,
                  debit=format_amount(account.debit_cents), credit=format_amount(account.credit_cents))
            for scope in trace.scopes for account in scope.accounts]


def trace_payload(calculation, kind, item, column, digest):
    state, result = calculation.state, calculation.results[kind]
    if digest != state.state_digest:
        raise ReportTraceError("report_state_changed", "state_digest")
    if not any(row["key"] == column and row["available"] for row in columns_for(state, kind, result)):
        raise ReportTraceError("report_column_unavailable", "column")
    labels = {row.id: row.label for row in result.items}
    if item not in labels:
        raise ReportTraceError("invalid_parameters", "item")
    try:
        if kind == BALANCE:
            trace = trace_balance_sheet(result, state, item, column=column, state_digest=digest)
            rules, total, notes = _balance_rules(trace), trace.voucher_count, list(trace.notes)
        else:
            trace = trace_income_statement(result, item, column, state_digest=digest)
            rules, total, notes = _income_rules(trace, labels), trace.total_vouchers, []
    except (BalanceTraceError, IncomeTraceError) as error:
        if error.code in {"report_column_unavailable", "report_blocked", "column_unavailable"}:
            raise ReportTraceError("report_column_unavailable", "column") from error
        if error.code == "report_state_changed":
            raise ReportTraceError("report_state_changed", "state_digest") from error
        raise ReportTraceError("report_internal_inconsistency", "item") from error
    return {
        **context_payload(calculation), "report": report_identity(state, kind), "item": item, "column": column,
        "amount": format_amount(trace.amount_cents), "rules": rules, "truncated": trace.truncated,
        "total_vouchers": total, "checks": report_checks(state, result, kind), "notes": notes,
    }
