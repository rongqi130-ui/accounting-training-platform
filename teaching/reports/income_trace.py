"""Provenance captured by B5 and the income-statement trace projection."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal

from ..dynamic_ledgers import serialize_cents

if TYPE_CHECKING:
    from .income_statement import IncomeStatement

TRACE_VOUCHER_LIMIT = 200


@dataclass(frozen=True)
class AccountContribution:
    code: str
    name: str
    kind: str
    debit_cents: int
    credit_cents: int
    amount_cents: int


@dataclass(frozen=True)
class ScopeContribution:
    rule_index: int
    root: str
    mode: str
    basis: str
    sign: int
    condition: str
    accounts: tuple[AccountContribution, ...]


@dataclass(frozen=True)
class FormulaTermContribution:
    item_id: str
    sign: int
    amount_cents: int


@dataclass(frozen=True)
class FormulaContribution:
    rule_id: str
    terms: tuple[FormulaTermContribution, ...]


@dataclass(frozen=True)
class _SourceLine:
    voucher_id: str
    number: str
    date: str
    sequence: int
    line_id: int | str
    position: int
    account_code: str
    debit_cents: int
    credit_cents: int


@dataclass(frozen=True)
class IncomeContributions:
    state_digest: str
    book_id: str
    period_start: str
    period_end: str
    template_digest: str
    scopes: Mapping[str, tuple[ScopeContribution, ...]]
    formulas: Mapping[str, FormulaContribution]
    source_lines: Mapping[str, tuple[_SourceLine, ...]]


@dataclass(frozen=True)
class IncomeTraceLine:
    line_id: int | str
    position: int
    account_code: str
    debit_cents: int
    credit_cents: int
    amount_cents: int


@dataclass(frozen=True)
class IncomeTraceVoucher:
    id: str
    number: str
    date: str
    lines: tuple[IncomeTraceLine, ...]


@dataclass(frozen=True)
class IncomeTrace:
    state_digest: str
    book_id: str
    template_digest: str
    item_id: str
    column: Literal["period", "ytd"]
    source_column: Literal["period"]
    period_start: str
    period_end: str
    amount_cents: int
    scopes: tuple[ScopeContribution, ...]
    formula: FormulaContribution | None
    vouchers: tuple[IncomeTraceVoucher, ...]
    total_vouchers: int
    truncated: bool


class IncomeTraceError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def record_scope(scope, rule, accounts, movements):
    """Build the actual account amounts used in B5's scoped sum."""
    rows = []
    for code in scope.accounts:
        movement = movements.get(code)
        debit, credit = (0, 0) if movement is None else (movement.debit_cents, movement.credit_cents)
        row = accounts[code]
        rows.append(AccountContribution(code, row["name"], row["kind"], debit, credit,
                                        rule["sign"] * (debit - credit)))
    return ScopeContribution(scope.rule_index, scope.root, scope.mode, rule["source"],
                             rule["sign"], rule["condition"], tuple(rows))


def capture_contributions(state, closing, scopes, formulas):
    """Attach original lines to the amounts and rules recorded in the same B5 run."""
    active = {account.code for item_scopes in scopes.values() for scope in item_scopes
              for account in scope.accounts if account.debit_cents or account.credit_cents}
    business_ids = {voucher.voucher_id for voucher in closing.vouchers if voucher.kind == "T4"}
    source_lines = defaultdict(list)
    for sequence, voucher in enumerate(state.vouchers):
        if voucher["id"] not in business_ids:
            continue
        for line in voucher["lines"]:
            code = line["account_code"]
            if code in active:
                source_lines[code].append(_SourceLine(
                    voucher["id"], voucher["number"], voucher["date"], sequence, line["id"],
                    line["position"], code, line["debit_cents"], line["credit_cents"],
                ))
    return IncomeContributions(
        closing.state_digest, state.book_id, state.period["start"], state.period["end"],
        state.template.digest, MappingProxyType({key: tuple(value) for key, value in scopes.items()}),
        MappingProxyType(dict(formulas)),
        MappingProxyType({key: tuple(value) for key, value in source_lines.items()}),
    )


def _detail_vouchers(scopes, sources, amount):
    lines = {}
    account_total = 0
    for scope in scopes:
        for account in scope.accounts:
            entries = sources.get(account.code, ())
            account_total += account.amount_cents
            if (sum(row.debit_cents for row in entries) != account.debit_cents
                    or sum(row.credit_cents for row in entries) != account.credit_cents):
                raise IncomeTraceError("report_internal_inconsistency")
            for source in entries:
                key = (source.voucher_id, source.position)
                if key in lines:
                    raise IncomeTraceError("report_internal_inconsistency")
                lines[key] = source, scope.sign * (source.debit_cents - source.credit_cents)
    if account_total != amount or sum(signed for _, signed in lines.values()) != amount:
        raise IncomeTraceError("report_internal_inconsistency")

    grouped = defaultdict(list)
    headers = {}
    for source, signed in sorted(lines.values(), key=lambda entry: (entry[0].sequence, entry[0].position)):
        key = source.voucher_id
        headers[key] = (source.number, source.date)
        grouped[key].append(IncomeTraceLine(source.line_id, source.position, source.account_code,
                                            source.debit_cents, source.credit_cents, signed))
    total = len(grouped)
    vouchers = tuple(IncomeTraceVoucher(key, *headers[key], tuple(grouped[key]))
                     for key in list(grouped)[:TRACE_VOUCHER_LIMIT])
    return vouchers, total


def trace_income_statement(statement: "IncomeStatement", item_id: str, column: str, *,
                           state_digest: str) -> IncomeTrace:
    """Project already-calculated evidence. Rejections never contain amounts."""
    if (not isinstance(item_id, str) or not item_id or column not in ("period", "ytd")
            or not isinstance(state_digest, str) or not state_digest):
        raise IncomeTraceError("invalid_parameters")
    if state_digest != statement.state_digest:
        raise IncomeTraceError("report_state_changed")
    if statement.blocked or (column == "ytd" and not statement.ytd_available):
        raise IncomeTraceError("report_column_unavailable")

    item = next((row for row in statement.items if row.id == item_id), None)
    if item is None:
        raise IncomeTraceError("invalid_parameters")
    amount = item.period_cents if column == "period" else item.ytd_cents
    if amount is None:
        raise IncomeTraceError("report_column_unavailable")
    evidence = statement.contributions
    if evidence is None or evidence.state_digest != state_digest:
        raise IncomeTraceError("report_internal_inconsistency")

    scopes = evidence.scopes.get(item_id, ())
    formula = evidence.formulas.get(item_id)
    vouchers, total = (), 0
    if item.type in ("subtotal", "total"):
        if formula is None or sum(term.amount_cents for term in formula.terms) != amount:
            raise IncomeTraceError("report_internal_inconsistency")
    else:
        vouchers, total = _detail_vouchers(scopes, evidence.source_lines, amount)
    return IncomeTrace(
        state_digest, evidence.book_id, evidence.template_digest, item_id, column, "period",
        evidence.period_start, evidence.period_end, amount, scopes, formula, vouchers, total,
        total > len(vouchers),
    )


def _serialize(value):
    if isinstance(value, tuple):
        return [_serialize(row) for row in value]
    if isinstance(value, dict):
        return {key.removesuffix("_cents"): serialize_cents(row) if key.endswith("_cents") else _serialize(row)
                for key, row in value.items()}
    return value


def serialize_income_trace(trace: IncomeTrace) -> dict:
    """Render the foundation fields with the existing signed two-decimal formatter."""
    return _serialize(asdict(trace))
