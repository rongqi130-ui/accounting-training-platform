"""资产负债表按列追溯。

只读取 calculate_balance_sheet 记录的实际贡献证据，不重新实现金额算法；
同一 state_digest 保证计算与追溯引用同一次一致读取。
"""

from __future__ import annotations

from dataclasses import dataclass

from .balance_sheet import (
    BALANCE_ITEMS,
    FIXED_ASSETS,
    FORMULA_ITEMS,
    UNDISTRIBUTED,
)

MAX_TRACE_VOUCHERS = 200


class BalanceTraceError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class VoucherReference:
    voucher_id: str
    number: str
    date: str
    memo: str
    business_id: str
    line_id: str
    position: int
    debit_cents: int
    credit_cents: int
    signed_cents: int


@dataclass(frozen=True)
class AccountTrace:
    code: str
    name: str
    kind: str
    mode: str
    condition: str
    sign: int
    reclass: str | None
    contra: str | None
    opening_net_cents: int
    period_debit_cents: int
    period_credit_cents: int
    net_cents: int
    amount_cents: int
    excluded_cents: int
    vouchers: tuple
    voucher_count: int
    truncated: bool


@dataclass(frozen=True)
class TermTrace:
    item_id: str
    label: str
    sign: int
    amount_cents: int


@dataclass(frozen=True)
class BalanceTrace:
    item_id: str
    label: str
    type: str
    section: str
    column: str
    state_digest: str
    template_digest: str
    amount_cents: int
    accounts: tuple
    terms: tuple
    voucher_count: int
    truncated: bool
    notes: tuple


def _fail(code, message):
    raise BalanceTraceError(code, message)


def _labels(state):
    return {row["id"]: row for row in state.template.items["balance_sheet"]}


def _voucher_evidence(state, account, sign, shown):
    """按凭证顺序收集某科目的分录引用，只保留 allowed 凭证集合内的行。"""
    references = []
    for voucher in state.vouchers:
        if voucher["id"] not in shown:
            continue
        for line in voucher["lines"]:
            if line["account_code"] != account:
                continue
            references.append(VoucherReference(
                voucher_id=voucher["id"], number=voucher["number"], date=voucher["date"],
                memo=voucher["memo"], business_id=voucher["business_id"],
                line_id=line["id"], position=line["position"],
                debit_cents=line["debit_cents"], credit_cents=line["credit_cents"],
                signed_cents=sign * (line["debit_cents"] - line["credit_cents"])))
    return tuple(references)


def _detail_trace(sheet, state, item_id, column, data, limit):
    rows = [row for row in data.contributions if row.item == item_id]
    if not rows:
        if data.amounts.get(item_id) == 0:
            return (), (f"本账套没有 {item_id} 的明细科目，金额为真实零。",), 0, False
        _fail("report_internal_inconsistency", f"{item_id} 缺少计算贡献记录。")
    accounts, notes = [], []
    codes = {row.account for row in rows}
    if column == "closing":
        all_ids = [voucher["id"] for voucher in state.vouchers
                   if any(line["account_code"] in codes for line in voucher["lines"])]
        shown = set(all_ids[:limit])
    else:
        all_ids, shown = [], set()
    for row in rows:
        meta = state.accounts.get(row.account, {})
        vouchers = _voucher_evidence(state, row.account, row.sign, shown) if column == "closing" else ()
        accounts.append(AccountTrace(
            code=row.account, name=meta.get("name", row.account), kind=meta.get("kind", ""),
            mode=row.mode, condition=row.condition, sign=row.sign, reclass=row.reclass,
            contra=row.contra, opening_net_cents=row.opening_net_cents,
            period_debit_cents=row.period_debit_cents, period_credit_cents=row.period_credit_cents,
            net_cents=row.net_cents, amount_cents=row.amount_cents,
            excluded_cents=row.excluded_cents, vouchers=vouchers,
            voucher_count=len(all_ids), truncated=len(all_ids) > len(shown),
        ))
        if row.condition == "debit_balance" and row.excluded_cents:
            notes.append(f"科目 {row.account} 为贷方余额，按重分类规则不计入 {item_id}。")
        if row.condition == "credit_balance" and row.excluded_cents:
            notes.append(f"科目 {row.account} 为借方余额，按重分类规则不计入 {item_id}。")
        if row.contra:
            notes.append(f"科目 {row.account} 作为备抵科目按 {row.sign} 方向抵减。")
    if len(all_ids) > len(shown):
        notes.append(f"仅展示前 {len(shown)} 张不同凭证，金额按全部 {len(all_ids)} 张凭证计算。")
    if sum(row.amount_cents for row in rows) != data.amounts[item_id]:
        _fail("report_internal_inconsistency", f"{item_id} 的贡献合计与报表金额不一致。")
    if item_id == UNDISTRIBUTED:
        notes.append("未分配利润 = −(本年利润 4103 + 利润分配 4104 + 未结转损益净额)，只计一次。")
    if item_id == FIXED_ASSETS:
        notes.append("固定资产按原值减累计折旧后的净额列示。")
    return tuple(accounts), tuple(notes), len(all_ids), len(all_ids) > len(shown)


