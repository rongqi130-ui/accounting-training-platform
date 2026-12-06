import re
from datetime import date
from decimal import Decimal

from basic_accounting.case_a01 import ACCOUNTS, ZERO

ACCOUNT_TYPES = {
    "asset": "资产", "liability": "负债", "equity": "所有者权益",
    "cost": "成本", "income": "收入", "expense": "费用",
}
DIRECTIONS = {"debit": "借方", "credit": "贷方"}
ACCOUNT_PRESETS = {
    "1001": (ACCOUNTS["1001"], "asset", "debit"),
    "1002": (ACCOUNTS["1002"], "asset", "debit"),
    "4001": (ACCOUNTS["4001"], "equity", "credit"),
    "6001": (ACCOUNTS["6001"], "income", "credit"),
    "6602": (ACCOUNTS["6602"], "expense", "debit"),
    "1122": ("应收账款", "asset", "debit"),
    "1405": ("库存商品", "asset", "debit"),
    "2202": ("应付账款", "liability", "credit"),
    "6401": ("主营业务成本", "expense", "debit"),
}
BUSINESS_TYPES = {
    "purchase": "购入", "sale": "销售", "receipt": "收款", "payment": "付款",
    "expense": "费用", "transfer": "内部划转", "other": "其他",
}

# Each document shares a date and reference number, with its own teaching fields below.
DOCUMENT_FIELDS = {
    "date": ("单据日期", "date"), "number": ("单据编号", "text"),
    "payer": ("付款方", "text"), "payee": ("收款方", "text"), "purpose": ("用途", "text"),
    "amount": ("金额（元）", "amount"), "applicant": ("报销人", "text"),
    "department": ("所属部门", "text"), "item": ("项目或品名", "text"),
    "seller": ("销售方", "text"), "buyer": ("购买方", "text"),
    "warehouse": ("仓库", "text"), "quantity": ("入库数量", "amount"), "unit": ("单位", "text"),
}
DOCUMENT_TYPES = {
    "bank": ("银行回单", ("payer", "payee", "purpose", "amount")),
    "expense": ("费用报销单", ("applicant", "department", "item", "amount")),
    "invoice": ("发票教学模板", ("seller", "buyer", "item", "amount")),
    "receipt": ("收据", ("payer", "payee", "purpose", "amount")),
    "stock": ("入库单", ("warehouse", "item", "quantity", "unit")),
}
COMPANY_FIELDS = {
    "name": "企业名称", "industry": "行业", "scope": "经营范围", "background": "企业背景",
    "period_start": "会计期间开始", "period_end": "会计期间结束",
}
BUSINESS_FIELDS = {"date": "业务日期", "kind": "业务类型", "description": "业务描述", "amount": "业务金额"}
ACCOUNT_CODE_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,19}"
BUSINESS_NUMBER_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_-]{0,29}"
DECIMAL_PATTERN = r"(?:[0-9]{1,12}(?:\.[0-9]{1,2})?|\.[0-9]{1,2})"
DECIMAL_INPUT_PATTERN = rf"[ \t]*(?:{DECIMAL_PATTERN})?[ \t]*"
DECIMAL_FORMAT_ERROR = "请输入非负十进制数字，整数最多 12 位，小数最多两位。"
MAX_ENTRY_ROWS = 30
MAX_CASE_ENTRY_ROWS = 1500


def decimal_text(value):
    return value.strip(" \t")


def serializable(fields):
    return {
        name: format(value, ".2f") if isinstance(value, Decimal)
        else value.isoformat() if isinstance(value, date) else value
        for name, value in fields.items()
    }


def decimal_value(value):
    if value is None:
        return ZERO
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        return None
    if isinstance(value, int) and not 0 <= value < 10**12:
        return None
    text = decimal_text(str(value))
    if not text:
        return ZERO
    return Decimal(text) if re.fullmatch(DECIMAL_PATTERN, text) else None


def read_date(value):
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def find_record(records, value, key="id"):
    return next((record for record in records if record.get(key) == value), None)


def replace_record(records, record, key="id"):
    if not find_record(records, record[key], key):
        return [*records, record]
    return [record if item[key] == record[key] else item for item in records]


def next_business_number(businesses):
    reserved = {business["number"] for business in businesses}
    return next(f"YW-{index:03d}" for index in range(1, len(reserved) + 2) if f"YW-{index:03d}" not in reserved)


def document_fields(kind):
    return ("date", "number", *DOCUMENT_TYPES[kind][1])


def answer_for(answers, business_id):
    answer = answers.get(business_id)
    return answer if isinstance(answer, dict) else {}


def entry_row_count(answers):
    count = 0
    for answer in answers.values():
        entries = answer.get("entries") if isinstance(answer, dict) else None
        if isinstance(entries, list):
            for entry in entries:
                lines = entry.get("lines") if isinstance(entry, dict) else None
                count += max(1, len(lines)) if isinstance(lines, list) else 1
    return count


def entry_capacity_message():
    return f"单个案例最多可使用 {MAX_CASE_ENTRY_ROWS} 行会计分录。"


