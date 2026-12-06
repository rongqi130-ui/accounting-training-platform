from decimal import Decimal

from basic_accounting.case_a01 import ACCOUNTS, SOURCES, build_reports

REFERENCE = {
    "A01-01": ("6602", "1002", Decimal("600.00")),
    "A01-02": ("1002", "6001", Decimal("2000.00")),
    "A01-03": ("1001", "1002", Decimal("500.00")),
}


def grade_a01(vouchers, opening):
    reference_vouchers = {
        code: {"debit_account": debit, "credit_account": credit, "debit_amount": amount, "memo": ""}
        for code, (debit, credit, amount) in REFERENCE.items()
    }
    expected = build_reports(reference_vouchers, opening)
    actual = build_reports(vouchers, opening)

    memo_points = 0
    entry_points = 0
    entries = []
    for source in SOURCES:
        debit, credit, amount = REFERENCE[source.code]
        voucher = vouchers[source.code]
        points = 5 * sum((
            voucher["debit_account"] == debit, voucher["credit_account"] == credit,
            Decimal(voucher["debit_amount"]) == amount,
        ))
        memo_points += 5 * bool(voucher["memo"].strip())
        entry_points += points
        entries.append({
            "code": source.code, "points": points, "debit": ACCOUNTS[debit],
            "credit": ACCOUNTS[credit], "amount": format(amount, ".2f"),
        })

    columns = ("debit", "credit", "ending_debit", "ending_credit")
    accounts = []
    report_points = 0
    for expected_row, actual_row in zip(expected["accounts"], actual["accounts"]):
        points = 6 if all(expected_row[key] == actual_row[key] for key in columns) else 0
        report_points += points
        accounts.append({"name": expected_row["name"], "points": points})

    completion_points = 10
    return {
        "score": memo_points + entry_points + report_points + completion_points,
        "items": [
            {"label": "已填写凭证摘要", "score": memo_points, "maximum": 15},
            {"label": "借贷科目与金额", "score": entry_points, "maximum": 45},
            {"label": "科目发生额与期末余额", "score": report_points, "maximum": 30},
            {"label": "有效提交", "score": completion_points, "maximum": 10},
        ],
        "entries": entries,
        "accounts": accounts,
    }
