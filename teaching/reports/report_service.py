"""One-snapshot entry point and common report projections."""

from dataclasses import dataclass
from time import perf_counter

from django.utils import timezone

from ..dynamic_ledgers import load_report_state, serialize_cents
from .balance_sheet import calculate_balance_sheet
from .checks import report_checks
from .income_statement import calculate_income_statement
from .state import ReportState
from .state_version import CHECKS_VERSION, ENGINE_VERSION, canonical_digest

BALANCE = "balance_sheet"
INCOME = "income_statement"
CALCULATORS = {BALANCE: calculate_balance_sheet, INCOME: calculate_income_statement}


@dataclass(frozen=True)
class ReportCalculation:
    state: ReportState
    results: dict
    started: float


class ReportStateChanged(ValueError):
    def __init__(self, digest):
        self.digest = digest


def calculate_reports(state, kinds=tuple(CALCULATORS), *, started=None):
    if started is None:
        started = perf_counter()
    return ReportCalculation(state, {kind: CALCULATORS[kind](state) for kind in kinds}, started)


def read_reports(actor, book_id, kinds, expected_digest=None):
    started = perf_counter()
    state = load_report_state(actor, book_id)
    if expected_digest is not None and expected_digest != state.state_digest:
        raise ReportStateChanged(state.state_digest)
    return calculate_reports(state, kinds, started=started)


def state_info(template, digest):
    return {"digest": digest, "engine_version": ENGINE_VERSION, "template_version": template.meta["version"],
            "checks_version": CHECKS_VERSION, "generated_at": timezone.now().isoformat()}


def context_payload(calculation):
    state = calculation.state
    return {
        "book": {"id": state.book_id, "period": state.period},
        "state": state_info(state.template, state.state_digest),
        "meta": {"template_digest": state.template.digest,
                 "voucher_digest": canonical_digest(state.vouchers),
                 "duration_ms": int((perf_counter() - calculation.started) * 1000)},
    }


def format_amount(cents):
    return None if cents is None else serialize_cents(cents)


def columns_for(state, kind, result):
    if kind == BALANCE:
        states = (result.closing, result.year_opening)
        flags = [(row.available, row.reason) for row in states]
    else:
        flags = [(result.period_available, "income_statement_blocked" if result.blocked else None),
                 (result.ytd_available, result.ytd_reason)]
    return [{**column, "available": available, "reason": reason}
            for column, (available, reason) in zip(state.template.columns[kind], flags, strict=True)]


def report_identity(state, kind):
    if kind not in CALCULATORS:
        raise ValueError("Unknown report kind")
    return {"id": state.template.meta["template_id"], "kind": kind,
            "template_version": state.template.meta["version"], "unit": "元"}


def report_payload(calculation, kind):
    state, result = calculation.state, calculation.results[kind]
    items = []
    for row, template_row in zip(result.items, state.template.items[kind], strict=True):
        meta = dict(template_row)
        if kind == BALANCE:
            amounts = {"closing": format_amount(row.closing_cents),
                       "year_opening": format_amount(row.year_opening_cents)}
        else:
            meta.update(section=None, level=1)
            amounts = {"period": format_amount(row.period_cents), "ytd": format_amount(row.ytd_cents)}
        items.append({**meta, "amounts": amounts})
    payload = {
        **context_payload(calculation), "report": report_identity(state, kind),
        "columns": columns_for(state, kind, result), "items": items,
        "checks": report_checks(state, result, kind),
    }
    if kind == INCOME:
        check = result.v12
        payload["meta"]["v12"] = {
            "status": check.status, "reasons": list(check.reasons),
            "transfer_net": format_amount(check.transfer_net_cents) if not result.blocked else None,
            "difference": format_amount(check.difference_cents) if not result.blocked else None,
        }
    return payload


def state_payload(calculation):
    state = calculation.state
    diagnostics, availability = [], {}
    for kind, result in calculation.results.items():
        diagnostics.extend(report_checks(state, result, kind))
        for column in columns_for(state, kind, result):
            if column["key"] in ("year_opening", "ytd"):
                availability[column["key"]] = {"available": column["available"], "reason": column["reason"]}
    return {**context_payload(calculation), "availability": availability, "diagnostics": diagnostics}


def template_payload(template):
    return {
        "template": {"id": template.meta["template_id"], "version": template.meta["version"],
                     "effective_from": template.meta["effective_from"], "digest": template.digest},
        "reports": [{"kind": kind, "items": len(template.items[kind]),
                     "columns": [column["key"] for column in template.columns[kind]]} for kind in CALCULATORS],
        "state": state_info(template, template.digest),
        "meta": {"checks_version": CHECKS_VERSION},
    }
