"""Load and validate the versioned K0 template before it is used."""

import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import MappingProxyType

from ..case_design import ACCOUNT_CODE_PATTERN
from .state_version import canonical_digest

TEMPLATE_PATH = Path(__file__).resolve().parents[1] / "templates" / "reports" / "k0_v1_2.json"
REPORT_ITEMS = {
    "balance_sheet": tuple("""
        BS_CASH BS_NOTES_RECEIVABLE BS_ACCOUNTS_RECEIVABLE BS_PREPAYMENTS
        BS_OTHER_RECEIVABLES BS_INVENTORY BS_OTHER_CURRENT_ASSETS BS_TOTAL_CURRENT_ASSETS
        BS_FIXED_ASSETS BS_INTANGIBLE_ASSETS BS_TOTAL_NON_CURRENT_ASSETS BS_TOTAL_ASSETS
        BS_SHORT_TERM_LOANS BS_ACCOUNTS_PAYABLE BS_ADVANCES_FROM_CUSTOMERS
        BS_EMPLOYEE_BENEFITS_PAYABLE BS_TAXES_PAYABLE BS_OTHER_PAYABLES
        BS_TOTAL_CURRENT_LIABILITIES BS_LONG_TERM_LOANS BS_TOTAL_NON_CURRENT_LIABILITIES
        BS_TOTAL_LIABILITIES BS_PAID_IN_CAPITAL BS_CAPITAL_RESERVE BS_SURPLUS_RESERVE
        BS_UNDISTRIBUTED_PROFIT BS_TOTAL_EQUITY BS_TOTAL_LIABILITIES_AND_EQUITY
    """.split()),
    "income_statement": tuple("""
        IS_OPERATING_REVENUE IS_OPERATING_COST IS_TAXES_AND_SURCHARGES IS_SELLING_EXPENSES
        IS_ADMIN_EXPENSES IS_FINANCE_EXPENSES IS_INTEREST_EXPENSE IS_ASSET_IMPAIRMENT_LOSS
        IS_OPERATING_PROFIT IS_NON_OPERATING_INCOME IS_NON_OPERATING_EXPENSE
        IS_PROFIT_BEFORE_TAX IS_INCOME_TAX_EXPENSE IS_NET_PROFIT
    """.split()),
}
COLUMN_KEYS = {"balance_sheet": ("closing", "year_opening"), "income_statement": ("period", "ytd")}
FORMULA_ITEMS = {
    "balance_sheet": tuple(REPORT_ITEMS["balance_sheet"][i] for i in (7, 10, 11, 18, 20, 21, 26, 27)),
    "income_statement": tuple(REPORT_ITEMS["income_statement"][i] for i in (8, 11, 13)),
}
SUBSETS = {"IS_INTEREST_EXPENSE": "IS_FINANCE_EXPENSES"}
RECLASS_SIDES = {"debit_balance": 1, "credit_balance": -1}


class ReportTemplateError(ValueError):
    code = "report_template_invalid"


@dataclass(frozen=True)
class ReportTemplate:
    meta: MappingProxyType
    columns: MappingProxyType
    items: MappingProxyType
    mappings: tuple
    calculations: tuple
    options: MappingProxyType
    digest: str


def _require(condition, detail):
    if not condition:
        raise ReportTemplateError(f"K0 模板无效：{detail}")


def _freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(part) for key, part in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(part) for part in value)
    return value


def _account_code(value):
    return isinstance(value, str) and re.fullmatch(ACCOUNT_CODE_PATTERN, value) is not None


def _validate_items(data):
    items = {}
    for report, expected in REPORT_ITEMS.items():
        rows = data["items"][report]
        _require(tuple(row["id"] for row in rows) == expected, f"{report} 项目标识或顺序错误。")
        columns = data["columns"][report]
        _require(tuple(col["key"] for col in columns) == COLUMN_KEYS[report], f"{report} 列定义错误。")
        _require(all(isinstance(col["label"], str) and col["label"].strip() for col in columns),
                 f"{report} 列名缺失。")
        for row in rows:
            item = row["id"]
            is_formula = item in FORMULA_ITEMS[report]
            _require(isinstance(row["label"], str) and row["label"].strip(), f"{item} 缺少名称。")
            if report == "balance_sheet":
                _require(type(row["level"]) is int and row["level"] == 1, f"{item} 层级错误。")
                _require(row["section"] in {"assets", "liabilities", "equity"}, f"{item} 分区错误。")
            valid_types = {"subtotal", "total"} if is_formula else {"detail"}
            if item in SUBSETS:
                valid_types = {"memo"}
            _require(row["type"] in valid_types, f"{item} 类型错误。")
            items[item] = report
    return items


def _validate_formulas(rows, items):
    expected = FORMULA_ITEMS["balance_sheet"] + FORMULA_ITEMS["income_statement"]
    _require(tuple(row["item"] for row in rows) == expected, "合计项目公式缺失、重复或顺序错误。")
    for index, row in enumerate(rows):
        item = row["item"]
        report = items[item]
        number = index + 1 if report == "balance_sheet" else index - len(FORMULA_ITEMS["balance_sheet"]) + 1
        prefix = item.split("_", 1)[0]
        _require(row["id"] == f"F-{prefix}-{number:02}", f"{item} 的公式编号错误。")
        earlier = REPORT_ITEMS[report][:REPORT_ITEMS[report].index(item)]
        references = [term["item"] for term in row["terms"]]
        _require(references and len(references) == len(set(references))
                 and all(ref in earlier and ref not in SUBSETS for ref in references),
                 f"{item} 引用了不存在、重复或不在计算范围内的项目。")
        _require(all(type(term["sign"]) is int and term["sign"] in (-1, 1) for term in row["terms"]),
                 f"{item} 的公式符号错误。")


