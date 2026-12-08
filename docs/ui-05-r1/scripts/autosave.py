"""UI-05-R1 自动保存八态与冲突/恢复真实浏览器回归。

覆盖 saved / dirty / saving / failed / invalid / conflict / recovery / completed，
以及失败重试、双标签页冲突、两种恢复路径与历史本机草稿恢复。
"""
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from cdp import Chrome, login, set_session  # noqa: E402

PORT = 8022
ROOT = Path(r"E:/software/kuaiji/ui05r1-evidence")
SHOTS = ROOT / "shots" / "autosave"
OUT = ROOT / "evidence"
ROWS = [
    ("A01-01", "行政部门购买办公用品，通过银行支付", "6602", "600.00", "1002"),
    ("A01-02", "完成主营业务服务，收到银行转账", "1002", "2000.00", "6001"),
    ("A01-03", "从银行提取备用现金", "1001", "500.00", "1002"),
]

STATUS = """JSON.stringify((() => {
  const status = document.getElementById("draft-status");
  const form = document.getElementById("practice-draft");
  const fields = [...form.querySelectorAll("input:not([type=hidden]), select")].filter(n => n.name);
  const shown = id => { const node = document.getElementById(id); return node ? !node.hidden : null; };
  return {
    state: status.dataset.state,
    text: status.textContent.trim(),
    retry: shown("draft-retry"), review: shown("draft-review"),
    restore: shown("draft-restore"), useServer: shown("draft-use-server"),
    compare: shown("draft-compare"), result: shown("draft-result"),
    disabled: fields.every(node => node.disabled),
    revision: form.elements.revision.value,
    values: fields.map(node => node.value),
    differences: [...document.querySelectorAll("#draft-differences li")].map(n => n.textContent.trim()),
    localKeys: Object.keys(localStorage).filter(k => k.startsWith("practice-draft:")).length,
  };
})())"""


def log(message):
    print(message, flush=True)


def set_value(tab, selector, value):
    tab.eval(f"""(() => {{
      const node = document.querySelector({json.dumps(selector)});
      node.focus();
      node.value = {json.dumps(value)};
      node.dispatchEvent(new Event("input", {{bubbles: true}}));
      node.dispatchEvent(new Event("change", {{bubbles: true}}));
      return true;
    }})()""")


