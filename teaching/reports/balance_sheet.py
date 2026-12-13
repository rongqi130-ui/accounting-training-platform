"""K0 动态资产负债表（B4）计算。

只消费一次 ReportState 快照：科目表、期初、direct、aggregate、模板与期间规则。
不查询数据库，不重新实现总账核算，合计项目只由模板公式产生。
"""

from __future__ import annotations

from dataclasses import dataclass

from .mapping import PROFIT_LOSS_KINDS, resolve_mapping
from .period_rules import (
    AFTER_JANUARY_START,
    ANNUAL_ACTIVITY_INCOMPLETE,
    CROSS_YEAR,
    OPENING_INCOMPLETE,
)
from .template import RECLASS_SIDES, REPORT_ITEMS

BALANCE_ITEMS = REPORT_ITEMS["balance_sheet"]
FORMULA_ITEMS = tuple(BALANCE_ITEMS[index] for index in (7, 10, 11, 18, 20, 21, 26, 27))
DETAIL_ITEMS = tuple(item for item in BALANCE_ITEMS if item not in FORMULA_ITEMS)
MEMO_ITEMS = frozenset()
COLUMN_REASON_CODES = {
    CROSS_YEAR: "C19a",
    AFTER_JANUARY_START: "C19b",
    OPENING_INCOMPLETE: "C19c",
    ANNUAL_ACTIVITY_INCOMPLETE: "C19d",
}
UNDISTRIBUTED = "BS_UNDISTRIBUTED_PROFIT"
FIXED_ASSETS = "BS_FIXED_ASSETS"


@dataclass(frozen=True)
class BalanceSheetItem:
    id: str
    label: str
    type: str
    section: str
    closing_cents: int | None
    year_opening_cents: int | None


@dataclass(frozen=True)
class BalanceDiagnostic:
    code: str
    owner: str
    severity: str
    message: str
    reason: str | None = None
    account_code: str | None = None
    item_id: str | None = None


@dataclass(frozen=True)
class AccountContribution:
    """单个科目对一个明细项目的实际贡献证据。"""

    item: str
    account: str
    sign: int
    mode: str
    condition: str
    reclass: str | None
    contra: str | None
    opening_net_cents: int
    period_debit_cents: int
    period_credit_cents: int
    net_cents: int
    amount_cents: int
    excluded_cents: int


@dataclass(frozen=True)
class ColumnContributions:
    column: str
    available: bool
    reason: str | None
    amounts: dict
    contributions: tuple
    formulas: tuple


@dataclass(frozen=True)
class BalanceSheet:
    state_digest: str
    template_digest: str
    items: tuple
    blocked: bool
    diagnostics: tuple
    closing: ColumnContributions
    year_opening: ColumnContributions

    def amount(self, item_id, column="closing"):
        data = self.closing if column == "closing" else self.year_opening
        return None if data.amounts is None else data.amounts.get(item_id)


def _column_amounts(plan, template, direct, column, aggregate=None):
    """按映射范围计算明细，并按模板公式派生合计项目。"""
    rows, amounts, mismatches = [], {}, []
    for scope in plan.scopes:
        rule = template.mappings[scope.rule_index]
        condition, sign = rule["condition"], rule["sign"]
        if condition not in {"always", *RECLASS_SIDES}:
            continue
        total = 0
        for code in scope.accounts:
            net = direct[code]["closing_net"]
            if condition == "always":
                included = True
            elif condition == "debit_balance":
                included = net > 0
            else:
                included = net < 0
            amount = sign * net if included else 0
            total += amount
            rows.append(AccountContribution(
                item=scope.item, account=code, sign=sign, mode=scope.mode, condition=condition,
                reclass=rule.get("reclass"), contra=rule.get("contra") and scope.root,
                opening_net_cents=direct[code]["opening_net"],
                period_debit_cents=direct[code]["period_debit"],
                period_credit_cents=direct[code]["period_credit"],
                net_cents=net, amount_cents=amount,
                excluded_cents=0 if included else sign * net,
            ))
        amounts[scope.item] = amounts.get(scope.item, 0) + total
        if (aggregate is not None and scope.mode == "aggregate" and condition == "always"
                and scope.root in aggregate):
            expected = aggregate[scope.root]["closing_net"]
            if expected != total * sign:
                mismatches.append((scope.item, scope.root, expected, total * sign))
    for calc in template.calculations:
        if calc["item"] not in FORMULA_ITEMS:
            continue
        total = 0
        for term in calc["terms"]:
            total += term["sign"] * amounts.get(term["item"], 0)
        amounts[calc["item"]] = total
    formulas = tuple(
        (calc["id"], calc["item"], tuple(
            (term["item"], term["sign"], amounts.get(term["item"], 0)) for term in calc["terms"]))
        for calc in template.calculations if calc["item"] in FORMULA_ITEMS
    )
    return amounts, tuple(rows), formulas, tuple(mismatches)