def _formula_trace(state, item_id, data):
    labels = _labels(state)
    for formula_id, item, terms in data.formulas:
        if item != item_id:
            continue
        trace_terms = tuple(TermTrace(term_item, labels.get(term_item, {}).get("label", term_item),
                                      sign, amount) for term_item, sign, amount in terms)
        total = sum(sign * amount for _, sign, amount in terms)
        if total != data.amounts[item_id]:
            _fail("report_internal_inconsistency", f"{item_id} 的公式结果与报表金额不一致。")
        notes = (f"{formula_id}：合计项目只由模板公式产生，引用 "
                 f"{'、'.join(term.item_id for term in trace_terms)}。",)
        return trace_terms, notes
    _fail("report_internal_inconsistency", f"{item_id} 缺少模板公式记录。")


def trace_balance_sheet(sheet, state, item_id, *, column="closing", state_digest=None,
                        voucher_limit=MAX_TRACE_VOUCHERS):
    """追溯单个资产负债表项目在指定列的金额来源。"""
    if column not in {"closing", "year_opening"}:
        _fail("invalid_column", "column 只支持 closing 或 year_opening。")
    if item_id not in BALANCE_ITEMS:
        _fail("unknown_item", f"{item_id} 不是资产负债表项目。")
    if state.state_digest != sheet.state_digest:
        _fail("report_state_changed", "追溯所用快照与报表计算快照不一致。")
    if state_digest is not None and state_digest != sheet.state_digest:
        _fail("report_state_changed", "请求的 state_digest 已过期，请重新获取报表。")
    if voucher_limit < 0:
        _fail("invalid_parameters", "voucher_limit 不能为负数。")
    data = sheet.closing if column == "closing" else sheet.year_opening
    if sheet.blocked:
        _fail("report_blocked", "资产负债表已阻断，不返回不可信金额。")
    if not data.available:
        _fail("column_unavailable", f"{column} 列不可用（{data.reason}），不返回金额。")
    amount = data.amounts.get(item_id)
    if amount is None:
        _fail("report_blocked", f"{item_id} 金额不可用。")

    labels = _labels(state)
    meta = labels[item_id]
    if item_id in FORMULA_ITEMS:
        terms, notes = _formula_trace(state, item_id, data)
        accounts, count, truncated = (), 0, False
    else:
        accounts, notes, count, truncated = _detail_trace(sheet, state, item_id, column, data,
                                                          voucher_limit)
        terms = ()
    if column == "year_opening":
        notes = notes + ("年初列取账套期初余额（opening）映射计算，不引用凭证。",)
    return BalanceTrace(
        item_id=item_id, label=meta["label"], type=meta["type"], section=meta["section"],
        column=column, state_digest=sheet.state_digest, template_digest=sheet.template_digest,
        amount_cents=amount, accounts=accounts, terms=terms, voucher_count=count,
        truncated=truncated, notes=notes,
    )
