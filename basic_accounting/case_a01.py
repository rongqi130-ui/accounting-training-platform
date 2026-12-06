from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from teaching.models import Case

ZERO = Decimal("0.00")
ACCOUNTS = {
    "1001": "库存现金",
    "1002": "银行存款",
    "4001": "实收资本",
    "6001": "主营业务收入",
    "6602": "管理费用",
}
OPENING = {"1002": Decimal("10000.00"), "4001": Decimal("-10000.00")}


@dataclass(frozen=True)
class Source:
    code: str
    documents: str
    description: str


SOURCES = (
    Source("A01-01", "办公用品报销单、转账回单", "行政部门购买办公用品，通过银行支付 600.00 元。"),
    Source("A01-02", "服务确认单、收款回单", "完成主营业务服务，收到银行转账 2,000.00 元。"),
    Source("A01-03", "提现单、现金收据", "从银行提取备用现金 500.00 元。"),
)


def is_a01(case):
    return case.code == "A01" and case.version == 1 and case.mode == Case.Mode.INDIVIDUAL


def side(value):
    if value > ZERO:
        return "借"
    if value < ZERO:
        return "贷"
    return "平"


def voucher_rows(vouchers):
    return [
        {
            "source": source,
            "memo": vouchers[source.code]["memo"],
            "debit": ACCOUNTS[vouchers[source.code]["debit_account"]],
            "credit": ACCOUNTS[vouchers[source.code]["credit_account"]],
            "amount": vouchers[source.code]["debit_amount"],
        }
        for source in SOURCES
    ]


def build_reports(vouchers, opening=None):
    opening = OPENING if opening is None else opening
    ledger = defaultdict(list)
    debits = defaultdict(lambda: ZERO)
    credits = defaultdict(lambda: ZERO)
    balances = {code: Decimal(opening.get(code, ZERO)) for code in ACCOUNTS}

    for source in SOURCES:
        voucher = vouchers[source.code]
        amount = Decimal(voucher["debit_amount"])
        for code, debit, credit in (
            (voucher["debit_account"], amount, ZERO),
            (voucher["credit_account"], ZERO, amount),
        ):
            debits[code] += debit
            credits[code] += credit
            balances[code] += debit - credit
            ledger[code].append({
                "voucher": source.code, "memo": voucher["memo"], "debit": debit, "credit": credit,
                "balance_side": side(balances[code]), "balance": abs(balances[code]),
            })

    accounts = []
    columns = ("opening_debit", "opening_credit", "debit", "credit", "ending_debit", "ending_credit")
    for code, label in ACCOUNTS.items():
        beginning, ending = Decimal(opening.get(code, ZERO)), balances[code]
        accounts.append({
            "code": code, "name": label, "entries": ledger[code],
            "opening_side": side(beginning), "opening_amount": abs(beginning),
            "opening_debit": max(beginning, ZERO), "opening_credit": max(-beginning, ZERO),
            "debit": debits[code], "credit": credits[code],
            "ending_debit": max(ending, ZERO), "ending_credit": max(-ending, ZERO),
            "ending_side": side(ending), "ending_amount": abs(ending),
        })

    revenue, expense, capital = -balances["6001"], balances["6602"], -balances["4001"]
    profit = revenue - expense
    cash, bank = balances["1001"], balances["1002"]
    return {
        "accounts": accounts,
        "totals": {key: sum((row[key] for row in accounts), ZERO) for key in columns},
        "income": (
            ("主营业务收入", revenue), ("管理费用", expense), ("本期净利润", profit),
        ),
        "assets": (
            ("库存现金", cash), ("银行存款", bank), ("资产合计", cash + bank),
        ),
        "equity": (
            ("负债合计", ZERO), ("实收资本", capital), ("本期净利润", profit),
            ("负债和所有者权益合计", capital + profit),
        ),
    }
