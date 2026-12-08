"""UI-05-R1 视觉与金额实测：两个 A01 入口 × 三视口。

覆盖空白、已填、长文本、非法金额、焦点与错误态，同时记录几何断言，
并在同一份 DOM 上验证金额展示不改动用户输入与真实提交载荷。
"""
import hashlib
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from cdp import Chrome, login, set_session  # noqa: E402

OUT = Path(r"E:/software/kuaiji/ui05r1-evidence/evidence")
SHOTS = Path(r"E:/software/kuaiji/ui05r1-evidence/shots/f04")
VIEWPORTS = [(1920, 1080), (1366, 768), (390, 844)]

ROWS = [
    ("A01-01", "行政部门购买办公用品，通过银行支付", "6602", "600.00", "1002"),
    ("A01-02", "完成主营业务服务，收到银行转账", "1002", "2000.00", "6001"),
    ("A01-03", "从银行提取备用现金", "1001", "500.00", "1002"),
]

# 两个入口的金额控件不同：自主实训在视图里改成 TextInput(inputmode=decimal)，
# 班级任务沿用 Django 默认的 type=number。type=number 在 DOM 层就会丢掉非数字字符，
# 因此错误态截图各取一个该控件能承载的非法值，避免把「浏览器拒绝输入」误判成展示层改写。
INVALID_INPUT = {"practice": "abc", "task": "600.255"}

METRICS = """(() => {
  const doc = document.documentElement;
  const bar = document.querySelector(".a01-actions");
  const barBox = bar ? bar.getBoundingClientRect() : null;
  const fields = [...document.querySelectorAll(".a01-fields input, .a01-fields select")];
  const clipped = [...document.querySelectorAll(".a01-workbench *")].filter(node => {
    const box = node.getBoundingClientRect();
    return box.width > 0 && box.right > doc.clientWidth + 1;
  }).map(node => node.className || node.tagName);
  const overflowing = [...document.querySelectorAll(".a01-entry, .a01-field, .a01-doc, .a01-summary > div")]
    .filter(node => node.scrollWidth > node.clientWidth + 1).map(node => node.className);
  const amounts = fields.filter(node => node.name.endsWith("_amount"));
  return JSON.stringify({
    overflow: doc.scrollWidth - doc.clientWidth,
    barPosition: bar ? getComputedStyle(bar).position : null,
    lastFieldBottom: amounts.length ? Math.round(amounts.at(-1).getBoundingClientRect().bottom) : null,
    barTop: barBox ? Math.round(barBox.top) : null,
    viewport: innerHeight,
    scrollY: Math.round(scrollY),
    clipped: clipped.slice(0, 6),
    overflowing: overflowing.slice(0, 6),
    inputs: fields.length,
    visible: fields.filter(node => node.offsetParent !== null).length,
    h1: document.querySelector("h1") ? document.querySelector("h1").textContent.trim() : null,
    h1count: document.querySelectorAll("h1").length,
    values: amounts.map(node => node.value),
    badges: [...document.querySelectorAll("[data-a01-balance]")].map(node => ({
      state: node.dataset.state || null, text: node.textContent.trim() })),
    totals: {
      debit: document.querySelector('[data-a01-total="debit"]').textContent.trim(),
      credit: document.querySelector('[data-a01-total="credit"]').textContent.trim(),
      diff: document.querySelector('[data-a01-total="diff"]').textContent.trim(),
      diffState: document.querySelector('[data-a01-total="diff"]').dataset.state || null,
      hint: (() => {
        const node = document.querySelector("[data-a01-hint]");
        return node && !node.hidden ? node.textContent.trim() : "";
      })(),
    },
  });
})()"""

FORM_DATA = """(() => {
  const form = %(form)s;
  const data = new FormData(form);
  const entries = [];
  for (const [key, value] of data.entries()) entries.push([key, typeof value === "string" ? value : value.name]);
  return JSON.stringify(entries);
})()"""


def new_attempt(tab, port):
    """在真实浏览器里点「开始实训」，返回新账套的编辑页路径。"""
    tab.goto(f"http://127.0.0.1:{port}/practice/cases/")
    tab.eval("""(() => {
      const form = document.querySelector("form.sp-start-form");
      if (!form) throw new Error("no start form");
      form.requestSubmit(form.querySelector("button"));
      return true;
    })()""")
    tab.wait_event("Page.loadEventFired", timeout=30)
    tab.settle(0.4)
    return tab.eval("location.pathname")


