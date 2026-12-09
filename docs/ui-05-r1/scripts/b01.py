"""B01 财务分岗实训真实浏览器状态转换：分配 → 制单 → 复核退回 → 重提 → 复核通过 → 出纳付款 → 教师评阅。"""
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from cdp import Chrome, login, set_session  # noqa: E402

PORT = 8022
TASK = 7
WORKBENCH = f"http://127.0.0.1:{PORT}/tasks/{TASK}/payment/"
TASK_PAGE = f"http://127.0.0.1:{PORT}/tasks/{TASK}/"
ROOT = Path(r"E:/software/kuaiji/ui05r1-evidence")
SHOTS = ROOT / "shots" / "b01"
OUT = ROOT / "evidence"

PAGE = """JSON.stringify((() => {
  const status = document.querySelector(".page-heading .status");
  const form = [...document.querySelectorAll("form")]
    .find(node => node.querySelector('button[name="action"]')) || null;
  const buttons = form ? [...form.querySelectorAll("button[name=action]")].map(b => b.value) : [];
  const roles = {};
  for (const dt of document.querySelectorAll(".role-list dt")) {
    roles[dt.textContent.trim()] = dt.nextElementSibling.textContent.trim();
  }
  const tables = [...document.querySelectorAll(".amount-table")].map(t =>
    [...t.querySelectorAll("tr")].map(r => [...r.children].map(c => c.textContent.trim())));
  const history = [...document.querySelectorAll(".history li")]
    .map(li => li.textContent.replace(/\\s+/g, " ").trim());
  const messages = [...document.querySelectorAll(".messages li, .errorlist li, .errorlist")]
    .map(n => n.textContent.replace(/\\s+/g, " ").trim());
  return {
    stage: status ? status.textContent.trim() : null,
    buttons, roles, tables, history, messages,
    heading: document.querySelector("h1") ? document.querySelector("h1").textContent.trim() : null,
    body: document.body.innerText.slice(0, 1200),
  };
})())"""


def log(message):
    print(message, flush=True)


def set_field(tab, name, value):
    tab.eval(f"""(() => {{
      const node = document.querySelector('[name="{name}"]');
      if (!node) throw new Error("missing field {name}");
      node.focus();
      node.value = {json.dumps(value)};
      node.dispatchEvent(new Event("input", {{bubbles: true}}));
      node.dispatchEvent(new Event("change", {{bubbles: true}}));
      return true;
    }})()""")


def select_user(tab, name, username):
    tab.eval(f"""(() => {{
      const node = document.querySelector('select[name="{name}"]');
      const option = [...node.options].find(o => o.textContent.trim() === {json.dumps(username)});
      if (!option) throw new Error("missing option {username} in {name}: " +
        [...node.options].map(o => o.textContent.trim()).join(","));
      node.value = option.value;
      node.dispatchEvent(new Event("change", {{bubbles: true}}));
      return option.value;
    }})()""")


def visit(tab, user, url):
    cookie = login(PORT, user)
    set_session(tab, cookie[0], cookie[1])
    tab.goto(url)
    tab.settle(0.4)
    return tab.json(PAGE)


def act(tab, action):
    tab.click_selector(f'button[value="{action}"]')
    tab.wait_event("Page.loadEventFired", timeout=40)
    tab.settle(0.5)
    return tab.json(PAGE)