def snapshot(tab, label):
    info = tab.json(STATUS)
    info["label"] = label
    target = SHOTS / f"autosave-{label}.png"
    tab.shot(str(target), full=False)
    info["shot"] = target.name
    info["sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
    log(f"  {label:22} state={info['state']:9} retry={info['retry']} "
        f"review={info['review']} restore={info['restore']} rev={info['revision']}")
    return info


def wait_state(tab, expected, timeout=12):
    deadline = time.time() + timeout
    seen = []
    while time.time() < deadline:
        info = tab.json(STATUS)
        seen.append(info["state"])
        if info["state"] == expected:
            return info
        time.sleep(0.12)
    raise RuntimeError(f"等待状态 {expected} 超时，实际经历 {sorted(set(seen))}")


def new_attempt(tab):
    tab.goto(f"http://127.0.0.1:{PORT}/practice/cases/")
    tab.eval("""(() => {
      const form = document.querySelector("form.sp-start-form");
      form.requestSubmit(form.querySelector("button"));
      return true;
    })()""")
    tab.wait_event("Page.loadEventFired", timeout=30)
    tab.settle(0.5)
    return tab.eval("location.pathname")


def fill_all(tab):
    for code, memo, debit_account, amount, credit_account in ROWS:
        set_value(tab, f'input[name="{code}-memo"]', memo)
        set_value(tab, f'select[name="{code}-debit_account"]', debit_account)
        set_value(tab, f'input[name="{code}-debit_amount"]', amount)
        set_value(tab, f'select[name="{code}-credit_account"]', credit_account)
        set_value(tab, f'input[name="{code}-credit_amount"]', amount)


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    report = {"checks": [], "failures": []}

    def check(name, ok, detail):
        report["checks"].append({"check": name, "ok": bool(ok), "detail": detail})
        if not ok:
            report["failures"].append(f"{name}: {detail}")
        log(("PASS " if ok else "FAIL ") + f"{name} — {detail}")

    chrome = Chrome(8123)
    try:
        tab = chrome.connect()
        cookie = login(PORT, "demo_student03")
        set_session(tab, cookie[0], cookie[1])
        path = new_attempt(tab)
        url = f"http://127.0.0.1:{PORT}{path}"
        report["path"] = path
        log(f"attempt {path}")

        # 1. saved：初始加载
        tab.goto(url)
        initial = snapshot(tab, "01-saved")
        check("S1 初始为已保存", initial["state"] == "saved" and not initial["retry"], initial["state"])

        # 2. dirty：输入后立即进入未保存
        set_value(tab, 'input[name="A01-01-memo"]', "自动保存状态检查")
        dirty = snapshot(tab, "02-dirty")
        check("S2 输入后为未保存", dirty["state"] == "dirty", dirty["state"])

        # 3. saving：加大网络延迟让保存中状态可观测
        tab.call("Network.emulateNetworkConditions", offline=False, latency=3000,
                 downloadThroughput=-1, uploadThroughput=-1)
        set_value(tab, 'input[name="A01-01-memo"]', "自动保存状态检查 saving")
        saving = wait_state(tab, "saving", timeout=6)
        shot_saving = snapshot(tab, "03-saving")
        tab.call("Network.emulateNetworkConditions", offline=False, latency=0,
                 downloadThroughput=-1, uploadThroughput=-1)
        saved = wait_state(tab, "saved", timeout=20)
        shot_saved = snapshot(tab, "04-saved-after-edit")
        check("S3 保存中状态可见", saving["state"] == "saving", shot_saving["text"])
        check("S4 保存成功后为已保存且版本递增",
              saved["state"] == "saved" and int(saved["revision"]) > int(initial["revision"]),
              f"rev {initial['revision']}→{saved['revision']}")

        # 4. invalid：小数位超限，服务端拒绝
        set_value(tab, 'input[name="A01-01-debit_amount"]', "600.255")
        invalid = wait_state(tab, "invalid", timeout=12)
        shot_invalid = snapshot(tab, "05-invalid")
        check("S5 服务端拒绝时提示非法并给出重试",
              invalid["state"] == "invalid" and shot_invalid["retry"], shot_invalid["text"])

        # 5. failed：阻断自动保存请求
        tab.call("Network.setBlockedURLs", urls=["*autosave*"])
        set_value(tab, 'input[name="A01-01-debit_amount"]', "600")
        set_value(tab, 'input[name="A01-01-memo"]', "自动保存状态检查 failed")
        failed = wait_state(tab, "failed", timeout=20)
        shot_failed = snapshot(tab, "06-failed")
        check("S6 请求失败时提示失败并保留重试",
              failed["state"] == "failed" and shot_failed["retry"], shot_failed["text"])
        tab.call("Network.setBlockedURLs", urls=[])
        tab.click_selector("#draft-retry")
        recovered = wait_state(tab, "saved", timeout=20)
        shot_retry = snapshot(tab, "07-retry-saved")
        check("S7 重试后保存成功", recovered["state"] == "saved", shot_retry["text"])

        # 6. conflict：两个标签页同一账套
        second = chrome.new_tab(url)
        second.wait_event("Page.loadEventFired", timeout=30)
        second.settle(0.6)
        base = snapshot(second, "08-second-tab")
        set_value(tab, 'input[name="A01-01-memo"]', "甲标签页写入")
        first_saved = wait_state(tab, "saved", timeout=20)
        set_value(second, 'input[name="A01-01-memo"]', "乙标签页写入")
        conflict = wait_state(second, "conflict", timeout=20)
        shot_conflict = snapshot(second, "09-conflict")
        check("S8 双标签页写入产生冲突",
              conflict["state"] == "conflict" and shot_conflict["review"],
              f"rev {base['revision']}→{first_saved['revision']}，{shot_conflict['text'][:24]}")

        # 冲突后路径一：加载服务器草稿
        second.click_selector("#draft-review")
        second.wait_event("Page.loadEventFired", timeout=30)
        second.settle(0.6)
        after_review = snapshot(second, "10-conflict-review")
        # 冲突提示要求「加载服务器草稿后选择如何继续」，因此重新加载后仍会停在本机草稿的
        # 恢复态，由用户显式选择保留服务器版本或继续本机版本。
        check("S9 加载服务器草稿后进入恢复态并列出差异",
              after_review["state"] == "recovery" and after_review["useServer"]
              and after_review["differences"],
              f"{after_review['state']} 差异 {len(after_review['differences'])} 项")
        second.click_selector("#draft-use-server")
        second.settle(0.4)
        after_keep = wait_state(second, "saved", timeout=20)
        shot_keep_conflict = snapshot(second, "10b-conflict-keep-server")
        check("S9b 冲突后保留服务器草稿显示服务器内容",
              after_keep["state"] == "saved" and after_keep["values"][0] == "甲标签页写入",
              f"memo={after_keep['values'][0]!r}")

        def server_write(text):
            """用一个重新加载过的标签页写入服务器，确保它持有最新版本。"""
            tab.goto(url)
            tab.settle(0.5)
            set_value(tab, 'input[name="A01-01-memo"]', text)
            return wait_state(tab, "saved", timeout=20)

        # 7. recovery：本机草稿版本落后于服务器
        third = chrome.new_tab(url)
        third.wait_event("Page.loadEventFired", timeout=30)
        third.settle(0.6)
        third.call("Network.setBlockedURLs", urls=["*autosave*"])
        set_value(third, 'input[name="A01-01-memo"]', "本机草稿内容")
        third_failed = wait_state(third, "failed", timeout=20)
        local_keys = third_failed["localKeys"]
        server_write("服务器新内容")
        third.call("Network.setBlockedURLs", urls=[])
        third.goto(url)
        recovery = wait_state(third, "recovery", timeout=20)
        shot_recovery = snapshot(third, "11-recovery")
        check("S10 版本落后时进入恢复态并禁用表单",
              recovery["state"] == "recovery" and shot_recovery["disabled"]
              and shot_recovery["restore"] and shot_recovery["useServer"] and shot_recovery["compare"],
              f"disabled={shot_recovery['disabled']} 差异 {len(shot_recovery['differences'])} 项 "
              f"本机键 {local_keys}")

        # 恢复路径一：用本机草稿继续
        third.click_selector("#draft-restore")
        third.settle(0.4)
        restored = wait_state(third, "saved", timeout=20)
        shot_restore = snapshot(third, "12-restore-local")
        check("S11 用本机草稿继续后内容生效并保存",
              restored["state"] == "saved" and restored["values"][0] == "本机草稿内容"
              and not restored["disabled"],
              f"memo={restored['values'][0]!r} rev={restored['revision']}")

        # 恢复路径二：保留服务器草稿
        fourth = chrome.new_tab(url)
        fourth.wait_event("Page.loadEventFired", timeout=30)
        fourth.settle(0.6)
        fourth.call("Network.setBlockedURLs", urls=["*autosave*"])
        set_value(fourth, 'input[name="A01-01-memo"]', "将被放弃的本机草稿")
        wait_state(fourth, "failed", timeout=20)
        server_write("保留的服务器内容")
        fourth.call("Network.setBlockedURLs", urls=[])
        fourth.goto(url)
        wait_state(fourth, "recovery", timeout=20)
        fourth.click_selector("#draft-use-server")
        fourth.settle(0.4)
        kept = wait_state(fourth, "saved", timeout=20)
        shot_keep = snapshot(fourth, "13-keep-server")
        check("S12 保留服务器草稿后清除本机待保存内容",
              kept["state"] == "saved" and kept["values"][0] == "保留的服务器内容"
              and not kept["disabled"],
              f"memo={kept['values'][0]!r} 本机键 {kept['localKeys']}")

        # 8. completed：本页保持打开，另一标签页完成提交后再写入
        tab.goto(url)
        tab.settle(0.5)
        fill_all(tab)
        tab.settle(0.4)
        tab.click_selector('button[value="submit"]')
        tab.wait_event("Page.loadEventFired", timeout=40)
        tab.settle(0.8)
        completed_path = tab.eval("location.pathname")
        log(f"submitted → {completed_path}")
        set_value(second, 'input[name="A01-01-memo"]', "完成后写入")
        done = wait_state(second, "completed", timeout=20)
        shot_done = snapshot(second, "14-completed")
        check("S13 完成后未提交标签页提示已完成并给出结果入口",
              done["state"] == "completed" and shot_done["result"], shot_done["text"])

        second.goto(url)  # 已完成账套会重定向到结果页
        second.settle(0.5)
        report["after_submit_path"] = second.eval("location.pathname")
        status_after = second.eval("""(() => {
          const status = document.getElementById("draft-status");
          return status ? status.dataset.state : "no-editor";
        })()""")
        check("S14 提交后重新打开账套进入结果页且不再提供编辑",
              "/result/" in report["after_submit_path"] or status_after == "no-editor",
              f"path={report['after_submit_path']} status={status_after}")

        report["shots"] = sorted(p.name for p in SHOTS.glob("*.png"))
    finally:
        chrome.close()

    (OUT / "autosave.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"\n失败 {len(report['failures'])}")
    for item in report["failures"]:
        log("  - " + item)
    return 1 if report["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())