def _opening_direct(state):
    """年初列：把期初余额当作期末净额，复用同一套映射与公式。"""
    direct = {}
    for code in state.accounts:
        entry = state.opening.get(code) or {"debit_cents": 0, "credit_cents": 0}
        net = entry["debit_cents"] - entry["credit_cents"]
        direct[code] = {"opening_net": net, "period_debit": 0, "period_credit": 0,
                        "closing_net": net}
    return direct


def _mapping_diagnostics(plan, template, direct, diagnostics):
    unsupported = set(template.options["unsupported_accounts"])
    emitted = set()

    def add(code, owner, severity, message, reason, account=None, item=None):
        key = (code, reason, account, item)
        if key in emitted:
            return
        emitted.add(key)
        diagnostics.append(BalanceDiagnostic(
            code=code, owner=owner, severity=severity, message=message,
            reason=reason, account_code=account, item_id=item))

    for issue in plan.issues:
        reason = issue.reason
        if reason == "contra_is_descendant":
            add("C05", "teacher", "block_report",
                f"备抵科目 {issue.account} 不能是被备抵科目的后代。", reason, issue.account,
                issue.items[0] if issue.items else None)
        elif reason in {"overlapping_scopes", "parent_direct_omits_descendants",
                        "parent_own_balance_omitted", "mixed_account_kind_scope"}:
            add("C04", "teacher", "block_report",
                f"科目 {issue.account} 的取数范围存在重复、遗漏或类型冲突。", reason,
                issue.account, issue.items[0] if issue.items else None)
        elif reason == "account_unmapped":
            code = "C03b" if issue.account in unsupported else "C03"
            add(code, "teacher", "block_report",
                f"科目 {issue.account} 有余额但未映射到任何资产负债表项目。", reason, issue.account)
    for code in sorted(unsupported):
        entry = direct.get(code)
        if entry is None:
            continue
        if entry["opening_net"] or entry["closing_net"]:
            add("C03b", "teacher", "block_report",
                f"科目 {code} 属 K0 首版不支持范围，其余额使报表不可靠。",
                "unsupported_account", code)


def _column_diagnostics(state, diagnostics):
    flags = state.flags
    if flags.get("year_opening_available"):
        return
    reason = flags.get("year_opening_reason")
    diagnostics.append(BalanceDiagnostic(
        code=COLUMN_REASON_CODES.get(reason, "C19c"), owner="system", severity="degrade_column",
        message="年初余额列不可用，金额返回 null，不以期初或期末替代。",
        reason=reason, item_id=None))


