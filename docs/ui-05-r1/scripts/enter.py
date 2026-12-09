"""F01 Enter 隐式提交语义：基线 / 缺陷提交 / 修复提交三者行为对照。

对每个树、每个 A01 入口，用真实按键与真实鼠标事件记录：
隐式提交的默认按钮身份、按钮 DOM 顺序、视觉顺序、Tab 焦点顺序。
提交事件在捕获阶段被记录并阻止，避免测试本身改变数据。
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from cdp import Chrome, login, set_session  # noqa: E402

OUT = Path(r"E:/software/kuaiji/ui05r1-evidence/evidence")
SHOTS = Path(r"E:/software/kuaiji/ui05r1-evidence/shots")

ENTRIES = {
    "practice": {"path": "/practice/8/edit/", "user": "demo_student03",
                 "form": 'document.getElementById("practice-draft")'},
    "task": {"path": "/tasks/1/vouchers/", "user": "demo_student01",
             "form": '[...document.forms].find(f => f.querySelector(\'button[name="action"]\'))'},
}

TRAP = """(() => {
  window.__submits = [];
  window.__tab = [];
  const form = %(form)s;
  if (!form) return "no-form";
  document.addEventListener("submit", (event) => {
    window.__submits.push({
      submitter: event.submitter ? event.submitter.name + "=" + event.submitter.value : null,
      text: event.submitter ? event.submitter.textContent.trim() : null,
    });
    event.preventDefault();
    event.stopImmediatePropagation();
  }, true);
  return "armed";
})()"""

ORDER = """(() => {
  const form = %(form)s;
  const buttons = [...form.querySelectorAll('button[type="submit"]')];
  const dom = buttons.map(b => b.name + "=" + b.value);
  const visual = [...buttons].sort((a, b) => a.getBoundingClientRect().left - b.getBoundingClientRect().left)
    .map(b => b.name + "=" + b.value);
  const primary = buttons.filter(b => b.classList.contains("wb-button--primary")).map(b => b.name + "=" + b.value);
  return JSON.stringify({dom, visual, primary, count: buttons.length});
})()"""

FOCUS_INFO = """(() => {
  const node = document.activeElement;
  if (!node) return null;
  return JSON.stringify({
    tag: node.tagName,
    name: node.name || null,
    value: node.type === "submit" ? node.value : null,
    text: (node.textContent || "").trim().slice(0, 12),
    type: node.type || null,
  });
})()"""


def record_submits(tab):
    return tab.json("JSON.stringify(window.__submits || [])")


def arm(tab, form):
    return tab.eval(TRAP % {"form": form})


def focus(tab, selector):
    tab.eval(f"""(() => {{
      const node = document.querySelector({json.dumps(selector)});
      if (!node) throw new Error("missing " + {json.dumps(selector)});
      node.focus();
      return document.activeElement === node;
    }})()""")


def run_tree(name, port):
    chrome = Chrome(port + 100)
    record = {"tree": name, "port": port, "entries": {}}
    try:
        tab = chrome.connect()
        tab.viewport(1366, 768)
        for entry_name, entry in ENTRIES.items():
            cookie = login(port, entry["user"])
            set_session(tab, cookie[0], cookie[1])
            tab.goto(f"http://127.0.0.1:{port}{entry['path']}")
            tab.settle(0.5)
            data = {"path": entry["path"], "user": entry["user"]}
            data["order"] = tab.json(ORDER % {"form": entry["form"]})

            for scenario, selector in (
                ("enter-memo", 'input[name$="-memo"]'),
                ("enter-debit-amount", 'input[name$="-debit_amount"]'),
            ):
                arm(tab, entry["form"])
                focus(tab, selector)
                tab.press_enter()
                time.sleep(0.25)
                data[scenario] = record_submits(tab)

            for scenario, value in (("enter-save-button", "save"), ("enter-submit-button", "submit")):
                arm(tab, entry["form"])
                focus(tab, f'button[name="action"][value="{value}"]')
                tab.press_enter()
                time.sleep(0.25)
                data[scenario] = record_submits(tab)

            for scenario, value in (("click-save", "save"), ("click-submit", "submit")):
                arm(tab, entry["form"])
                tab.click_selector(f'button[name="action"][value="{value}"]')
                time.sleep(0.25)
                data[scenario] = record_submits(tab)

            # Tab 焦点顺序：从摘要输入框开始按 6 次 Tab
            focus(tab, 'input[name$="-memo"]')
            sequence = [tab.json(FOCUS_INFO)]
            for _ in range(6):
                tab.press_tab()
                sequence.append(tab.json(FOCUS_INFO))
            data["tab-order"] = sequence
            data["field-count"] = tab.eval(
                "document.querySelectorAll('form input:not([type=hidden]), form select').length")

            shot = SHOTS / f"enter-{name}-{entry_name}-1366x768.png"
            tab.shot(str(shot), full=False)
            data["shot"] = shot.name
            record["entries"][entry_name] = data
    finally:
        chrome.close()
    return record


def main():
    OUT.mkdir(exist_ok=True)
    SHOTS.mkdir(exist_ok=True)
    trees = [("baseline", 8020), ("defect", 8021), ("fix", 8022)]
    if len(sys.argv) > 1:
        trees = [t for t in trees if t[0] in sys.argv[1:]]
    report = {"trees": {}}
    for name, port in trees:
        report["trees"][name] = run_tree(name, port)
        print("done", name, flush=True)
    path = OUT / "enter.json"
    if path.exists() and len(trees) == 1:
        merged = json.loads(path.read_text(encoding="utf-8"))
        merged["trees"].update(report["trees"])
        report = merged
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    for name, tree in report["trees"].items():
        for entry_name, data in tree["entries"].items():
            print(f"\n[{name}/{entry_name}] order dom={data['order']['dom']} visual={data['order']['visual']}")
            for key in ("enter-memo", "enter-debit-amount", "enter-save-button", "enter-submit-button",
                        "click-save", "click-submit"):
                submits = data.get(key) or []
                print(f"  {key:20} {[s['submitter'] for s in submits]}")
            labels = [
                "{}:{}".format(step["tag"], step.get("name") or step.get("text"))
                for step in data["tab-order"] if step
            ]
            print(f"  tab-order          {labels}")


if __name__ == "__main__":
    main()
