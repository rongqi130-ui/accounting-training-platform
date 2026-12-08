"""UI-04-R1 评分明细展示层专项验证（可重复执行）。

对比 0865521 的基线模板与本轮修复后的模板，在相同评分载荷上逐项核对：
解析是否完整、评分对象是否可区分、得分展示是否中性、空值兜底是否生效。

用法（仓库根目录，使用共享虚拟环境）：
    ACCOUNTING_SECRET_KEY=any PYTHONPATH=. python docs/ui-04-r1/verify_grading_details.py

退出码 0 表示全部断言通过。
"""
import json
import os
import subprocess
import sys
from decimal import Decimal

import django

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "platform_config.settings")
os.environ.setdefault("ACCOUNTING_SECRET_KEY", "ui04r1-verification-only")
django.setup()

from django.template import Context, Template  # noqa: E402
from django.template.loader import render_to_string  # noqa: E402

from basic_accounting.case_a01 import OPENING  # noqa: E402
from practice.grading import grade_a01  # noqa: E402

BASELINE_COMMIT = "08655215573aca5e094d05e961dd0337da9112ce"
TEMPLATE_PATH = "practice/templates/practice/grading_details.html"
TEMPLATE_NAME = "practice/grading_details.html"
OUTPUT = os.path.join(REPO, "docs", "ui-04-r1", "verification.json")

failures = []
checks = []


def check(name, ok, detail):
    checks.append({"check": name, "ok": bool(ok), "detail": detail})
    if not ok:
        failures.append(f"{name}: {detail}")
    print(("PASS " if ok else "FAIL ") + name + " — " + str(detail))


def item(business, label, student, reference, score, maximum, reason="", explanation=""):
    return {
        "business": business, "label": label, "student": student, "reference": reference,
        "score": score, "maximum": maximum, "reason": reason, "explanation": explanation,
    }


def a01_payload():
    """与独立验收记录的 67 分成绩同源：摘要 15 + 分录 30 + 汇总 12 + 提交 10。"""
    vouchers = {
        "A01-01": {"memo": "行政部门购买办公用品", "debit_account": "6602",
                   "credit_account": "1002", "debit_amount": "590.00"},
        "A01-02": {"memo": "提供主营服务确认收入", "debit_account": "6001",
                   "credit_account": "1002", "debit_amount": "2000.00"},
        "A01-03": {"memo": "提取备用现金", "debit_account": "1001",
                   "credit_account": "1002", "debit_amount": "500.00"},
    }
    opening = {code: format(amount, ".2f") for code, amount in OPENING.items()}
    grading = grade_a01(vouchers, opening)
    return grading["details"], grading["score"], [part["score"] for part in grading["items"]]


LONG = "按科目汇总凭证借贷发生额并与期初余额结算期末余额，" * 4
crafted = [
    item("", "会计科目", "6602 管理费用", "6602 管理费用", Decimal("10.00"), Decimal("10.00"),
         "", "管理费用增加记借方。"),
    item("", "借贷方向", "借方", "借方", Decimal("10.00"), Decimal("10.00"),
         "", "同一业务存在多个不同解析时的第二段。"),
    item("YW-002 收到服务款", "会计科目", "1001 库存现金", "1001 库存现金", Decimal("0.00"), Decimal("0.00"),
         "", ""),
    item("YW-002 收到服务款", "借贷方向", "贷方", "借方", Decimal("0.00"), Decimal("10.00"),
         "借贷方向错误，参考方向为借方。", "通过收现确认主营业务收入。"),
    item("YW-003 " + ("长期挂账往来款项清理与结转，" * 4), "金额准确性", "100.00 元", "50.00 元",
         Decimal("5.00"), Decimal("20.00"), "凭证金额与原始单据不符。", LONG),
    item("YW-004 办公室费用", "会计科目", "6602 管理费用", "6602 管理费用", Decimal("8.00"), Decimal("8.00"),
         "", "管理费用增加并通过银行支付。"),
    item("YW-004 办公室费用", "金额准确性", "90.00 元", "100.00 元", Decimal("0.00"), Decimal("8.00"),
         "凭证金额与原始单据不符。", "管理费用增加并通过银行支付。"),
    item("YW-001 办公室费用", "会计科目", "6602 管理费用", "6602 管理费用", Decimal("8.00"), Decimal("8.00"),
         "", "管理费用增加并通过银行支付。"),
]