def calculate_balance_sheet(state):
    """计算 28 项动态资产负债表；阻断时全部金额为 None。"""
    template = state.template
    accounts, direct = state.accounts, state.direct
    required = tuple(sorted(code for code, entry in direct.items()
                            if entry["closing_net"] or entry["opening_net"]))
    plan = resolve_mapping(template, "balance_sheet", accounts, direct,
                           required_accounts=required)
    diagnostics = []
    _mapping_diagnostics(plan, template, direct, diagnostics)
    opening_reliable = (bool(state.opening) and set(state.opening) == set(accounts)
                        and not plan.issues)
    if not opening_reliable:
        diagnostics.append(BalanceDiagnostic(
            code="C19c", owner="teacher", severity="degrade_column", reason="opening_incomplete",
            message="期初余额不完整，期末余额无法可靠推导，年初列同时降级。"))
        diagnostics.append(BalanceDiagnostic(
            code="C20", owner="teacher", severity="block_report", reason="opening_incomplete",
            message="期初数据缺失导致报表不可信，拒绝返回金额，不归责学生。"))

    closing_amounts, closing_rows, closing_formulas, closing_mismatches = _column_amounts(
        plan, template, direct, "closing", aggregate=state.aggregate)
    for item, root, expected, actual in closing_mismatches:
        diagnostics.append(BalanceDiagnostic(
            code="C20", owner="system", severity="block_report", reason="aggregate_closure_mismatch",
            message=f"科目 {root} 的 aggregate 汇总 {expected} 分与逐科目合计 {actual} 分不等。",
            account_code=root, item_id=item))

    flags = state.flags
    opening_available = bool(flags.get("year_opening_available"))
    opening_amounts, opening_rows, opening_formulas = {}, (), ()
    opening_reason = flags.get("year_opening_reason")
    if opening_available:
        opening_direct = _opening_direct(state)
        opening_required = tuple(sorted(code for code, entry in opening_direct.items()
                                        if entry["closing_net"]))
        opening_plan = resolve_mapping(template, "balance_sheet", accounts, opening_direct,
                                       required_accounts=opening_required)
        opening_amounts, opening_rows, opening_formulas, _ = _column_amounts(
            opening_plan, template, opening_direct, "year_opening")
    _column_diagnostics(state, diagnostics)

    blocked = any(row.severity == "block_report" for row in diagnostics)
    totals = (closing_amounts.get("BS_TOTAL_ASSETS", 0),
              closing_amounts.get("BS_TOTAL_LIABILITIES_AND_EQUITY", 0))
    if not blocked and totals[0] != totals[1]:
        diagnostics.append(BalanceDiagnostic(
            code="C12", owner="system", severity="block_report", reason="balance_sheet_not_balanced",
            message=f"资产总计 {totals[0]} 分与负债和所有者权益总计 {totals[1]} 分不等，报表不可信。",
            item_id="BS_TOTAL_LIABILITIES_AND_EQUITY"))
        blocked = True
    undistributed = closing_amounts.get(UNDISTRIBUTED, 0)
    if undistributed < 0:
        diagnostics.append(BalanceDiagnostic(
            code="C14c", owner="student", severity="info", reason="legal_loss",
            message="未分配利润为负数，属合法亏损，正常展示负号。", item_id=UNDISTRIBUTED))
    for item in ("BS_TOTAL_LIABILITIES",):
        if not blocked and closing_amounts.get(item, 0) < 0:
            diagnostics.append(BalanceDiagnostic(
                code="C14", owner="student", severity="warn", reason="negative_liabilities",
                message="负债合计为负数，请核对负债科目方向。", item_id=item))

    for existing in state.diagnostics:
        diagnostics.append(BalanceDiagnostic(
            code=existing.get("code", "C18"), owner=existing.get("owner", "system"),
            severity=existing.get("severity", "warn"), message=existing.get("message", "")))

    closed = None if blocked else {item: closing_amounts.get(item, 0) for item in BALANCE_ITEMS}
    opened = None if (blocked or not opening_available) else {
        item: opening_amounts.get(item, 0) for item in BALANCE_ITEMS}
    items = []
    labels = {row["id"]: row for row in template.items["balance_sheet"]}
    for item_id in BALANCE_ITEMS:
        meta = labels[item_id]
        items.append(BalanceSheetItem(
            id=item_id, label=meta["label"], type=meta["type"], section=meta["section"],
            closing_cents=None if closed is None else closed.get(item_id, 0),
            year_opening_cents=None if opened is None else opened.get(item_id, 0)))

    return BalanceSheet(
        state_digest=state.state_digest,
        template_digest=template.digest,
        items=tuple(items),
        blocked=blocked,
        diagnostics=tuple(diagnostics),
        closing=ColumnContributions("closing", True, None, closed, closing_rows, closing_formulas),
        year_opening=ColumnContributions("year_opening", opening_available, opening_reason,
                                         opened, opening_rows, opening_formulas),
    )