def _validate_mappings(rows, items):
    formula_items = set().union(*FORMULA_ITEMS.values())
    targets = set()
    reclasses = {}
    for row in rows:
        item = row["item"]
        _require(item in items and item not in formula_items, f"{item} 不能单独映射科目。")
        targets.add(item)
        codes = row["accounts"]
        kind, descendant = row.get("kind"), row.get("descendant")
        _require(isinstance(codes, list) and all(_account_code(code) for code in codes)
                 and len({code.upper() for code in codes}) == len(codes), f"{item} 的科目编码无效或重复。")
        _require(codes or kind or descendant, f"{item} 未声明取数范围。")
        _require(type(row["aggregate"]) is bool, f"{item} 未声明 direct 或 aggregate。")
        _require(kind is None or (kind == "profit_loss" and item == "BS_UNDISTRIBUTED_PROFIT"
                                  and row["aggregate"]), f"{item} 的科目类别选择无效。")
        if descendant is not None:
            _require(item in SUBSETS and not codes and not kind and not row["aggregate"]
                     and _account_code(descendant["parent"]) and isinstance(descendant["name"], str)
                     and descendant["name"].strip(), f"{item} 的明细选择无效。")
        _require(type(row["sign"]) is int and row["sign"] in (-1, 1), f"{item} 的取数符号无效。")
        expected_source = "closing" if items[item] == "balance_sheet" else "period_net"
        _require(row["source"] == expected_source, f"{item} 的取数来源无效。")
        condition = row["condition"]
        _require(condition in {"always", "interest_detail", "impairment_enabled", *RECLASS_SIDES},
                 f"{item} 的取数条件无效。")
        _require((condition == "interest_detail") == (item in SUBSETS and descendant is not None),
                 f"{item} 的其中项取数条件无效。")
        _require((condition == "impairment_enabled") == (item == "IS_ASSET_IMPAIRMENT_LOSS"),
                 f"{item} 的减值开关无效。")
        if condition in RECLASS_SIDES:
            _require(row["reclass"] and expected_source == "closing" and not kind and not descendant
                     and row["sign"] == RECLASS_SIDES[condition] and row["contra"] is None,
                     f"{item} 的重分类分支无效。")
            reclasses.setdefault(row["reclass"], []).append(row)
        else:
            _require(row["reclass"] is None, f"{item} 的重分类无方向分支。")
        contra = row["contra"]
        if contra is not None:
            _require(expected_source == "closing" and condition == "always"
                     and contra["base"] != contra["offset"]
                     and {contra["base"], contra["offset"]} <= set(codes), f"{item} 的备抵引用无效。")
    for group, branches in reclasses.items():
        _require(len(branches) == 2, f"重分类 {group} 必须配对。")
        first, second = branches
        _require({first["condition"], second["condition"]} == set(RECLASS_SIDES)
                 and first["item"] != second["item"] and set(first["accounts"]) == set(second["accounts"])
                 and first["aggregate"] == second["aggregate"], f"重分类 {group} 的借贷范围不一致。")
    _require(targets == items.keys() - formula_items, "存在未配置科目映射的明细项目。")
    for target, count in Counter(row["item"] for row in rows).items():
        _require(count == 1, f"{target} 的映射行重复。")


def parse_template(data):
    """Validate decoded JSON and return a recursively read-only template."""
    try:
        sections = {"meta", "columns", "items", "mappings", "calculations", "options"}
        _require(isinstance(data, dict) and data.keys() == sections, "缺少必需结构或存在未知段。")
        meta = data["meta"]
        _require((meta["template_id"], meta["version"]) == ("K0", "1.2.0"), "模板标识或版本错误。")
        date.fromisoformat(meta["effective_from"])
        _require(data["columns"].keys() == COLUMN_KEYS.keys() and data["items"].keys() == REPORT_ITEMS.keys(),
                 "报表范围错误。")
        options = data["options"]
        _require(options["exceptions"]["income_statement_subsets"] == SUBSETS, "其中项声明无效。")
        _require(options["switches"] == {"bad_debt_allowance": False, "inventory_write_down": False},
                 "K0 开关无效。")
        _require(all(_account_code(code) for code in options["unsupported_accounts"]), "不支持科目清单无效。")
        items = _validate_items(data)
        _validate_formulas(data["calculations"], items)
        _validate_mappings(data["mappings"], items)
        return ReportTemplate(**_freeze(data), digest=canonical_digest(data))
    except ReportTemplateError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise ReportTemplateError(f"K0 模板字段无效：{exc}") from exc


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, f"JSON 字段重复：{key}。")
        result[key] = value
    return result


def load_template(path=TEMPLATE_PATH):
    """Load the shipped resource on demand, with a controlled configuration error."""
    try:
        with Path(path).open(encoding="utf-8") as resource:
            data = json.load(resource, object_pairs_hook=_unique_keys)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ReportTemplateError(f"无法读取 K0 模板：{exc}") from exc
    return parse_template(data)