def fill(tab, rows, typing=True):
    """真实输入：聚焦字段后用 Input.insertText 输入，触发 input 事件。"""
    for code, memo, debit_account, amount, credit_account in rows:
        tab.eval(f"""(() => {{
          const entry = document.getElementById("voucher-{code}");
          entry.scrollIntoView({{block: "center"}});
          return true;
        }})()""")
        if typing:
            for name, value in ((f"{code}-memo", memo), (f"{code}-debit_amount", amount),
                                (f"{code}-credit_amount", amount)):
                tab.eval(f"""(() => {{
                  const node = document.querySelector('input[name="{name}"]');
                  node.focus();
                  node.value = "";
                  return true;
                }})()""")
                tab.type_text(value)
            for name, value in ((f"{code}-debit_account", debit_account),
                                (f"{code}-credit_account", credit_account)):
                tab.eval(f"""(() => {{
                  const node = document.querySelector('select[name="{name}"]');
                  node.value = {json.dumps(value)};
                  node.dispatchEvent(new Event("change", {{bubbles: true}}));
                  return true;
                }})()""")
        else:
            tab.eval(f"""(() => {{
              const entry = document.getElementById("voucher-{code}");
              entry.querySelector('input[name$="-memo"]').value = {json.dumps(memo)};
              entry.querySelector('input[name$="-debit_amount"]').value = {json.dumps(amount)};
              entry.querySelector('input[name$="-credit_amount"]').value = {json.dumps(amount)};
              entry.querySelector('select[name$="-debit_account"]').value = {json.dumps(debit_account)};
              entry.querySelector('select[name$="-credit_account"]').value = {json.dumps(credit_account)};
              entry.querySelector("input").dispatchEvent(new Event("input", {{bubbles: true}}));
              return true;
            }})()""")


def clear(tab):
    tab.eval("""(() => {
      for (const node of document.querySelectorAll('input[name$="_amount"]')) {
        node.value = "";
        node.dispatchEvent(new Event("input", {bubbles: true}));
      }
      for (const node of document.querySelectorAll('input[name$="-memo"]')) node.value = "";
      return true;
    })()""")


def log(message):
    print(message, flush=True)


