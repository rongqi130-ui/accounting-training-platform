"""Grade submitted K0 cells against the student's validated ledger."""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError

from .reports.report_service import BALANCE, INCOME

CENT = Decimal("0.01")
REPORTS = {BALANCE: "资产负债表", INCOME: "利润表"}
PRIMARY = {BALANCE: "closing", INCOME: "period"}
DIMENSIONS = {
    "structure": "结构完整性", "accuracy": "取数准确性", "reconciliation": "勾稽平衡",
    "sign": "方向与符号", "netting": "重分类与净额",
}
NET_ITEMS = {
    "BS_ACCOUNTS_RECEIVABLE", "BS_PREPAYMENTS", "BS_ACCOUNTS_PAYABLE", "BS_ADVANCES_FROM_CUSTOMERS",
    "BS_FIXED_ASSETS", "BS_INTANGIBLE_ASSETS", "BS_UNDISTRIBUTED_PROFIT", "IS_ASSET_IMPAIRMENT_LOSS",
}
OPTIONAL_INTEREST = {"interest_detail_missing", "interest_no_business_activity"}
STUDENT_BLOCKS = {
    "C05", "C06a", "C09", "C13", "C14a", "C14b", "C15", "C21a", "C21b", "C21c",
}


def rounded(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def report_blockers(report):
    return [row for row in report["checks"] if row["severity"] in ("block_report", "block_item", "ungradeable")
            or (row["severity"] == "degrade_item" and row.get("reason") not in OPTIONAL_INTEREST)]


def grading_columns(kind, standard, actual):
    available = {column["key"] for column in actual["columns"] if column["available"]}
    return [column for column in standard["columns"] if column["available"]
            and (column["key"] == PRIMARY[kind] or column["key"] in available)]


def validate_weights(weights):
    if (not isinstance(weights, dict) or weights.keys() != DIMENSIONS.keys() or any(type(value) is not int or value < 0 for value in weights.values())
            or sum(weights.values()) != 100):
        raise ValidationError("报表评分维度权重无效。")


def grade_reports(standard, actual, submitted, weights):
    points = defaultdict(list)
    omitted, reasons = [], []
    for kind in REPORTS:
        reference, own = standard[kind], actual[kind]
        columns = grading_columns(kind, reference, own)
        omitted.extend(f'{REPORTS[kind]} · {column["label"]}' for column in reference["columns"]
                       if column not in columns)
        own_items = {row["id"]: row for row in own["items"]}
        blocked = report_blockers(own)
        reasons.extend({**row, "owner": "student"} for row in blocked)
        for column in columns:
            key = column["key"]
            for row in reference["items"]:
                item = row["id"]
                target = own_items[item]["amounts"][key]
                if target is None and row["amounts"][key] is None:
                    continue
                if target is None and not blocked:
                    omitted.append(f'{REPORTS[kind]} · {column["label"]} · {row["label"]}')
                    continue
                amount = submitted.get(f"{item}.{key}")
                expected = Decimal(target) if target is not None else None
                value = Decimal(amount) if amount is not None else None
                present = value is not None
                exact = present and value == expected
                checks = {"structure": present, "accuracy": exact, "sign": (
                    present and expected is not None and ((value > 0) - (value < 0))
                    == ((expected > 0) - (expected < 0))
                )}
                if row["type"] in ("subtotal", "total"):
                    checks["reconciliation"] = exact
                if item in NET_ITEMS:
                    checks["netting"] = exact
                for dimension, passed in checks.items():
                    points[dimension].append(passed)
                if not all(checks.values()):
                    failure = ("该项目因学生账务处理无法可靠取数。" if expected is None
                               else "缺少金额。" if not present else "与本人账套的应有金额不一致。")
                    reasons.append({"owner": "student", "code": "report_cell", "message": failure,
                                    "report": REPORTS[kind], "column": column["label"], "item": row["label"],
                                    "expected": target, "actual": amount,
                                    "dimensions": [DIMENSIONS[name] for name, passed in checks.items() if not passed]})
    applicable = sum(weights[key] for key in points)
    if not applicable:
        raise ValueError("没有可使用的报表评分点")
    dimensions = [
        {"label": DIMENSIONS[key], "passed": sum(values), "total": len(values),
         "weight": rounded(Decimal(weights[key] * 100) / applicable)}
        for key, values in points.items()
    ]
    earned = sum(Decimal(weights[key] * sum(values)) / len(values) for key, values in points.items())
    return rounded(100 * earned / applicable), {"dimensions": dimensions, "reasons": reasons, "omitted": omitted}
