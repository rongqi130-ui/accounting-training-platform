"""Shared report diagnostics and display policy."""

from dataclasses import dataclass

from .period_rules import AFTER_JANUARY_START, ANNUAL_ACTIVITY_INCOMPLETE, CROSS_YEAR, OPENING_INCOMPLETE

COLUMN_CODES = {
    CROSS_YEAR: "C19a", AFTER_JANUARY_START: "C19b",
    OPENING_INCOMPLETE: "C19c", ANNUAL_ACTIVITY_INCOMPLETE: "C19d",
}
COLUMN_MESSAGES = {
    CROSS_YEAR: "账套跨年度，年度列不可用。",
    AFTER_JANUARY_START: "账套起日不是 1 月 1 日，年度列不可用。",
    OPENING_INCOMPLETE: "年初余额证据不足。",
    ANNUAL_ACTIVITY_INCOMPLETE: "年度业务证据不足，本年累计金额不可用。",
}
CHECK_MESSAGES = {
    "C03": "存在未映射的科目，报表金额不可用。",
    "C03b": "存在当前模板不支持的取数项目，报表金额不可用。",
    "C04": "科目取数范围不一致。",
    "C05": "无法可靠识别结转结构。",
    "C06a": "结转金额超过可验证范围。",
    "C06b": "检测到合法冲回后重做。",
    "C06c": "存在部分结转。",
    "C06d": "检测到合法分批结转。",
    "C08": "存在未结转损益。",
    "C12": "报表勾稽检查未通过。",
    "C17": "利息费用明细证据不足或金额异常。",
    "C20": "账套数据完整性校验未通过。",
}
SEVERITY_ORDER = {"block_report": 0, "ungradeable": 0, "block_item": 1, "degrade_item": 1,
                  "degrade_column": 2, "warn": 3, "info": 4}


@dataclass(frozen=True)
class Check:
    code: str
    owner: str
    severity: str
    message: str
    reason: str | None = None
    account_code: str | None = None
    item_id: str | None = None


def opening_data_missing(state):
    """Incomplete explicit openings together with draft-only activity lack a period basis."""
    return bool(state.has_draft_vouchers and not state.vouchers and state.accounts.keys() - state.opening.keys())


def balance_checks(amounts, contributions, aggregate):
    """Check reported signs and net values without calculating report amounts."""
    asset_items = (
        "BS_CASH", "BS_NOTES_RECEIVABLE", "BS_ACCOUNTS_RECEIVABLE", "BS_PREPAYMENTS",
        "BS_OTHER_RECEIVABLES", "BS_INVENTORY", "BS_OTHER_CURRENT_ASSETS",
        "BS_FIXED_ASSETS", "BS_INTANGIBLE_ASSETS",
    )
    for item in asset_items:
        if amounts.get(item, 0) < 0:
            yield Check("C13", "system", "block_report", "资产项目金额为负。", "negative_asset", item_id=item)
    for row in contributions:
        if row.item == "BS_CASH" and row.amount_cents < 0:
            yield Check("C13", "system", "block_report", "货币资金科目余额为负。",
                        "negative_cash_account", row.account, row.item)
    for item in ("BS_SHORT_TERM_LOANS", "BS_ACCOUNTS_PAYABLE", "BS_ADVANCES_FROM_CUSTOMERS",
                 "BS_EMPLOYEE_BENEFITS_PAYABLE", "BS_TAXES_PAYABLE", "BS_OTHER_PAYABLES", "BS_LONG_TERM_LOANS",
                 "BS_PAID_IN_CAPITAL", "BS_CAPITAL_RESERVE", "BS_SURPLUS_RESERVE"):
        if amounts.get(item, 0) < 0:
            code = "C14b" if item in {"BS_PAID_IN_CAPITAL", "BS_CAPITAL_RESERVE", "BS_SURPLUS_RESERVE"} else "C14a"
            yield Check(code, "system", "block_report", "重分类后仍存在异常余额。", "negative_balance", item_id=item)
    for item in ("BS_FIXED_ASSETS", "BS_INTANGIBLE_ASSETS"):
        if amounts.get(item, 0) < 0 and any(row.item == item and row.contra for row in contributions):
            yield Check("C15", "system", "block_report", "备抵余额超过原值。", "contra_exceeds_cost", item_id=item)
    for code, row in aggregate.items():
        if code.upper() == "5101" and row["closing_net"]:
            yield Check("C21b", "teacher", "block_report", "制造费用期末尚未结平。", "manufacturing_unsettled", code)
        if code.upper() in {"5001", "5201"} and row["closing_net"] < 0:
            yield Check("C21a", "system", "block_report", "生产成本或劳务成本期末余额为负。", "negative_cost", code)


def _project(entry, report):
    get = entry.get if isinstance(entry, dict) else lambda key, default=None: getattr(entry, key, default)
    code, reason = get("code"), get("reason")
    if reason == "balance_sheet_not_balanced":
        code = "C09"
    target = {"report": report}
    for source, key in (("account_code", "account"), ("item_id", "item"),
                        ("voucher_id", "voucher"), ("position", "position")):
        if (value := get(source)) is not None:
            target[key] = value
    if get("severity") == "degrade_column":
        target["columns"] = ["year_opening" if report == "balance_sheet" else "ytd"]
    # Public diagnostics use fixed messages. Internal failures can contain
    # amounts or storage details in their diagnostic text.
    message = COLUMN_MESSAGES.get(reason) or CHECK_MESSAGES.get(code)
    if message is None:
        message = {
            "C09": "资产总计与负债及权益总计不相等。",
            "C13": "资产明细存在异常负余额。",
            "C14a": "负债存在异常负余额。",
            "C14b": "权益存在异常负余额。",
            "C14c": "本期出现合法亏损，保留负号。",
            "C15": "备抵余额超过原值。",
            "C18": "存在期间外凭证，未计入出数。",
            "C21a": "生产成本或劳务成本为负。",
            "C21b": "制造费用期末尚未结平。",
            "C21c": "研发支出或工程施工余额超出 K0 可支持范围。",
        }.get(code, "请核对报表数据。")
    result = {"code": code, "owner": get("owner", "system"), "severity": get("severity"),
              "message": message, "target": target}
    if reason is not None:
        result["reason"] = reason
    return result


def report_checks(state, result, report):
    """Unify diagnostics from the authoritative calculator and shared snapshot."""
    entries = (*result.diagnostics, *state.diagnostics) if report == "income_statement" else result.diagnostics
    rows = [_project(entry, report) for entry in entries]
    return sorted(rows, key=lambda row: (SEVERITY_ORDER.get(row["severity"], 5), row["owner"], row["code"]))