def capture(tab, name, label, width, height, extra=None, full=True):
    log(f"    capture {name}-{label}")
    info = tab.json(METRICS)
    tab.settle(0.15)
    target = SHOTS / f"{name}-{label}.png"
    # 超长文本态整页高度可达上万像素，整页截图会让渲染进程长时间占用，
    # 因此该状态只截视口，横向溢出与裁切由几何断言覆盖。
    tab.shot(str(target), full=full and info.get("contentHeight", 0) < 6000)
    info["shot"] = target.name
    info["sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
    info["label"] = label
    tab.viewport(width, height)
    if extra:
        info.update(extra)
    return info


def run_entry(tab, port, entry, session):
    data = {"entry": entry, "viewports": {}, "amounts": {}, "payload": {}}
    cookie = login(port, "demo_student03" if entry == "practice" else "demo_student01")
    set_session(tab, cookie[0], cookie[1])
    path = new_attempt(tab, port) if entry == "practice" else "/tasks/1/vouchers/"
    data["path"] = path
    form_expr = ('document.getElementById("practice-draft")' if entry == "practice"
                 else '[...document.forms].find(f => f.querySelector(\'button[name="action"]\'))')

    for width, height in VIEWPORTS:
        tab.viewport(width, height)
        log(f"  viewport {width}: goto")
        tab.goto(f"http://127.0.0.1:{port}{path}")
        log(f"  viewport {width}: clear")
        clear(tab)
        tab.settle(0.2)
        blank = capture(tab, f"visual-{entry}-{width}", "blank", width, height)
        data["viewports"][f"{width}-blank"] = blank

        log(f"  viewport {width}: fill")
        fill(tab, ROWS, typing=True)
        tab.settle(0.3)
        filled = capture(tab, f"visual-{entry}-{width}", "filled", width, height)
        data["viewports"][f"{width}-filled"] = filled

        # 长文本态
        tab.eval("""(() => {
          const entry = document.querySelector(".a01-entry");
          entry.querySelector('input[name$="-memo"]').value = "长摘要测试".repeat(24).slice(0, 120);
          entry.querySelector('input[name$="-memo"]').dispatchEvent(new Event("input", {bubbles: true}));
          const business = entry.querySelector(".a01-doc-business");
          business.textContent = "超长业务说明".repeat(40);
          return true;
        })()""")
        tab.settle(0.2)
        data["viewports"][f"{width}-long"] = capture(tab, f"visual-{entry}-{width}", "long", width, height, full=False)

        # 非法金额态
        tab.goto(f"http://127.0.0.1:{port}{path}")
        clear(tab)
        tab.eval(f"""(() => {{
          const node = document.querySelector('input[name$="-debit_amount"]');
          node.focus();
          node.value = {json.dumps(INVALID_INPUT[entry])};
          node.dispatchEvent(new Event("input", {{bubbles: true}}));
          return true;
        }})()""")
        tab.settle(0.2)
        data["viewports"][f"{width}-invalid"] = capture(tab, f"visual-{entry}-{width}", "invalid", width, height)

        # 焦点态：键盘 Tab 进入金额框，才会命中 :focus-visible 焦点环
        tab.eval("""(() => {
          const node = document.querySelector('input[name$="-memo"]');
          node.focus();
          return true;
        })()""")
        tab.press_tab()
        tab.press_tab()
        tab.settle(0.15)
        focus_ring = tab.json("""JSON.stringify((() => {
          const node = document.activeElement;
          const style = getComputedStyle(node);
          return {name: node.name, outlineStyle: style.outlineStyle, outlineWidth: style.outlineWidth,
                  focusVisible: node.matches(":focus-visible")};
        })())""")
        data["viewports"][f"{width}-focus"] = capture(
            tab, f"visual-{entry}-{width}", "focus", width, height, {"focusRing": focus_ring})

    # 金额状态与载荷隔离（1366）
    tab.viewport(1366, 768)
    tab.goto(f"http://127.0.0.1:{port}{path}")
    clear(tab)
    tab.settle(0.2)
    baseline_payload = tab.json(FORM_DATA % {"form": form_expr})
    cases = [
        ("empty", "", ""),
        ("debit-only", "600", ""),
        ("credit-only", "", "600"),
        ("integer", "600", "600"),
        ("two-decimals", "600.25", "600.25"),
        ("precision", "0.10", "0.20"),
        ("zero", "0", "0"),
        ("negative", "-600", "-600"),
        ("letters", "abc", "600"),
        ("three-decimals", "600.255", "600.255"),
        ("scientific", "1e3", "1e3"),
        ("thousands", "1,234.50", "1,234.50"),
        ("max", "99999999.99", "99999999.99"),
        ("over-max", "100000000", "100000000"),
    ]
    for name, debit, credit in cases:
        tab.eval(f"""(() => {{
          const debit = document.querySelector('input[name$="-debit_amount"]');
          const credit = document.querySelector('input[name$="-credit_amount"]');
          debit.value = {json.dumps(debit)};
          credit.value = {json.dumps(credit)};
          window.__accepted = [debit.value, credit.value];
          debit.dispatchEvent(new Event("input", {{bubbles: true}}));
          credit.dispatchEvent(new Event("input", {{bubbles: true}}));
          return true;
        }})()""")
        tab.settle(0.12)
        state = tab.json("""JSON.stringify((() => {
          const debit = document.querySelector('input[name$="-debit_amount"]');
          const credit = document.querySelector('input[name$="-credit_amount"]');
          const badge = document.querySelector("[data-a01-balance]");
          return {
            debitValue: debit.value, creditValue: credit.value,
            accepted: window.__accepted,
            widgetType: debit.type,
            badgeState: badge.dataset.state || null, badgeText: badge.textContent.trim(),
            debit: document.querySelector('[data-a01-total="debit"]').textContent.trim(),
            credit: document.querySelector('[data-a01-total="credit"]').textContent.trim(),
            diff: document.querySelector('[data-a01-total="diff"]').textContent.trim(),
            diffState: document.querySelector('[data-a01-total="diff"]').dataset.state || null,
            hint: (() => { const n = document.querySelector("[data-a01-hint]");
                           return n && !n.hidden ? n.textContent.trim() : ""; })(),
            ariaInvalid: debit.getAttribute("aria-invalid"),
            errorFlag: debit.dataset.a01Error || null,
          };
        })())""")
        # 展示层是否改写输入：与「赋值后 DOM 实际接受的值」比对。
        # type=number 控件在赋值阶段就会丢掉非数字字符，这属于控件约束，不是展示层行为。
        state["inputKept"] = (state["debitValue"] == state["accepted"][0]
                              and state["creditValue"] == state["accepted"][1])
        state["widgetRejected"] = [state["accepted"][0] != debit, state["accepted"][1] != credit]
        data["amounts"][name] = state

    # 多笔差额抵消
    tab.eval("""(() => {
      const set = (index, debit, credit) => {
        const entries = [...document.querySelectorAll(".a01-entry")];
        const node = entries[index];
        const d = node.querySelector('input[name$="-debit_amount"]');
        const c = node.querySelector('input[name$="-credit_amount"]');
        d.value = debit; c.value = credit;
        d.dispatchEvent(new Event("input", {bubbles: true}));
        c.dispatchEvent(new Event("input", {bubbles: true}));
      };
      set(0, "500", "600");
      set(1, "200", "100");
      set(2, "50", "50");
      return true;
    })()""")
    tab.settle(0.15)
    data["amounts"]["offset"] = tab.json("""JSON.stringify((() => ({
      badges: [...document.querySelectorAll("[data-a01-balance]")].map(n => ({state: n.dataset.state, text: n.textContent.trim()})),
      diff: document.querySelector('[data-a01-total="diff"]').textContent.trim(),
      diffState: document.querySelector('[data-a01-total="diff"]').dataset.state,
      hint: (() => { const n = document.querySelector("[data-a01-hint]");
                     return n && !n.hidden ? n.textContent.trim() : ""; })(),
    }))())""")
    data["viewports"]["1366-offset"] = capture(tab, f"visual-{entry}-1366", "offset", 1366, 768)

    payload = tab.json(FORM_DATA % {"form": form_expr})
    data["payload"] = {
        "before": baseline_payload,
        "after": payload,
        "same_keys": [row[0] for row in baseline_payload] == [row[0] for row in payload],
        "derived_keys": [row[0] for row in payload
                         if any(word in row[0] for word in ("total", "diff", "balance", "sum"))],
    }
    return data


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    chrome = Chrome(8122)
    report = {"entries": {}}
    try:
        tab = chrome.connect()
        for entry in ("practice", "task"):
            report["entries"][entry] = run_entry(tab, 8022, entry, None)
            print("done", entry, flush=True)
    finally:
        chrome.close()

    failures = []
    for entry, data in report["entries"].items():
        for key, shot in data["viewports"].items():
            if shot["overflow"] > 1:
                failures.append(f"{entry}/{key}: 横向溢出 {shot['overflow']}")
            if shot["h1count"] != 1:
                failures.append(f"{entry}/{key}: h1 数量 {shot['h1count']}")
            if shot["clipped"] or shot["overflowing"]:
                failures.append(f"{entry}/{key}: 裁切或溢出 {shot['clipped']} {shot['overflowing']}")
            if shot["visible"] != shot["inputs"]:
                failures.append(f"{entry}/{key}: 控件不可见 {shot['visible']}/{shot['inputs']}")
            ring = shot.get("focusRing")
            if ring and not ring.get("focusVisible"):
                failures.append(f"{entry}/{key}: 键盘焦点未命中 :focus-visible {ring}")
        for width, _ in VIEWPORTS:
            blank = data["viewports"][f"{width}-blank"]
            invalid = data["viewports"][f"{width}-invalid"]
            if blank["sha256"] == invalid["sha256"]:
                failures.append(f"{entry}/{width}: 非法金额截图与空白截图相同")
        blank = data["viewports"]["1366-blank"]
        filled = data["viewports"]["1366-filled"]
        if blank["sha256"] == filled["sha256"]:
            failures.append(f"{entry}: 空白与已填截图相同")
        if blank["values"] != ["", "", "", "", "", ""]:
            failures.append(f"{entry}: 空白态金额不为空 {blank['values']}")
        if not all(value == "600.00" or value == "2000.00" or value == "500.00" for value in filled["values"]):
            failures.append(f"{entry}: 已填态金额未保留 {filled['values']}")
        if filled["totals"]["diffState"] != "balanced":
            failures.append(f"{entry}: 已填态未判为平衡 {filled['totals']}")
        if not data["payload"]["same_keys"] or data["payload"]["derived_keys"]:
            failures.append(f"{entry}: 提交载荷字段发生变化")
        for name, state in data["amounts"].items():
            if not state.get("inputKept", True):
                failures.append(f"{entry}/{name}: 展示层改写了输入值")
    report["failures"] = failures
    (OUT / "visual.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    for entry, data in report["entries"].items():
        print(f"\n[{entry}] path={data['path']}")
        for key, shot in data["viewports"].items():
            print(f"  {key:16} overflow={shot['overflow']} inputs={shot['visible']}/{shot['inputs']} "
                  f"diff={shot['totals']['diff']}({shot['totals']['diffState']}) sha={shot['sha256'][:8]}")
        for name, state in data["amounts"].items():
            if "badgeState" not in state:
                print(f"  amount {name:14} {json.dumps(state, ensure_ascii=False)}")
                continue
            print(f"  amount {name:14} badge={state['badgeState']}/{state['badgeText']!r} "
                  f"diff={state['diff']}({state['diffState']}) kept={state['inputKept']} "
                  f"widget={state['widgetType']} rejected={state['widgetRejected']}")
    print("\n失败", len(failures))
    for item in failures:
        print("  -", item)


if __name__ == "__main__":
    main()
