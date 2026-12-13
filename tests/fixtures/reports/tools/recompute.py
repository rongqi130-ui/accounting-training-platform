#!/usr/bin/env python
"""K0 报表账例独立算术复核工具（3B-3T-01）。

只读取 tests/fixtures/reports 下的账例 JSON，用整数分与 Decimal 从科目、期初和逐笔凭证
重新推导总账、试算平衡、资产负债表 28 项、利润表 14 项、年度列可用性与 V12 勾稽，
再与文件中的 expected 逐项比对。

本工具不导入、不调用 teaching.reports 下的任何被测服务。

用法：
    python tests/fixtures/reports/tools/recompute.py            # 校验全部账例
    python tests/fixtures/reports/tools/recompute.py --case K0-G01
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

BS_ITEMS = [
    "BS_CASH", "BS_NOTES_RECEIVABLE", "BS_ACCOUNTS_RECEIVABLE", "BS_PREPAYMENTS",
    "BS_OTHER_RECEIVABLES", "BS_INVENTORY", "BS_OTHER_CURRENT_ASSETS",
    "BS_TOTAL_CURRENT_ASSETS", "BS_FIXED_ASSETS", "BS_INTANGIBLE_ASSETS",
    "BS_TOTAL_NON_CURRENT_ASSETS", "BS_TOTAL_ASSETS", "BS_SHORT_TERM_LOANS",
    "BS_ACCOUNTS_PAYABLE", "BS_ADVANCES_FROM_CUSTOMERS", "BS_EMPLOYEE_BENEFITS_PAYABLE",
    "BS_TAXES_PAYABLE", "BS_OTHER_PAYABLES", "BS_TOTAL_CURRENT_LIABILITIES",
    "BS_LONG_TERM_LOANS", "BS_TOTAL_NON_CURRENT_LIABILITIES", "BS_TOTAL_LIABILITIES",
    "BS_PAID_IN_CAPITAL", "BS_CAPITAL_RESERVE", "BS_SURPLUS_RESERVE",
    "BS_UNDISTRIBUTED_PROFIT", "BS_TOTAL_EQUITY", "BS_TOTAL_LIABILITIES_AND_EQUITY",
]

IS_ITEMS = [
    "IS_OPERATING_REVENUE", "IS_OPERATING_COST", "IS_TAXES_AND_SURCHARGES",
    "IS_SELLING_EXPENSES", "IS_ADMIN_EXPENSES", "IS_FINANCE_EXPENSES",
    "IS_INTEREST_EXPENSE", "IS_ASSET_IMPAIRMENT_LOSS", "IS_OPERATING_PROFIT",
    "IS_NON_OPERATING_INCOME", "IS_NON_OPERATING_EXPENSE", "IS_PROFIT_BEFORE_TAX",
    "IS_INCOME_TAX_EXPENSE", "IS_NET_PROFIT",
]

# K0 模板 k0_v1_2.json 的明细映射（金额一律按“借 − 贷”净额参与计算）。
MAPPINGS = [
    ("BS_CASH", ["1001", "1002", "1012"], 1, "always"),
    ("BS_NOTES_RECEIVABLE", ["1121"], 1, "always"),
    ("BS_ACCOUNTS_RECEIVABLE", ["1122", "2203"], 1, "debit_balance"),
    ("BS_PREPAYMENTS", ["1123", "2202"], 1, "debit_balance"),
    ("BS_OTHER_RECEIVABLES", ["1221"], 1, "always"),
    ("BS_INVENTORY", ["1401", "1402", "1403", "1405", "1408", "1411", "5001", "5201"], 1, "always"),
    ("BS_OTHER_CURRENT_ASSETS", ["2221"], 1, "debit_balance"),
    ("BS_FIXED_ASSETS", ["1601", "1602"], 1, "always"),
    ("BS_INTANGIBLE_ASSETS", ["1701", "1702"], 1, "always"),
    ("BS_SHORT_TERM_LOANS", ["2001"], -1, "always"),
    ("BS_ACCOUNTS_PAYABLE", ["1123", "2202"], -1, "credit_balance"),
    ("BS_ADVANCES_FROM_CUSTOMERS", ["1122", "2203"], -1, "credit_balance"),
    ("BS_EMPLOYEE_BENEFITS_PAYABLE", ["2211"], -1, "always"),
    ("BS_TAXES_PAYABLE", ["2221"], -1, "credit_balance"),
    ("BS_OTHER_PAYABLES", ["2241", "2231", "2232"], -1, "always"),
    ("BS_LONG_TERM_LOANS", ["2501"], -1, "always"),
    ("BS_PAID_IN_CAPITAL", ["4001"], -1, "always"),
    ("BS_CAPITAL_RESERVE", ["4002"], -1, "always"),
    ("BS_SURPLUS_RESERVE", ["4101"], -1, "always"),
]

RECLASS_PAIRS = {
    ("BS_ACCOUNTS_RECEIVABLE", "BS_ADVANCES_FROM_CUSTOMERS"),
    ("BS_PREPAYMENTS", "BS_ACCOUNTS_PAYABLE"),
    ("BS_OTHER_CURRENT_ASSETS", "BS_TAXES_PAYABLE"),
}

IS_MAPPINGS = [
    ("IS_OPERATING_REVENUE", ["6001", "6051"], -1),
    ("IS_OPERATING_COST", ["6401", "6402"], 1),
    ("IS_TAXES_AND_SURCHARGES", ["6403"], 1),
    ("IS_SELLING_EXPENSES", ["6601"], 1),
    ("IS_ADMIN_EXPENSES", ["6602"], 1),
    ("IS_FINANCE_EXPENSES", ["6603"], 1),
    ("IS_ASSET_IMPAIRMENT_LOSS", ["6701"], -1),
    ("IS_NON_OPERATING_INCOME", ["6301"], -1),
    ("IS_NON_OPERATING_EXPENSE", ["6711"], 1),
    ("IS_INCOME_TAX_EXPENSE", ["6801"], 1),
]

PROFIT_LOSS_KINDS = {"income", "expense"}


def yuan(cents):
    """整数分转两位小数字符串。"""
    return f"{Decimal(cents) / 100:.2f}"


def cents(text):
    """两位小数字符串转整数分。"""
    return int((Decimal(text) * 100).to_integral_value())


def money_or_none(text):
    return None if text is None else cents(text)


class Failure(Exception):
    pass


def check(cond, message, errors):
    if not cond:
        errors.append(message)


def descendants(accounts, root):
    children = {}
    for acc in accounts:
        children.setdefault(acc.get("parent"), []).append(acc["code"])
    out, stack = [], list(children.get(root, []))
    while stack:
        code = stack.pop()
        out.append(code)
        stack.extend(children.get(code, []))
    return out


def scope_codes(accounts, roots):
    codes = []
    for root in roots:
        if all(a["code"] != root for a in accounts):
            continue
        codes.append(root)
        codes.extend(descendants(accounts, root))
    return codes


def opening_net_map(rows):
    rows = rows or []
    return {row["code"]: row.get("debit_cents", 0) - row.get("credit_cents", 0) for row in rows}


def period_maps(vouchers):
    dr, cr = {}, {}
    for voucher in vouchers:
        for line in voucher["lines"]:
            code = line["account_code"]
            dr[code] = dr.get(code, 0) + line.get("debit_cents", 0)
            cr[code] = cr.get(code, 0) + line.get("credit_cents", 0)
    return dr, cr


def classify(accounts_by_code, voucher):
    codes = {line["account_code"] for line in voucher["lines"]}
    kinds = {accounts_by_code[c]["kind"] for c in codes if c in accounts_by_code}
    has_4103, has_4104 = "4103" in codes, "4104" in codes
    has_pl = bool(kinds & PROFIT_LOSS_KINDS)
    has_other = bool(kinds - PROFIT_LOSS_KINDS - {"equity"}) or bool(
        {c for c in codes if accounts_by_code.get(c, {}).get("kind") == "equity"} - {"4103", "4104"}
    )
    if has_4103 and has_pl and not has_4104 and not has_other:
        return "T1"
    if has_4103 and has_4104 and not has_pl and not has_other:
        return "T2"
    if has_4103:
        return "T3"
    return "T4"


def is_blocked_flags(accounts, closing, period_is):
    is_covered = set()
    for _, roots, _ in IS_MAPPINGS:
        is_covered.update(scope_codes(accounts, roots))
    unmapped_income = []
    for acc in accounts:
        if acc["kind"] in PROFIT_LOSS_KINDS and acc["code"] not in is_covered:
            if period_is.get(acc["code"], 0) != 0:
                unmapped_income.append(acc["code"])
    unmapped_bs = []
    bs_covered = set()
    for _, roots, _, _ in MAPPINGS:
        bs_covered.update(scope_codes(accounts, roots))
    bs_covered.update(("4103", "4104"))
    for acc in accounts:
        if acc["code"] in bs_covered:
            continue
        if acc["kind"] in PROFIT_LOSS_KINDS:
            continue
        if closing.get(acc["code"], 0) != 0:
            unmapped_bs.append(acc["code"])
    overlaps = []
    item_scopes = [(item, set(scope_codes(accounts, roots))) for item, roots, _, _ in MAPPINGS]
    for i, (item_a, scope_a) in enumerate(item_scopes):
        for item_b, scope_b in item_scopes[i + 1:]:
            shared = scope_a & scope_b
            if not shared:
                continue
            if (item_a, item_b) in RECLASS_PAIRS or (item_b, item_a) in RECLASS_PAIRS:
                continue
            overlaps.append((item_a, item_b, sorted(shared)))
    return {
        "income_statement": bool(unmapped_income),
        "balance_sheet": bool(unmapped_bs or overlaps),
        "unmapped_income": unmapped_income,
        "unmapped_bs": unmapped_bs,
        "overlaps": overlaps,
    }


def compute_balance_sheet(accounts, nets):
    """按 K0 映射计算 28 项；nets 为 {code: 借-贷净额}。"""
    items = {}
    for item, roots, sign, condition in MAPPINGS:
        total = 0
        for code in scope_codes(accounts, roots):
            value = nets.get(code)
            if value is None:
                continue
            if condition == "debit_balance":
                total += value if value > 0 else 0
            elif condition == "credit_balance":
                total += value if value < 0 else 0
            else:
                total += value
        items[item] = total * sign
    items["BS_UNDISTRIBUTED_PROFIT"] = -(
        sum(nets.get(c, 0) for c in ("4103", "4104"))
        + sum(nets.get(a["code"], 0) for a in accounts if a["kind"] in PROFIT_LOSS_KINDS)
    )
    items["BS_TOTAL_CURRENT_ASSETS"] = sum(items[i] for i in (
        "BS_CASH", "BS_NOTES_RECEIVABLE", "BS_ACCOUNTS_RECEIVABLE", "BS_PREPAYMENTS",
        "BS_OTHER_RECEIVABLES", "BS_INVENTORY", "BS_OTHER_CURRENT_ASSETS"))
    items["BS_TOTAL_NON_CURRENT_ASSETS"] = items["BS_FIXED_ASSETS"] + items["BS_INTANGIBLE_ASSETS"]
    items["BS_TOTAL_ASSETS"] = items["BS_TOTAL_CURRENT_ASSETS"] + items["BS_TOTAL_NON_CURRENT_ASSETS"]
    items["BS_TOTAL_CURRENT_LIABILITIES"] = sum(items[i] for i in (
        "BS_SHORT_TERM_LOANS", "BS_ACCOUNTS_PAYABLE", "BS_ADVANCES_FROM_CUSTOMERS",
        "BS_EMPLOYEE_BENEFITS_PAYABLE", "BS_TAXES_PAYABLE", "BS_OTHER_PAYABLES"))
    items["BS_TOTAL_NON_CURRENT_LIABILITIES"] = items["BS_LONG_TERM_LOANS"]
    items["BS_TOTAL_LIABILITIES"] = (items["BS_TOTAL_CURRENT_LIABILITIES"]
                                     + items["BS_TOTAL_NON_CURRENT_LIABILITIES"])
    items["BS_TOTAL_EQUITY"] = sum(items[i] for i in (
        "BS_PAID_IN_CAPITAL", "BS_CAPITAL_RESERVE", "BS_SURPLUS_RESERVE", "BS_UNDISTRIBUTED_PROFIT"))
    items["BS_TOTAL_LIABILITIES_AND_EQUITY"] = items["BS_TOTAL_LIABILITIES"] + items["BS_TOTAL_EQUITY"]
    return items


def compute_income_statement(accounts, period_is, has_interest_detail):
    items = {}
    for item, roots, sign in IS_MAPPINGS:
        total = 0
        for code in scope_codes(accounts, roots):
            total += period_is.get(code, 0)
        items[item] = total * sign
    items["IS_INTEREST_EXPENSE"] = 0 if has_interest_detail else None
    items["IS_OPERATING_PROFIT"] = (
        items["IS_OPERATING_REVENUE"] - items["IS_OPERATING_COST"] - items["IS_TAXES_AND_SURCHARGES"]
        - items["IS_SELLING_EXPENSES"] - items["IS_ADMIN_EXPENSES"] - items["IS_FINANCE_EXPENSES"]
        + items["IS_ASSET_IMPAIRMENT_LOSS"])
    items["IS_PROFIT_BEFORE_TAX"] = (items["IS_OPERATING_PROFIT"]
                                     + items["IS_NON_OPERATING_INCOME"] - items["IS_NON_OPERATING_EXPENSE"])
    items["IS_NET_PROFIT"] = items["IS_PROFIT_BEFORE_TAX"] - items["IS_INCOME_TAX_EXPENSE"]
    return items


def compare_report(errors, label, expected_amounts, computed, items, zero_default=True):
    """expected_amounts 为稀疏字典，未列出的金额项按 zero_default 视为 0.00。"""
    for item in items:
        if expected_amounts is None:
            continue
        if item in expected_amounts:
            raw = expected_amounts[item]
        else:
            raw = "0.00" if zero_default and computed.get(item) is not None else None
        want = money_or_none(raw)
        got = computed.get(item)
        if item == "IS_INTEREST_EXPENSE":
            check(want is None and got is None or (want is not None and got is not None and want == got),
                  f"{label}/{item}: 预期 {raw} 实算 {None if got is None else yuan(got)}", errors)
        elif want != got:
            errors.append(f"{label}/{item}: 预期 {raw} 实算 {None if got is None else yuan(got)}")


def audit(case, errors):
    accounts = case["accounts"]
    by_code = {a["code"]: a for a in accounts}
    period = case["company"]["book"]["period"]
    opening = opening_net_map(case.get("opening"))
    year_opening = opening_net_map(case.get("year_opening"))
    vouchers = sorted(case["vouchers"], key=lambda v: (v["date"], v["number"]))

    # 1. 凭证借贷平衡与科目存在性
    for voucher in vouchers:
        dr = sum(line.get("debit_cents", 0) for line in voucher["lines"])
        cr = sum(line.get("credit_cents", 0) for line in voucher["lines"])
        check(dr == cr, f"{voucher['number']}: 借贷不平 {yuan(dr)} / {yuan(cr)}", errors)
        check(not (dr == 0 and cr == 0), f"{voucher['number']}: 全额为零", errors)
        for line in voucher["lines"]:
            check(line["account_code"] in by_code,
                  f"{voucher['number']}: 未知科目 {line['account_code']}", errors)
            check(not (line.get("debit_cents", 0) and line.get("credit_cents", 0)),
                  f"{voucher['number']}: 同一分录同时有借贷金额", errors)
            check(period["start"] <= voucher["date"] <= period["end"],
                  f"{voucher['number']}: 日期 {voucher['date']} 不在期间内", errors)

    dr_map, cr_map = period_maps(vouchers)
    nets = {}
    for acc in accounts:
        code = acc["code"]
        if code not in opening:
            nets[code] = None
            continue
        nets[code] = opening[code] + dr_map.get(code, 0) - cr_map.get(code, 0)

    # 2. 试算平衡
    tb = case["expected"]["trial_balance"]
    check(sum(v for v in opening.values()) == tb["opening_debit_cents"] - tb["opening_credit_cents"],
          "期初借贷合计与预期不符", errors)
    period_dr = sum(dr_map.values())
    period_cr = sum(cr_map.values())
    check(period_dr == tb["period_debit_cents"], f"本期借方合计 {period_dr} ≠ {tb['period_debit_cents']}", errors)
    check(period_cr == tb["period_credit_cents"], f"本期贷方合计 {period_cr} ≠ {tb['period_credit_cents']}", errors)
    close_debit = sum(v for v in nets.values() if v is not None and v > 0)
    close_credit = -sum(v for v in nets.values() if v is not None and v < 0)
    check(close_debit == tb["closing_debit_cents"],
          f"期末借方余额 {close_debit} ≠ {tb['closing_debit_cents']}", errors)
    check(close_credit == tb["closing_credit_cents"],
          f"期末贷方余额 {close_credit} ≠ {tb['closing_credit_cents']}", errors)
    check(period_dr == period_cr, "本期试算不平", errors)
    check(close_debit == close_credit, "期末试算不平", errors)

    # 3. 总账
    ledger = {row["code"]: row for row in case["expected"]["ledger"]}
    check(set(ledger) == {a["code"] for a in accounts}, "总账科目与科目表不一致", errors)
    for acc in accounts:
        code = acc["code"]
        row = ledger.get(code)
        if row is None:
            continue
        got_open = None if nets[code] is None else (
            nets[code] - dr_map.get(code, 0) + cr_map.get(code, 0))
        if row["opening_net_cents"] is not None:
            check(got_open == row["opening_net_cents"],
                  f"{code}: 期初净额 {got_open} ≠ {row['opening_net_cents']}", errors)
        check(dr_map.get(code, 0) == row["period_debit_cents"],
              f"{code}: 本期借方 {dr_map.get(code, 0)} ≠ {row['period_debit_cents']}", errors)
        check(cr_map.get(code, 0) == row["period_credit_cents"],
              f"{code}: 本期贷方 {cr_map.get(code, 0)} ≠ {row['period_credit_cents']}", errors)
        if row["closing_net_cents"] is not None:
            check(nets[code] == row["closing_net_cents"],
                  f"{code}: 期末净额 {nets[code]} ≠ {row['closing_net_cents']}", errors)

    # 4. 年度列可用性与阻断判定
    closing_nets = {c: nets[c] for c in nets if nets[c] is not None}
    t4 = [v for v in vouchers if classify(by_code, v) == "T4"]
    is_period = {}
    for voucher in t4:
        for line in voucher["lines"]:
            code = line["account_code"]
            is_period[code] = (is_period.get(code, 0)
                               + line.get("debit_cents", 0) - line.get("credit_cents", 0))
    flags = is_blocked_flags(accounts, closing_nets, is_period)
    opening_rows_complete = bool(case.get("opening")) and set(opening) == set(by_code)
    if not opening_rows_complete:
        flags["balance_sheet"] = True
        flags["income_statement"] = True
    same_year = period["start"][:4] == period["end"][:4]
    start_jan_first = period["start"][5:] == "01-01"
    opening_complete = (opening_rows_complete
                        and sum(opening.values()) == 0
                        and not flags["overlaps"])
    businesses = case.get("case_businesses") or []
    voucher_dates = {v["date"] for v in vouchers}
    activity_complete = bool(businesses) and all(
        b["status"] == "ready" and b["date"] in voucher_dates for b in businesses)

    avail = case["expected"]["availability"]
    year_reason = None if (same_year and start_jan_first and opening_complete) else (
        "cross_year_period_unsupported" if not same_year
        else "period_not_start_from_january" if not start_jan_first else "opening_incomplete")
    ytd_reason = None if (same_year and start_jan_first and opening_complete and activity_complete) else (
        "cross_year_period_unsupported" if not same_year
        else "period_not_start_from_january" if not start_jan_first
        else "opening_incomplete" if not opening_complete else "annual_activity_incomplete")
    check(avail["year_opening"]["available"] == (year_reason is None),
          f"年初可用性不一致：{avail['year_opening']} vs {year_reason}", errors)
    if year_reason and avail["year_opening"].get("reason") not in (None, year_reason):
        errors.append(f"年初原因码 {avail['year_opening'].get('reason')} ≠ {year_reason}")
    check(avail["ytd"]["available"] == (ytd_reason is None),
          f"累计可用性不一致：{avail['ytd']} vs {ytd_reason}", errors)
    if ytd_reason and avail["ytd"].get("reason") not in (None, ytd_reason):
        errors.append(f"累计原因码 {avail['ytd'].get('reason')} ≠ {ytd_reason}")

    # 5. 资产负债表
    bs = case["expected"]["balance_sheet"]
    computed_bs = compute_balance_sheet(accounts, closing_nets)
    expected_blocking = case["expected"]["blocking"]
    check(flags["balance_sheet"] == expected_blocking["balance_sheet"],
          f"资产负债表阻断判定不一致：实算 {flags['balance_sheet']} 预期 {expected_blocking['balance_sheet']}",
          errors)
    if bs["status"] == "ok" and not flags["balance_sheet"]:
        compare_report(errors, "BS.closing", bs["amounts"]["closing"], computed_bs, BS_ITEMS)
        if avail["year_opening"]["available"]:
            if year_opening:
                computed_yo_nets = {}
                for acc in accounts:
                    code = acc["code"]
                    computed_yo_nets[code] = year_opening.get(code)
                computed_yo = compute_balance_sheet(
                    accounts, {c: v for c, v in computed_yo_nets.items() if v is not None})
                compare_report(errors, "BS.year_opening", bs["amounts"]["year_opening"],
                               computed_yo, BS_ITEMS)
        else:
            check(bs["amounts"]["year_opening"] is None, "年初列不可用但预期给出了金额", errors)
    else:
        check(bs["status"] == "blocked", "实算阻断但预期未标记阻断", errors)
        check(bs["amounts"]["closing"] is None and bs["amounts"]["year_opening"] is None,
              "阻断时资产负债表金额必须为 null", errors)

    # 6. 利润表（只取 T4）
    computed_is = dict(is_period)
    has_interest = any(a.get("parent") == "6603" and "利息" in a["name"] for a in accounts)
    is_items = compute_income_statement(accounts, computed_is, has_interest)
    statement = case["expected"]["income_statement"]
    check(flags["income_statement"] == expected_blocking["income_statement"],
          f"利润表阻断判定不一致：实算 {flags['income_statement']} 预期 {expected_blocking['income_statement']}",
          errors)
    if statement["status"] == "ok" and not flags["income_statement"]:
        compare_report(errors, "IS.period", statement["amounts"]["period"], is_items, IS_ITEMS)
        if avail["ytd"]["available"]:
            compare_report(errors, "IS.ytd", statement["amounts"]["ytd"], is_items, IS_ITEMS)
        else:
            check(statement["amounts"]["ytd"] is None, "累计列不可用但预期给出了金额", errors)
    else:
        check(statement["status"] == "blocked", "实算阻断但预期未标记阻断", errors)
        check(statement["amounts"]["period"] is None and statement["amounts"]["ytd"] is None,
              "阻断时利润表金额必须为 null", errors)

    # 7. V12
    v12 = case["expected"]["v12"]
    start_4103 = (year_opening.get("4103", 0) if avail["year_opening"]["available"] else None)
    opening_4103 = start_4103 if start_4103 is not None else opening.get("4103", 0)
    pl_open = sum(opening.get(a["code"], 0) for a in accounts if a["kind"] in PROFIT_LOSS_KINDS)
    pl_close = sum(closing_nets.get(a["code"], 0) for a in accounts if a["kind"] in PROFIT_LOSS_KINDS)
    transfer = 0
    for voucher in vouchers:
        if classify(by_code, voucher) != "T2":
            continue
        d4103 = sum(l.get("debit_cents", 0) for l in voucher["lines"] if l["account_code"] == "4103")
        d4104 = sum(l.get("debit_cents", 0) for l in voucher["lines"] if l["account_code"] == "4104")
        if d4103:
            transfer += d4103
        if d4104:
            transfer -= d4104
    if v12["applicable"]:
        profit_v12 = (-(closing_nets.get("4103", 0)) + opening_4103 + transfer) + (-(pl_close) + pl_open)
        check(profit_v12 == v12["net_profit_cents"],
              f"V12 净利润 {profit_v12} ≠ {v12['net_profit_cents']}", errors)
        net_profit = is_items["IS_NET_PROFIT"]
        if not flags["income_statement"]:
            check(profit_v12 == net_profit,
                  f"V12 {profit_v12} 与利润表净利润 {net_profit} 差额 {profit_v12 - net_profit} 未归因", errors)

    # 8. key_amounts
    for key, raw in (case["expected"].get("key_amounts") or {}).items():
        if raw is None:
            continue
        want = cents(raw)
        mapping = {
            "net_profit": is_items["IS_NET_PROFIT"],
            "book_net_profit": -sum(closing_nets.get(c, 0) for c in ("4103", "4104"))
                                  + sum(closing_nets.get(a["code"], 0) for a in accounts
                                        if a["kind"] in PROFIT_LOSS_KINDS) * 0,
            "total_assets": computed_bs["BS_TOTAL_ASSETS"],
            "total_liabilities": computed_bs["BS_TOTAL_LIABILITIES"],
            "total_equity": computed_bs["BS_TOTAL_EQUITY"],
            "undistributed_profit": computed_bs["BS_UNDISTRIBUTED_PROFIT"],
            "selling_expenses": is_items["IS_SELLING_EXPENSES"],
            "taxes_and_surcharges": is_items["IS_TAXES_AND_SURCHARGES"],
            "profit_before_tax": is_items["IS_PROFIT_BEFORE_TAX"],
            "operating_revenue": is_items["IS_OPERATING_REVENUE"],
            "operating_cost": is_items["IS_OPERATING_COST"],
            "admin_expenses": is_items["IS_ADMIN_EXPENSES"],
            "accounts_receivable": computed_bs["BS_ACCOUNTS_RECEIVABLE"],
            "fixed_assets": computed_bs["BS_FIXED_ASSETS"],
            "intangible_assets": computed_bs["BS_INTANGIBLE_ASSETS"],
            "ytd_net_profit": is_items["IS_NET_PROFIT"],
        }
        if key == "book_net_profit":
            got = -sum(closing_nets.get(c, 0) for c in ("4103", "4104"))
        else:
            got = mapping.get(key)
        check(got == want, f"key_amounts.{key}: 预期 {raw} 实算 {None if got is None else yuan(got)}", errors)

    # 9. 变体
    for variant in case.get("variants") or []:
        excluded = set(variant["voucher_selection"].get("exclude_types", []))
        selected = [v for v in vouchers if v["type"] not in excluded]
        v_dr, v_cr = period_maps(selected)
        v_nets = {}
        for acc in accounts:
            code = acc["code"]
            if code not in opening:
                continue
            v_nets[code] = opening[code] + v_dr.get(code, 0) - v_cr.get(code, 0)
        v_bs = compute_balance_sheet(accounts, v_nets)
        v_t4 = {}
        for voucher in [v for v in selected if classify(by_code, v) == "T4"]:
            for line in voucher["lines"]:
                code = line["account_code"]
                v_t4[code] = v_t4.get(code, 0) + line.get("debit_cents", 0) - line.get("credit_cents", 0)
        v_is = compute_income_statement(accounts, v_t4, has_interest)
        over = variant["expected_overrides"]
        if "ledger_4103_closing_net_cents" in over:
            check(v_nets.get("4103", 0) == over["ledger_4103_closing_net_cents"],
                  f"{variant['id']}: 4103 期末净额 {v_nets.get('4103', 0)} ≠ {over['ledger_4103_closing_net_cents']}",
                  errors)
        if "undistributed_profit_cents" in over:
            check(v_bs["BS_UNDISTRIBUTED_PROFIT"] == over["undistributed_profit_cents"],
                  f"{variant['id']}: 未分配 {v_bs['BS_UNDISTRIBUTED_PROFIT']}", errors)
        if "net_profit_cents" in over:
            check(v_is["IS_NET_PROFIT"] == over["net_profit_cents"],
                  f"{variant['id']}: 净利润 {v_is['IS_NET_PROFIT']}", errors)
        if "total_assets_cents" in over:
            check(v_bs["BS_TOTAL_ASSETS"] == over["total_assets_cents"],
                  f"{variant['id']}: 资产合计 {v_bs['BS_TOTAL_ASSETS']}", errors)

    return {
        "case_id": case["case_id"],
        "vouchers": len(vouchers),
        "lines": sum(len(v["lines"]) for v in vouchers),
        "period_debit_cents": period_dr,
        "balanced": period_dr == period_cr and close_debit == close_credit,
        "bs_blocked": flags["balance_sheet"],
        "is_blocked": flags["income_statement"],
        "net_profit": is_items["IS_NET_PROFIT"],
        "total_assets": computed_bs["BS_TOTAL_ASSETS"],
        "ytd_available": avail["ytd"]["available"],
    }


def iter_cases(paths):
    for base in paths:
        if base.is_file():
            yield base
            continue
        for path in sorted(base.glob("*.json")):
            yield path


def main(argv=None):
    parser = argparse.ArgumentParser(description="K0 报表账例独立算术复核")
    parser.add_argument("--case", help="只校验指定账例编号")
    args = parser.parse_args(argv)

    paths = [ROOT / "golden", ROOT / "synthetic"]
    total_errors = 0
    rows = []
    for path in iter_cases(paths):
        case = json.loads(path.read_text(encoding="utf-8"))
        if args.case and case["case_id"] != args.case:
            continue
        errors = []
        try:
            summary = audit(case, errors)
        except Failure as exc:  # pragma: no cover
            errors.append(str(exc))
            summary = {"case_id": case["case_id"]}
        rows.append((path.name, summary, errors))
        total_errors += len(errors)

    for name, summary, errors in rows:
        status = "PASS" if not errors else "FAIL"
        print(f"[{status}] {summary['case_id']} {name} 凭证 {summary.get('vouchers', '-')} "
              f"净利润 {None if summary.get('net_profit') is None else yuan(summary['net_profit'])} "
              f"资产 {None if summary.get('total_assets') is None else yuan(summary['total_assets'])} "
              f"累计列 {'可用' if summary.get('ytd_available') else '降级'} "
              f"阻断 BS={summary.get('bs_blocked')} IS={summary.get('is_blocked')}")
        for message in errors:
            print(f"    - {message}")

    print(f"\n合计账例 {len(rows)}，问题 {total_errors} 条。")
    return 1 if total_errors else 0


if __name__ == "__main__":
    sys.exit(main())
