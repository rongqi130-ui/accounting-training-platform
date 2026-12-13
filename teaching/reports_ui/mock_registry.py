"""Read-only access to the frozen mock report contract."""

import copy
import hashlib
import json
import threading
from pathlib import Path

DATA_PATH = Path(__file__).resolve().parent / "data" / "mock_reports_ui.json"
REPORT_KINDS = ("balance_sheet", "income_statement")

_lock = threading.Lock()
_data = None
_switched_state = {}


def _load():
    global _data
    if _data is None:
        with _lock:
            if _data is None:
                with DATA_PATH.open(encoding="utf-8") as resource:
                    _data = json.load(resource)
    return _data


def _clone(value):
    return copy.deepcopy(value)


def books():
    return _clone(_load()["books"])


def book(book_id):
    for row in _load()["books"]:
        if row["id"] == str(book_id):
            return _clone(row)
    return None


def _case(book_id):
    for key, case in _load()["cases"].items():
        if case["book"]["id"] == str(book_id):
            return key, case
    return None, None


def _effective_state(case):
    override = _switched_state.get(case["book"]["id"])
    return _clone(override) if override else _clone(case["state"])


def _next_state(case):
    current = _effective_state(case)
    seed = hashlib.sha256((case["book"]["id"] + "-post-write").encode("utf-8")).hexdigest()
    return {
        "digest": "sha256:" + seed,
        "engine_version": current["engine_version"],
        "template_version": current["template_version"],
        "checks_version": current["checks_version"],
        "generated_at": "2026-12-13T10:31:24+08:00",
    }


def _report_body(case, kind):
    if kind not in REPORT_KINDS:
        return None
    body = _clone(case[kind])
    body["state"] = _effective_state(case)
    return body


def state(book_id):
    key, case = _case(book_id)
    if case is None:
        return None
    balance_sheet = _report_body(case, "balance_sheet")
    income_statement = _report_body(case, "income_statement")
    diagnostics = []
    for report in (balance_sheet, income_statement):
        for check in report["checks"]:
            if check not in diagnostics:
                diagnostics.append(check)
    return {
        "book": _clone(case["book"]),
        "state": _effective_state(case),
        "availability": {
            column["key"]: _availability(column)
            for column in balance_sheet["columns"] + income_statement["columns"]
        },
        "diagnostics": diagnostics,
        "meta": {key: balance_sheet["meta"][key] for key in ("template_digest", "voucher_digest")},
    }


def report(book_id, kind, state_digest=None):
    """Return ``(status, body)``; ``status`` is 200, 404 or 409."""
    key, case = _case(book_id)
    if case is None:
        return 404, None
    current = _effective_state(case)
    if state_digest is not None and state_digest != current["digest"]:
        return 409, {"error": {"code": "report_state_changed",
                               "message": "数据已变化，请刷新后重试。",
                               "field": "state_digest", "params": {}},
                     "state": {"digest": current["digest"]}}
    return 200, _report_body(case, kind)


def _item_row(body, item):
    for row in body["items"]:
        if row["id"] == item:
            return row
    return None


def _availability(column):
    result = {"available": column["available"]}
    if not column["available"]:
        result["reason"] = column.get("reason")
    return result


def _synthesized_rules(case, body, item, column):
    mapping = _load()["trace_map"]
    labels = {row["id"]: row["label"] for row in body["items"]}
    row = _item_row(body, item)
    amount = row["amounts"][column] if row else None
    rules = []
    if item in mapping["formulas"]:
        for child, sign in mapping["formulas"][item]:
            rules.append({"item": child, "name": labels.get(child, child), "basis": "formula",
                          "sign": sign, "amount": body_rule_amount(body, child, column),
                          "vouchers": []})
        return rules
    for code, name, sign, basis in mapping["accounts"].get(item, []):
        rules.append({"account": code, "name": name, "basis": basis, "sign": sign,
                      "amount": amount, "vouchers": []})
    return rules


def body_rule_amount(body, item, column):
    row = _item_row(body, item)
    return row["amounts"][column] if row else None


def trace(book_id, *, kind, item, column, state_digest):
    """Return ``(status, body)`` for one item x column trace request."""
    key, case = _case(book_id)
    if case is None:
        return 404, None
    if case.get("pending_write") and case["book"]["id"] not in _switched_state:
        # The mock simulates a voucher write between the report read and the
        # trace request: the digest moves first, then the comparison fails.
        _switched_state[case["book"]["id"]] = _next_state(case)
    current = _effective_state(case)
    if state_digest != current["digest"]:
        return 409, {"error": {"code": "report_state_changed",
                               "message": "数据已变化，请刷新后重试。",
                               "field": "state_digest", "params": {}},
                     "state": {"digest": current["digest"]}}
    body = _report_body(case, kind)
    column_meta = next((entry for entry in body["columns"] if entry["key"] == column), None)
    if column_meta is None:
        return 400, _invalid("column", "请求列与报表类型不匹配。")
    if not column_meta["available"]:
        return 422, {"error": {"code": "report_column_unavailable",
                               "message": "请求列不可用，不能提供追溯金额。",
                               "field": "column",
                               "params": {"column": column, "reason": column_meta["reason"]}}}
    row = _item_row(body, item)
    if row is None:
        return 400, _invalid("item", "请求项目不存在。")
    amount = row["amounts"][column]
    if amount is None:
        return 422, {"error": {"code": "report_column_unavailable",
                               "message": "该项目在此列无可靠金额，不能提供追溯。",
                               "field": "item",
                               "params": {"column": column, "item": item,
                                          "reason": "item_amount_unavailable"}}}
    real = case["trace"].get(f"{kind}:{item}:{column}")
    if real is not None:
        return 200, _clone(real)
    rules = _synthesized_rules(case, body, item, column)
    return 200, {
        "report": {key_name: body["report"][key_name] for key_name in
                   ("id", "kind", "template_version")},
        "item": item,
        "column": column,
        "amount": amount,
        "state": {key_name: current[key_name] for key_name in
                  ("digest", "engine_version", "template_version", "checks_version")},
        "rules": rules,
        "truncated": False,
        "total_vouchers": sum(len(rule.get("vouchers") or ()) for rule in rules),
        "checks": [],
        "meta": _clone(body["meta"]),
    }


def _invalid(field, message):
    return {"error": {"code": "invalid_parameters", "message": message,
                      "field": field, "params": {}}}


def template():
    data = _load()
    return {
        "template": _clone(data["template"]),
        "reports": [
            {"kind": "balance_sheet", "items": 28, "columns": ["closing", "year_opening"]},
            {"kind": "income_statement", "items": 14, "columns": ["period", "ytd"]},
        ],
        "state": {
            "digest": data["template"]["digest"],
            "engine_version": "1.2.0",
            "template_version": data["template"]["version"],
            "checks_version": "1.2.0",
            "generated_at": "2026-12-13T10:19:00+08:00",
        },
        "meta": {"checks_version": "1.2.0"},
    }


def reset_switches():
    """Drop the simulated write so a fresh review starts from the same state."""
    _switched_state.clear()