def explanations(payload):
    counts = {}
    for row in payload:
        text = row["explanation"]
        if text:
            counts[text] = counts.get(text, 0) + 1
    return counts


def baseline_template():
    text = subprocess.run(
        ["git", "show", f"{BASELINE_COMMIT}:{TEMPLATE_PATH}"],
        cwd=REPO, capture_output=True, check=True,
    ).stdout.decode("utf-8")
    return Template(text)


def main():
    baseline = baseline_template()
    payloads = {"a01-67": a01_payload()[0], "crafted": crafted}
    report = {"baseline_commit": BASELINE_COMMIT, "payloads": {}, "checks": checks}

    for name, payload in payloads.items():
        fixed_html = render_to_string(TEMPLATE_NAME, {"details": payload})
        baseline_html = baseline.render(Context({"details": payload}))
        expected = explanations(payload)
        entry = {
            "items": len(payload),
            "explanations": len(expected),
            "baseline_counts": {text: baseline_html.count(text) for text in expected},
            "fixed_counts": {text: fixed_html.count(text) for text in expected},
        }
        report["payloads"][name] = entry
        print(f"\n== {name}: {len(payload)} 项，{len(expected)} 条不同解析 ==")

        rendered = fixed_html.count('class="spg-object"')
        check(f"{name} 检查项数量不丢失", rendered == len(payload), f"{rendered} / {len(payload)}")

        absent = [text for text in expected if entry["fixed_counts"].get(text, 0) == 0]
        check(f"{name} 每条解析均渲染", not absent,
              "缺失 " + str(len(absent)) + " 条" if absent else "全部命中")

        per_item = [text for text, count in expected.items()
                    if entry["fixed_counts"].get(text, 0) < count]
        check(f"{name} 逐项解析数量足额", not per_item,
              "不足 " + str(len(per_item)) + " 条" if per_item else "逐项足额")

        regressed = [text for text in expected
                     if entry["fixed_counts"].get(text, 0) < entry["baseline_counts"].get(text, 0)]
        check(f"{name} 不劣于基线", not regressed,
              "回退 " + str(len(regressed)) + " 条" if regressed else "无回退")

    a01 = report["payloads"]["a01-67"]
    lost = [text for text, count in a01["baseline_counts"].items() if count == 0]
    check("复现基线 D1：基线丢失会计解析", len(lost) >= 1, f"基线缺失 {len(lost)} 条")

    fixed_crafted = render_to_string(TEMPLATE_NAME, {"details": crafted})
    check("空业务文本回退为中性标题", "未分类评分项" in fixed_crafted, "未分类评分项")
    check("零满分项目使用中性得分", "0.00 / 0.00" in fixed_crafted and "sp-score--good" not in fixed_crafted,
          "0.00 / 0.00 无满分样式")
    check("取消无业务依据的分档类名",
          not any(token in fixed_crafted for token in ("sp-score--good", "sp-score--mid", "sp-score--low")),
          "无 sp-score--* 分档")
    check("扣分原因带独立标签", fixed_crafted.count("spg-reason-label") == 3,
          f'{fixed_crafted.count("spg-reason-label")} 个标签 / 3 条原因')
    check("空解析不伪造内容", ">—<" in fixed_crafted, "空解析显示占位符")
    check("长文本进入可换行容器", "spg-explanation" in fixed_crafted and LONG in fixed_crafted, "长文本完整")
    check("表格容器可聚焦", 'tabindex="0"' in fixed_crafted and 'role="region"' in fixed_crafted, "region + tabindex")

    a01_fixed = render_to_string(TEMPLATE_NAME, {"details": payloads["a01-67"]})
    starts = a01_fixed.count("spg-row--start")
    check("评分对象按原始顺序分块", starts == 8, f"{starts} 个分块 / 8 个业务段")
    check("科目汇总不再并入凭证卡片", "库存现金 · 科目汇总" in a01_fixed, "汇总行独立成行")

    os.makedirs(os.path.dirname(OUTPUT), exist_ok=True)
    with open(OUTPUT, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=1)

    print(f"\n断言 {len(checks)} 项，失败 {len(failures)} 项；明细写入 {OUTPUT}")
    if failures:
        for line in failures:
            print(" -", line)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
