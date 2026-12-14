"""将 K0 黄金测试账例转换为动态教学案例内容（只读原始 JSON，不改动测试数据）。

转换结果必须通过现有发布前检查（teaching_publish.inspect_draft），并用
compare_release 将冻结标准报表与黄金账例预期逐项核对，保证金额经现有
计算服务验证，而非直接照抄预期结果。
"""
import json
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid5

from django.conf import settings

NAMESPACE = UUID("7f2c0f7e-3f6a-4e0f-9f2f-9d3d6f2a0d31")
HUNDRED = Decimal("100")


def golden_path(case_id):
    return Path(settings.BASE_DIR) / "tests" / "fixtures" / "reports" / "golden" / f"{case_id}.json"


def load_golden(case_id):
    with open(golden_path(case_id), encoding="utf-8") as handle:
        return json.load(handle)


def yuan(cents):
    return format(Decimal(cents) / HUNDRED, ".2f")


def voucher_total(voucher):
    return yuan(sum(line["debit_cents"] for line in voucher["lines"]))


def business_kind(voucher):
    """教学业务类型标签，仅用于展示，不参与任何金额计算。"""
    memo = voucher["memo"]
    if voucher["type"] == "closing" or any(key in memo for key in ("结转", "转入", "入库", "领料")):
        return "transfer"
    if any(key in memo for key in ("退回", "冲回")):
        return "other"
    if any(key in memo for key in ("购", "采购")):
        return "purchase"
    if any(key in memo for key in ("支付", "缴纳", "付款", "报销")):
        return "payment"
    if any(key in memo for key in ("销售", "赊销", "现销")):
        return "sale"
    if any(key in memo for key in ("收现", "收款", "收到", "退款")):
        return "receipt"
    if "费用" in memo:
        return "expense"
    return "other"


def source_document(voucher, business_id, company_name, sequence):
    """每笔业务配一张教学模拟原始凭证，编号与对方单位均标注教学用途。"""
    kind = business_kind(voucher)
    amount = voucher_total(voucher)
    memo = voucher["memo"]
    fields = {"date": voucher["date"], "number": f"DEMO-{sequence:03d}"}
    if kind in ("transfer", "other") and "费用" not in memo:
        fields.update(payer="教学模拟（企业内部）", payee=company_name,
                      purpose=f"{memo}（教学模拟单据）", amount=amount)
        doc_kind = "receipt"
    elif kind == "sale":
        fields.update(seller=company_name, buyer="模拟客户有限公司（教学）",
                      item=f"{memo}（教学模拟）", amount=amount)
        doc_kind = "invoice"
    elif kind == "purchase":
        fields.update(seller="模拟供应商有限公司（教学）", buyer=company_name,
                      item=f"{memo}（教学模拟）", amount=amount)
        doc_kind = "invoice"
    elif "费用" in memo:
        fields.update(applicant="教学报销人", department="综合管理部",
                      item=f"{memo}（教学模拟）", amount=amount)
        doc_kind = "expense"
    elif any(line["account_code"] == "1002" for line in voucher["lines"]):
        receiving = any(line["account_code"] == "1002" and line["debit_cents"] for line in voucher["lines"])
        payer, payee = ("模拟往来单位（教学）", company_name) if receiving else (company_name, "模拟往来单位（教学）")
        fields.update(payer=payer, payee=payee, purpose=f"{memo}（教学模拟）", amount=amount)
        doc_kind = "bank"
    else:
        fields.update(payer="模拟往来单位（教学）", payee=company_name,
                      purpose=f"{memo}（教学模拟单据）", amount=amount)
        doc_kind = "receipt"
    return {"id": str(uuid5(NAMESPACE, f"{business_id}/document")), "business_id": business_id,
            "kind": doc_kind, "fields": fields}


