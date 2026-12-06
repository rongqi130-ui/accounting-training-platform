from decimal import Decimal

from basic_accounting.case_a01 import ACCOUNTS, SOURCES, build_reports

REFERENCE = {
    "A01-01": ("6602", "1002", Decimal("600.00")),
    "A01-02": ("1002", "6001", Decimal("2000.00")),
    "A01-03": ("1001", "1002", Decimal("500.00")),
}
EXPLANATIONS = {
    "A01-01": "行政部门办公用品计入管理费用，银行付款使银行存款减少。",
    "A01-02": "服务完成确认主营业务收入，银行收款使银行存款增加。",
    "A01-03": "提取备用金属于资产内部结转，库存现金增加，银行存款减少。",
}
REPORT_COLUMNS = {
    "debit": "借方发生额", "credit": "贷方发生额",
    "ending_debit": "期末借方余额", "ending_credit": "期末贷方余额",
}


def detail(business, label, student, reference, score, maximum, reason, explanation):
    return {
        "business": business, "label": label, "student": student, "reference": reference,
        "score": score, "maximum": maximum, "reason": reason if score < maximum else "",
        "explanation": explanation,
    }


def report_answer(row):
    return "，".join(f"{label} {row[key]:.2f} 元" for key, label in REPORT_COLUMNS.items())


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
    details = []
    for source in SOURCES:
        debit, credit, amount = REFERENCE[source.code]
        voucher = vouchers[source.code]
        business = f"{source.code} {source.description}"
        memo_score = 5 * bool(voucher["memo"].strip())
        details.append(detail(
            business, "凭证摘要", voucher["memo"], source.description, memo_score, 5,
            "凭证摘要为空。", "用简短文字记录经济业务。此项按是否填写计分。",
        ))
        entered_amount = Decimal(voucher["debit_amount"])
        checks = [
            ("借方科目", ACCOUNTS[voucher["debit_account"]], ACCOUNTS[debit],
             voucher["debit_account"] == debit, "借方科目与业务性质不符。"),
            ("贷方科目", ACCOUNTS[voucher["credit_account"]], ACCOUNTS[credit],
             voucher["credit_account"] == credit, "贷方科目与业务性质不符。"),
            ("借贷金额", f"{entered_amount:.2f} 元", f"{amount:.2f} 元",
             entered_amount == amount, "凭证金额与原始单据不符。"),
        ]
        points = 0
        for label, student_answer, reference_answer, matches, reason in checks:
            score = 5 * matches
            points += score
            details.append(detail(
                business, label, student_answer, reference_answer, score, 5, reason, EXPLANATIONS[source.code],
            ))
        memo_points += memo_score
        entry_points += points
        entries.append({
            "code": source.code, "points": points, "debit": ACCOUNTS[debit],
            "credit": ACCOUNTS[credit], "amount": format(amount, ".2f"),
        })

    accounts = []
    report_points = 0
    for expected_row, actual_row in zip(expected["accounts"], actual["accounts"]):
        differences = [label for key, label in REPORT_COLUMNS.items() if expected_row[key] != actual_row[key]]
        points = 0 if differences else 6
        report_points += points
        accounts.append({"name": expected_row["name"], "points": points})
        codes = {entry["voucher"] for row in (expected_row, actual_row) for entry in row["entries"]}
        business = "；".join(f"{source.code} {source.description}" for source in SOURCES if source.code in codes)
        details.append(detail(
            business or "期初余额及本期汇总", f'{expected_row["name"]} · 科目汇总',
            report_answer(actual_row), report_answer(expected_row), points, 6,
            f'{"、".join(differences)}与参考值不一致。', "按科目汇总凭证借贷发生额，并与期初余额结算期末余额。",
        ))

    completion_points = 10
    details.append(detail(
        "A01 全部经济业务", "有效提交", "三张有效凭证", "三张有效凭证", completion_points, 10, "",
        "提交前核对凭证必填项、金额和借贷平衡。",
    ))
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
        "details": details,
    }


def grading_details(attempt):
    if "details" in attempt.grading:
        return attempt.grading["details"]
    # V0.2.0 stored the submitted vouchers and the original score but no per-item explanation.
    return grade_a01(attempt.vouchers, attempt.opening_balances)["details"]