def balance_totals(rows):
    totals = []
    for side in DIRECTIONS:
        amounts = [decimal_value(row.get(side)) for row in rows]
        totals.append(None if None in amounts else sum(amounts, ZERO))
    return tuple(totals)


def opening_issues(rows, account_codes):
    issues = []
    for row in rows:
        code = row.get("account")
        if code not in account_codes:
            issues.append(f"期初余额引用了不存在的科目 {code or '（空）'}。")
        debit, credit = balance_totals([row])
        if None in (debit, credit):
            issues.append(f"科目 {code} 的期初金额格式无效。")
        elif debit and credit:
            issues.append(f"科目 {code} 的期初余额须只填一方。")
    debit, credit = balance_totals(rows)
    if debit is not None and credit is not None and debit != credit:
        issues.append(f"期初余额不平衡，借方 {debit:.2f} 元，贷方 {credit:.2f} 元。")
    return issues


def entry_issues(entry, account_codes):
    issues = []
    lines = entry.get("lines", [])
    if len(lines) < 2:
        issues.append("至少需要两行会计分录。")
    if len(lines) > MAX_ENTRY_ROWS:
        issues.append(f"每笔标准分录最多 {MAX_ENTRY_ROWS} 行。")
    if not entry.get("memo"):
        issues.append("缺少分录摘要。")
    for index, line in enumerate(lines, 1):
        if line.get("account") not in account_codes:
            issues.append(f"第 {index} 行缺少有效的会计科目。")
        debit, credit = balance_totals([line])
        if None in (debit, credit):
            issues.append(f"第 {index} 行金额格式无效。")
        elif bool(debit) == bool(credit):
            issues.append(f"第 {index} 行须且仅须在借方或贷方填写正金额。")
    debit, credit = balance_totals(lines)
    if debit is not None and credit is not None and debit != credit:
        issues.append(f"借贷不平衡，借方 {debit:.2f} 元，贷方 {credit:.2f} 元。")
    return issues


def completeness_issues(content, answers):
    issues = []
    if entry_row_count(answers) > MAX_CASE_ENTRY_ROWS:
        issues.append(("answers", None, None, entry_capacity_message()))
    start = read_date(content.company.get("period_start"))
    end = read_date(content.company.get("period_end"))
    for key, label in COMPANY_FIELDS.items():
        if not content.company.get(key):
            issues.append(("company", None, None, f"企业资料缺少{label}。"))
    if start is None or end is None or start > end:
        issues.append(("company", None, None, "会计期间无效，请核对开始日期和结束日期。"))
    codes = {account["code"] for account in content.accounts}
    if not codes:
        issues.append(("accounts", None, None, "至少需要设置一个会计科目。"))
    for row in content.accounts:
        if not row.get("name") or row.get("kind") not in ACCOUNT_TYPES or row.get("normal_side") not in DIRECTIONS:
            issues.append(("accounts", None, None, f'科目 {row["code"]} 缺少有效的名称、类型或方向。'))
    for problem in opening_issues(content.opening_balances, codes):
        issues.append(("accounts", None, None, problem))
    if not content.transactions:
        issues.append(("businesses", None, None, "尚未添加任何经济业务。"))
    for business in content.transactions:
        key = business["id"]
        number = business["number"]
        for field, label in BUSINESS_FIELDS.items():
            if not business.get(field):
                issues.append(("businesses", key, None, f"{number} 缺少{label}。"))
        if business.get("kind") and business["kind"] not in BUSINESS_TYPES:
            issues.append(("businesses", key, None, f"{number} 的业务类型无效。"))
        business_date = read_date(business.get("date"))
        if business.get("date") and (not business_date or (start and end and not start <= business_date <= end)):
            issues.append(("businesses", key, None, f"{number} 业务日期不在有效会计期间内。"))
        if business.get("amount") and not decimal_value(business["amount"]):
            issues.append(("businesses", key, None, f"{number} 业务金额须为正数且最多两位小数。"))
        documents = [doc for doc in content.source_documents if doc["business_id"] == key]
        if not documents:
            issues.append(("documents", key, None, f"{number} 尚未关联原始凭证。"))
        for index, doc in enumerate(documents, 1):
            for field in document_fields(doc["kind"]):
                label, field_type = DOCUMENT_FIELDS[field]
                value = doc["fields"].get(field)
                if not value or (field_type == "amount" and not decimal_value(value)) or (
                    field_type == "date" and read_date(value) is None
                ):
                    issues.append(("documents", key, doc["id"], f"{number} 第 {index} 张原始凭证缺少有效的{label}。"))
        answer = answer_for(answers, key)
        if not answer.get("explanation"):
            issues.append(("answers", key, None, f"{number} 缺少知识点解析。"))
        if not answer.get("entries"):
            issues.append(("answers", key, None, f"{number} 尚未录入标准分录。"))
        for index, entry in enumerate(answer.get("entries", []), 1):
            for problem in entry_issues(entry, codes):
                issues.append(("answers", key, entry["id"], f"{number} 分录 {index} {problem}"))
    return issues