def explanation(voucher, account_names):
    if voucher["type"] == "closing":
        return ("月末损益结转：将损益类科目余额结转至本年利润（4103），结转后损益类科目无余额。"
                "注意结转凭证不参与利润表本期取数，利润表只反映结转前的经营发生额。")
    parts = []
    for line in voucher["lines"]:
        side = "借" if line["debit_cents"] else "贷"
        amount = line["debit_cents"] or line["credit_cents"]
        parts.append(f"{side}：{account_names[line['account_code']]} {yuan(amount)} 元")
    return "；".join(parts) + "。依据教学模拟原始凭证按业务实质确认科目与借贷方向，借贷金额相等。"


def convert(golden):
    """把一套黄金账例转换为 CaseContent 各字段与标准答案，标识用 uuid5 保证稳定。"""
    case_id = golden["case_id"]
    company_name = golden["company"]["name"]
    period = golden["company"]["book"]["period"]
    account_names = {row["code"]: row["name"] for row in golden["accounts"]}
    company = {
        "name": company_name, "industry": "教学模拟行业", "scope": "教学模拟经营范围",
        "background": f"本案例由 {case_id}《{golden['title']}》转换为教学演示案例，企业与业务均为教学模拟，"
                      f"不涉及真实企业信息。{golden.get('k0_scope_note', '')}",
        "period_start": period["start"], "period_end": period["end"],
    }
    accounts = [{"code": row["code"], "name": row["name"], "kind": row["kind"],
                 "normal_side": row["normal_side"]} for row in golden["accounts"]]
    opening = [{"account": row["code"], "debit": yuan(row["debit_cents"]), "credit": yuan(row["credit_cents"])}
               for row in golden["opening"] if row["debit_cents"] or row["credit_cents"]]
    transactions, documents, answers = [], [], {}
    for sequence, voucher in enumerate(golden["vouchers"], 1):
        business_id = str(uuid5(NAMESPACE, f"{case_id}/{voucher['number']}/business"))
        transactions.append({
            "id": business_id, "number": f"YW-{sequence:03d}", "date": voucher["date"],
            "kind": business_kind(voucher), "description": voucher["memo"], "amount": voucher_total(voucher),
        })
        documents.append(source_document(voucher, business_id, company_name, sequence))
        answers[business_id] = {
            "explanation": explanation(voucher, account_names),
            "entries": [{
                "id": str(uuid5(NAMESPACE, f"{case_id}/{voucher['number']}/entry")), "memo": voucher["memo"],
                "lines": [{"account": line["account_code"], **(
                    {"debit": yuan(line["debit_cents"])} if line["debit_cents"] else {"credit": yuan(line["credit_cents"])}
                )} for line in voucher["lines"]],
            }],
        }
    return {"company": company, "accounts": accounts, "opening_balances": opening,
            "transactions": transactions, "source_documents": documents, "reference_answers": answers}


def compare_release(release, golden):
    """核对冻结标准报表与黄金账例预期，返回问题列表（空列表表示全部一致）。"""
    problems = []
    expected = golden["expected"]
    for kind, key, columns in (("balance_sheet", "balance_sheet", ("closing", "year_opening")),
                               ("income_statement", "income_statement", ("period", "ytd"))):
        if expected["blocking"][key]:
            problems.append(f"{golden['case_id']} 的 {key} 在黄金账例中为阻断报表，不应转换为可发布案例。")
            continue
        report = release.standard_reports[kind]
        available = {column["key"]: column["available"] for column in report["columns"]}
        amounts = {row["id"]: row["amounts"] for row in report["items"]}
        for column in columns:
            wanted = expected[key]["amounts"].get(column)
            if wanted is None:
                if available.get(column):
                    problems.append(f"{golden['case_id']} {key}.{column} 按黄金账例应降级，实际却可用。")
                continue
            if not available.get(column):
                problems.append(f"{golden['case_id']} {key}.{column} 按黄金账例应可用，实际不可用。")
                continue
            for item, value in wanted.items():
                actual = amounts.get(item, {}).get(column)
                if actual != value:
                    problems.append(f"{golden['case_id']} {key} {item}.{column} 预期 {value}，实际 {actual}。")
    return problems
