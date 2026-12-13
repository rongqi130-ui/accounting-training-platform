#!/usr/bin/env python
"""K0 报表账例完整性校验工具（3B-3T-01）。

检查范围：账例身份与编号、科目树、期初、凭证、预期结果结构、阻断与降级一致性，
并维护 SHA-256 文件清单。

用法：
    python tests/fixtures/reports/tools/validate.py                # 结构校验 + 比对清单
    python tests/fixtures/reports/tools/validate.py --write-manifest
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

OFFICIAL_IDS = ["K0-G01", "K0-G03", "K0-G04", "K0-G05", "K0-G06", "K0-G07", "K0-G08"]
SYNTHETIC_IDS = [f"K0-S{index:02d}" for index in range(1, 13)]
GOLDEN_VOUCHER_TOTAL = 52

KINDS = {"asset", "liability", "equity", "cost", "income", "expense"}
SIDES = {"debit", "credit"}
SEVERITIES = {"block_report", "block_item", "degrade_column", "warn", "info", "ungradeable"}
OWNERS = {"student", "teacher", "system"}
REASONS = {
    "cross_year_period_unsupported",
    "period_not_start_from_january",
    "opening_incomplete",
    "annual_activity_incomplete",
}
AMOUNT_RE = re.compile(r"^-?\d+\.\d{2}$")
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


def error(errors, message):
    errors.append(message)


def check_amount_map(errors, label, amounts, items):
    if amounts is None:
        return
    for item, value in amounts.items():
        if item not in items:
            error(errors, f"{label}: 未知报表项目 {item}")
            continue
        if value is None:
            if item != "IS_INTEREST_EXPENSE":
                error(errors, f"{label}/{item}: null 只允许出现在其中项")
            continue
        if not isinstance(value, str) or not AMOUNT_RE.match(value):
            error(errors, f"{label}/{item}: 金额格式非法 {value!r}")
        if value == "-0.00":
            error(errors, f"{label}/{item}: 不得出现 -0.00")


def validate_case(path, case, errors):
    case_id = case.get("case_id")
    if case.get("schema") != "k0.report-case/1.0":
        error(errors, "schema 必须为 k0.report-case/1.0")
    if path.stem != case_id:
        error(errors, f"文件名 {path.stem} 与 case_id {case_id} 不一致")
    if case.get("kind") not in {"official_golden", "synthetic"}:
        error(errors, "kind 非法")
    if not case.get("title") or not case.get("k0_scope_note"):
        error(errors, "缺少 title 或 k0_scope_note")
    source = case.get("source") or {}
    if not source.get("document"):
        error(errors, "缺少 source.document")
    if case["kind"] == "official_golden":
        if not source.get("errata"):
            error(errors, "正式账例缺少 source.errata")
        if not source.get("rule_refs"):
            error(errors, "正式账例缺少 source.rule_refs")
        if not case.get("discrepancies") and not isinstance(case.get("discrepancies"), list):
            error(errors, "正式账例必须给出 discrepancies 字段（可为空数组）")
    if case.get("amount_unit") != "cent" or case.get("currency") != "CNY":
        error(errors, "currency/amount_unit 必须为 CNY/cent")

    period = (case.get("company") or {}).get("book", {}).get("period") or {}
    start, end = period.get("start"), period.get("end")
    if not (isinstance(start, str) and isinstance(end, str) and start <= end):
        error(errors, "账套期间非法")
        return

    accounts = case.get("accounts") or []
    if not accounts:
        error(errors, "科目表为空")
    codes = [a["code"] for a in accounts]
    if len(set(codes)) != len(codes):
        error(errors, "科目编码重复")
    by_code = {a["code"]: a for a in accounts}
    for acc in accounts:
        if not re.match(r"^\d{4,7}$", acc["code"]):
            error(errors, f"科目编码格式异常 {acc['code']}")
        if not acc.get("name"):
            error(errors, f"{acc['code']} 缺少名称")
        if acc.get("kind") not in KINDS:
            error(errors, f"{acc['code']} kind 非法")
        if acc.get("normal_side") not in SIDES:
            error(errors, f"{acc['code']} normal_side 非法")
        if not isinstance(acc.get("postable"), bool):
            error(errors, f"{acc['code']} postable 必须为布尔")
        parent = acc.get("parent")
        if parent is not None:
            if parent not in by_code:
                error(errors, f"{acc['code']} 的父级 {parent} 不存在")
            else:
                seen, cursor = {acc["code"]}, parent
                while cursor is not None:
                    if cursor in seen:
                        error(errors, f"{acc['code']} 存在父子环")
                        break
                    seen.add(cursor)
                    cursor = by_code[cursor].get("parent")

    opening = case.get("opening")
    if not isinstance(opening, list):
        error(errors, "opening 必须为数组")
    else:
        seen = set()
        debit = credit = 0
        for row in opening:
            code = row.get("code")
            if code in seen:
                error(errors, f"期初科目重复 {code}")
            seen.add(code)
            if code not in by_code:
                error(errors, f"期初科目 {code} 不在科目表")
            dr, cr = row.get("debit_cents", 0), row.get("credit_cents", 0)
            if not (isinstance(dr, int) and isinstance(cr, int)):
                error(errors, f"期初 {code} 金额必须为整数分")
            if dr < 0 or cr < 0:
                error(errors, f"期初 {code} 不得为负")
            if dr and cr:
                error(errors, f"期初 {code} 同时有借贷金额")
            debit += dr
            credit += cr
        if debit != credit:
            error(errors, f"期初不平 {debit} / {credit}")

    year_opening = case.get("year_opening")
    if year_opening is not None:
        yo_debit = sum(r.get("debit_cents", 0) for r in year_opening)
        yo_credit = sum(r.get("credit_cents", 0) for r in year_opening)
        if yo_debit != yo_credit:
            error(errors, "年初余额不平")
        for row in year_opening:
            if row.get("code") not in by_code:
                error(errors, f"年初科目 {row.get('code')} 不在科目表")

    businesses = case.get("case_businesses")
    if not isinstance(businesses, list):
        error(errors, "case_businesses 必须为数组")
        businesses = []
    if len({b["id"] for b in businesses}) != len(businesses):
        error(errors, "case_businesses 编号重复")
    for business in businesses:
        if business.get("status") not in {"ready", "draft"}:
            error(errors, f"业务 {business.get('id')} status 非法")
        if not (isinstance(business.get("date"), str) and start <= business["date"] <= end):
            error(errors, f"业务 {business.get('id')} 日期不在期间内")

    vouchers = case.get("vouchers") or []
    numbers = [v["number"] for v in vouchers]
    if len(set(numbers)) != len(numbers):
        error(errors, "凭证号重复")
    for voucher in vouchers:
        label = voucher.get("number")
        if not voucher.get("memo"):
            error(errors, f"{label} 缺少摘要")
        if voucher.get("type") not in {"business", "closing"}:
            error(errors, f"{label} type 非法")
        if not (isinstance(voucher.get("date"), str) and start <= voucher["date"] <= end):
            error(errors, f"{label} 日期不在期间内")
        lines = voucher.get("lines") or []
        if not lines:
            error(errors, f"{label} 无分录")
        positions = [line.get("position") for line in lines]
        if positions != list(range(1, len(lines) + 1)):
            error(errors, f"{label} position 必须从 1 连续")
        dr = cr = 0
        for line in lines:
            if line.get("account_code") not in by_code:
                error(errors, f"{label} 科目 {line.get('account_code')} 不存在")
            d, c = line.get("debit_cents", 0), line.get("credit_cents", 0)
            if not (isinstance(d, int) and isinstance(c, int)):
                error(errors, f"{label} 金额必须为整数分")
            if d < 0 or c < 0:
                error(errors, f"{label} 金额不得为负")
            if bool(d) == bool(c):
                error(errors, f"{label} 每条分录必须且只能一方有金额")
            dr += d
            cr += c
        if dr != cr:
            error(errors, f"{label} 借贷不平")
        if dr == 0:
            error(errors, f"{label} 金额全为零")

    expected = case.get("expected") or {}
    trial = expected.get("trial_balance") or {}
    for key in ("opening_debit_cents", "opening_credit_cents", "period_debit_cents",
                "period_credit_cents", "closing_debit_cents", "closing_credit_cents"):
        if not isinstance(trial.get(key), int):
            error(errors, f"trial_balance.{key} 缺失或非整数")
    if trial.get("period_debit_cents") != trial.get("period_credit_cents"):
        error(errors, "预期本期借贷合计不相等")

    ledger = expected.get("ledger") or []
    if {row["code"] for row in ledger} != set(codes):
        error(errors, "预期总账未覆盖全部科目")
    for row in ledger:
        for key in ("opening_net_cents", "period_debit_cents", "period_credit_cents",
                    "closing_net_cents"):
            value = row.get(key)
            if value is not None and not isinstance(value, int):
                error(errors, f"{row['code']}.{key} 必须为整数分或 null")

    availability = expected.get("availability") or {}
    for column in ("year_opening", "ytd"):
        block = availability.get(column) or {}
        if not isinstance(block.get("available"), bool):
            error(errors, f"availability.{column}.available 必须为布尔")
        if block.get("available"):
            if block.get("reason") is not None:
                error(errors, f"availability.{column} 可用时 reason 必须为 null")
        elif block.get("reason") not in REASONS:
            error(errors, f"availability.{column}.reason 非法")

    bs = expected.get("balance_sheet") or {}
    if bs.get("status") not in {"ok", "blocked"}:
        error(errors, "balance_sheet.status 非法")
    if bs.get("zero_default") is not True:
        error(errors, "balance_sheet.zero_default 必须为 true")
    check_amount_map(errors, "BS.closing", (bs.get("amounts") or {}).get("closing"), BS_ITEMS)
    check_amount_map(errors, "BS.year_opening", (bs.get("amounts") or {}).get("year_opening"), BS_ITEMS)
    if bs.get("status") == "blocked":
        for column in ("closing", "year_opening"):
            if (bs.get("amounts") or {}).get(column) is not None:
                error(errors, f"资产负债表阻断时 {column} 必须为 null")
    if not availability.get("year_opening", {}).get("available"):
        if (bs.get("amounts") or {}).get("year_opening") is not None:
            error(errors, "年初列不可用却给出金额")

    statement = expected.get("income_statement") or {}
    if statement.get("status") not in {"ok", "blocked"}:
        error(errors, "income_statement.status 非法")
    check_amount_map(errors, "IS.period", (statement.get("amounts") or {}).get("period"), IS_ITEMS)
    check_amount_map(errors, "IS.ytd", (statement.get("amounts") or {}).get("ytd"), IS_ITEMS)
    if statement.get("status") == "blocked":
        for column in ("period", "ytd"):
            if (statement.get("amounts") or {}).get(column) is not None:
                error(errors, f"利润表阻断时 {column} 必须为 null")
    if not availability.get("ytd", {}).get("available"):
        if (statement.get("amounts") or {}).get("ytd") is not None:
            error(errors, "累计列不可用却给出金额")

    blocking = expected.get("blocking") or {}
    if blocking.get("balance_sheet") != (bs.get("status") == "blocked"):
        error(errors, "blocking.balance_sheet 与 balance_sheet.status 不一致")
    if blocking.get("income_statement") != (statement.get("status") == "blocked"):
        error(errors, "blocking.income_statement 与 income_statement.status 不一致")
    if (blocking.get("balance_sheet") or blocking.get("income_statement")) and not blocking.get("scope"):
        error(errors, "存在阻断时必须填写 blocking.scope")

    v12 = expected.get("v12") or {}
    if not isinstance(v12.get("applicable"), bool):
        error(errors, "v12.applicable 必须为布尔")
    if v12.get("applicable") and not isinstance(v12.get("net_profit_cents"), int):
        error(errors, "v12 适用时必须给出 net_profit_cents")

    checks = expected.get("checks") or []
    if not isinstance(checks, list):
        error(errors, "checks 必须为数组")
    for check in checks:
        if check.get("severity") not in SEVERITIES:
            error(errors, f"checks.{check.get('code')} severity 非法")
        if check.get("owner") not in OWNERS:
            error(errors, f"checks.{check.get('code')} owner 非法")
        if not check.get("message"):
            error(errors, f"checks.{check.get('code')} 缺少 message")
    if blocking.get("balance_sheet") and not any(
            c.get("severity") in {"block_report", "ungradeable"} for c in checks):
        error(errors, "资产负债表阻断但缺少阻断级诊断")

    key_amounts = expected.get("key_amounts") or {}
    for key, value in key_amounts.items():
        if value is not None and (not isinstance(value, str) or not AMOUNT_RE.match(value)):
            error(errors, f"key_amounts.{key} 金额格式非法")

    for variant in case.get("variants") or []:
        if not variant.get("id") or not variant.get("voucher_selection"):
            error(errors, "variant 缺少 id 或 voucher_selection")

    discrepancies = case.get("discrepancies")
    if discrepancies is not None:
        ids = [d.get("id") for d in discrepancies]
        if len(set(ids)) != len(ids):
            error(errors, "discrepancies 编号重复")
        for item in discrepancies:
            if not item.get("description") or not item.get("resolution"):
                error(errors, f"{item.get('id')} 缺少 description 或 resolution")


def sha256(path):
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def manifest_entries():
    files = [ROOT / "SCHEMA.md", ROOT / "expected-summary.md"]
    for folder in ("golden", "synthetic", "tools"):
        files.extend(sorted((ROOT / folder).glob("*.py" if folder == "tools" else "*.json")))
    return files


def write_manifest():
    lines = [f"{sha256(path)}  {path.relative_to(ROOT).as_posix()}"
             for path in manifest_entries()]
    (ROOT / "manifest.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(lines)


def check_manifest(errors):
    path = ROOT / "manifest.sha256"
    if not path.exists():
        error(errors, "缺少 manifest.sha256（运行 --write-manifest 生成）")
        return
    recorded = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, name = line.split("  ", 1)
        recorded[name] = digest
    for file_path in manifest_entries():
        name = file_path.relative_to(ROOT).as_posix()
        if name not in recorded:
            error(errors, f"清单缺少 {name}")
        elif recorded[name] != sha256(file_path):
            error(errors, f"清单校验失败 {name}")
    for name in recorded:
        if not (ROOT / name).exists():
            error(errors, f"清单中的文件不存在 {name}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="K0 报表账例完整性校验")
    parser.add_argument("--write-manifest", action="store_true", help="重新生成 SHA-256 清单")
    args = parser.parse_args(argv)

    errors = []
    cases = {}
    for path in sorted((ROOT / "golden").glob("*.json")) + sorted((ROOT / "synthetic").glob("*.json")):
        case = json.loads(path.read_text(encoding="utf-8"))
        cases[path.stem] = case
        validate_case(path, case, errors)

    official = [cid for cid, case in cases.items() if case.get("kind") == "official_golden"]
    synthetic = [cid for cid, case in cases.items() if case.get("kind") == "synthetic"]
    if sorted(official) != OFFICIAL_IDS:
        error(errors, f"正式账例集合不符：{sorted(official)}")
    if sorted(synthetic) != SYNTHETIC_IDS:
        error(errors, f"合成账例集合不符：{sorted(synthetic)}")
    if "K0-G02" in cases:
        error(errors, "账例二属于 K1 参考，不得纳入 K0")

    golden_vouchers = sum(len(cases[cid]["vouchers"]) for cid in official if cid in cases)
    if golden_vouchers != GOLDEN_VOUCHER_TOTAL:
        error(errors, f"七套正式账例凭证数 {golden_vouchers} ≠ {GOLDEN_VOUCHER_TOTAL}")

    if args.write_manifest:
        count = write_manifest()
        print(f"已写入 manifest.sha256，共 {count} 个文件。")
    else:
        check_manifest(errors)

    for cid in OFFICIAL_IDS + SYNTHETIC_IDS:
        case = cases.get(cid)
        if not case:
            continue
        lines = sum(len(v["lines"]) for v in case["vouchers"])
        print(f"{cid}: 科目 {len(case['accounts'])}，期初行 {len(case['opening'])}，"
              f"凭证 {len(case['vouchers'])}，分录 {lines}，"
              f"BS {case['expected']['balance_sheet']['status']}，"
              f"IS {case['expected']['income_statement']['status']}")
    print(f"\n正式账例 {len(official)} 套、凭证 {golden_vouchers} 张；合成账例 {len(synthetic)} 套。")

    if errors:
        print(f"\n问题 {len(errors)} 条：")
        for message in errors:
            print(f"  - {message}")
        return 1
    print("\n结构与清单校验全部通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