def shot(tab, label):
    target = SHOTS / f"b01-{label}.png"
    tab.shot(str(target), full=True)
    return {"shot": target.name, "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    report = {"steps": [], "checks": [], "failures": []}

    def check(name, ok, detail):
        report["checks"].append({"check": name, "ok": bool(ok), "detail": detail})
        if not ok:
            report["failures"].append(f"{name}: {detail}")
        log(("PASS " if ok else "FAIL ") + f"{name} — {detail}")

    chrome = Chrome(8124)
    try:
        tab = chrome.connect()

        # 1. 教师分配岗位
        page = visit(tab, "demo_teacher", WORKBENCH)
        check("B01-01 未分配时显示待分配岗位",
              page["stage"] == "待教师分配岗位" and "assign" in page["buttons"],
              f"stage={page['stage']} buttons={page['buttons']}")
        report["steps"].append({"step": "assign-before", **page, **shot(tab, "01-before-assign")})
        select_user(tab, "maker", "demo_student01")
        select_user(tab, "reviewer", "demo_student02")
        select_user(tab, "cashier", "demo_student03")
        page = act(tab, "assign")
        check("B01-02 教师分配三岗后进入待制单",
              page["stage"] == "待制单" and page["roles"].get("制单岗") == "demo_student01"
              and page["roles"].get("审核岗") == "demo_student02"
              and page["roles"].get("出纳岗") == "demo_student03",
              f"stage={page['stage']} roles={page['roles']}")
        report["steps"].append({"step": "assign", **page, **shot(tab, "02-assigned")})

        # 2. 制单岗提交申请（附件说明留空）
        page = visit(tab, "demo_student01", WORKBENCH)
        check("B01-03 制单岗拿到提交审核动作", page["buttons"] == ["apply"], page["buttons"])
        set_field(tab, "purpose", "支付 B01-01 应付账款")
        set_field(tab, "amount", "1200.00")
        page = act(tab, "apply")
        check("B01-04 制单提交后进入待审核",
              page["stage"] == "待审核" and page["roles"].get("制单岗") == "demo_student01",
              f"stage={page['stage']}")
        report["steps"].append({"step": "apply", **page, **shot(tab, "03-review")})

        # 3. 出纳在审核通过前不能付款
        page = visit(tab, "demo_student03", WORKBENCH)
        check("B01-05 审核通过前出纳无付款动作",
              page["buttons"] == [] and page["stage"] == "待审核", f"buttons={page['buttons']}")
        report["steps"].append({"step": "cashier-early", **page, **shot(tab, "04-cashier-early")})

        # 4. 审核岗退回（缺附件说明）
        page = visit(tab, "demo_student02", WORKBENCH)
        check("B01-06 审核岗拿到通过与退回动作",
              set(page["buttons"]) == {"authorize", "return"}, page["buttons"])
        set_field(tab, "note", "缺少 B01-01 申请单核对说明，请补充后重新提交。")
        page = act(tab, "return")
        check("B01-07 退回后进入审核退回并记录理由",
              page["stage"] == "审核退回"
              and any("缺少 B01-01" in item for item in page["history"]),
              f"stage={page['stage']} 记录 {len(page['history'])} 条")
        report["steps"].append({"step": "return", **page, **shot(tab, "05-returned")})

        # 5. 制单岗补充说明后重提
        page = visit(tab, "demo_student01", WORKBENCH)
        check("B01-08 退回后制单岗可沿用上次申请",
              page["buttons"] == ["apply"] and "支付 B01-01 应付账款" in page["body"],
              page["buttons"])
        set_field(tab, "supporting_note", "已核对 B01-01 付款申请单与应付账款明细，金额一致。")
        page = act(tab, "apply")
        check("B01-09 补充说明后重新提交进入待审核", page["stage"] == "待审核", page["stage"])
        report["steps"].append({"step": "reapply", **page, **shot(tab, "06-reapplied")})

        # 6. 审核通过
        page = visit(tab, "demo_student02", WORKBENCH)
        set_field(tab, "note", "附件说明已补充，审核通过。")
        page = act(tab, "authorize")
        check("B01-10 审核通过后进入待出纳付款", page["stage"] == "待出纳付款", page["stage"])
        report["steps"].append({"step": "authorize", **page, **shot(tab, "07-authorized")})

        # 7. 出纳登记回执
        page = visit(tab, "demo_student03", WORKBENCH)
        check("B01-11 审核通过后出纳拿到付款动作", page["buttons"] == ["pay"], page["buttons"])
        set_field(tab, "receipt_reference", "B01-02")
        page = act(tab, "pay")
        posting = page["tables"][0] if page["tables"] else []
        check("B01-12 登记回执后生成借贷各 1,200.00 元的账务结果",
              page["stage"] == "已模拟付款" and len(posting) == 3
              and posting[1][0] == "应付账款" and posting[1][1] == "1200.00"
              and posting[1][3] == "0.00" and posting[2][2] == "1200.00"
              and posting[2][3] == "3800.00",
              f"stage={page['stage']} 表={posting}")
        report["steps"].append({"step": "pay", **page, **shot(tab, "08-paid")})

        # 8. 重复确认同一笔付款
        page = visit(tab, "demo_student03", WORKBENCH)
        check("B01-13 重复打开不出现第二次付款动作", page["buttons"] == [], page["buttons"])
        report["steps"].append({"step": "pay-again", **page, **shot(tab, "09-pay-again")})

        # 9. 教师评阅通过
        page = visit(tab, "demo_teacher", TASK_PAGE)
        check("B01-14 教师可评阅已提交的小组任务",
              "approve" in page["buttons"] and "return" in page["buttons"], page["buttons"])
        report["steps"].append({"step": "teacher-before", **page, **shot(tab, "10-teacher-task")})
        set_field(tab, "body", "分岗流程与账务结果核对无误，通过。")
        page = act(tab, "approve")
        check("B01-15 教师通过后任务完成",
              page["stage"] in ("已通过", "已完成") or "已通过" in page["body"],
              f"stage={page['stage']}")
        report["steps"].append({"step": "teacher-approve", **page, **shot(tab, "11-approved")})
    finally:
        chrome.close()

    (OUT / "b01.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"\n失败 {len(report['failures'])}")
    for item in report["failures"]:
        log("  - " + item)
    return 1 if report["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())
