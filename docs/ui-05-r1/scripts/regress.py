"""既有页面回归：基线树与修复树在同一份数据、同一视口下逐像素对比。

13 个页面（学生 10 + 教师 3），隐藏时间戳并停用动画后整页截图，再用 Pillow 比对。
"""
import hashlib
import json
import sys
from pathlib import Path

from PIL import Image, ImageChops

sys.path.insert(0, str(Path(__file__).parent))
from cdp import Chrome, login, set_session  # noqa: E402

OUT = Path(r"E:/software/kuaiji/ui05r1-evidence/evidence")
SHOTS = Path(r"E:/software/kuaiji/ui05r1-evidence/shots")
WIDTH, HEIGHT = 1366, 768

STABLE = """(() => {
  const style = document.createElement("style");
  style.textContent = "*{animation:none!important;transition:none!important;caret-color:transparent!important}";
  document.head.append(style);
  let masked = 0;
  for (const node of document.querySelectorAll("body *")) {
    if (node.children.length === 0 && /[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}/.test(node.textContent || "")) {
      node.style.visibility = "hidden";
      masked += 1;
    }
  }
  return masked;
})()"""

INFO = """(() => ({
  path: location.pathname,
  title: document.title,
  h1: document.querySelector("h1") ? document.querySelector("h1").textContent.trim() : null,
  h1count: document.querySelectorAll("h1").length,
  overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  tables: document.querySelectorAll("table").length,
  rows: document.querySelectorAll("tbody tr").length,
  navCurrent: [...document.querySelectorAll('[aria-current="page"]')].map(n => n.textContent.trim()),
}))()"""

STUDENT = [
    ("dashboard", "/", "demo_student01"),
    ("practice-home", "/practice/", "demo_student01"),
    ("practice-catalog", "/practice/cases/", "demo_student01"),
    ("practice-history", "/practice/history/", "demo_student01"),
    ("practice-mistakes", "/practice/mistakes/", "demo_student01"),
    ("practice-result", "/practice/1/result/", "demo_student01"),
    ("practice-mistake-detail", "/practice/mistakes/2/", "demo_student02"),
    ("task-detail", "/tasks/1/", "demo_student01"),
    ("b01-task", "/tasks/7/", "demo_student01"),
    ("b01-payment", "/tasks/7/payment/", "demo_student01"),
]
TEACHER = [
    ("teacher-dashboard", "/", "demo_teacher"),
    ("teacher-classroom", "/classes/1/", "demo_teacher"),
    ("teacher-scoring-test", "/tasks/1/", "demo_teacher"),
]


def capture(tree, port):
    chrome = Chrome(port + 200)
    rows = {}
    try:
        tab = chrome.connect()
        tab.viewport(WIDTH, HEIGHT)
        for role, pages in (("student", STUDENT), ("teacher", TEACHER)):
            sessions = {}
            for label, path, user in pages:
                if user not in sessions:
                    sessions[user] = login(port, user)
                cookie = sessions[user]
                set_session(tab, cookie[0], cookie[1])
                tab.goto(f"http://127.0.0.1:{port}{path}")
                masked = tab.eval(STABLE)
                tab.settle(0.2)
                info = tab.json(f"JSON.stringify({INFO})")
                info["masked"] = masked
                info["label"] = label
                info["role"] = role
                shot = SHOTS / f"regress-{tree}-{label}-{WIDTH}x{HEIGHT}.png"
                tab.shot(str(shot))
                info["shot"] = shot.name
                info["sha256"] = hashlib.sha256(shot.read_bytes()).hexdigest()
                rows[label] = info
    finally:
        chrome.close()
    return rows


def diff(baseline_shot, fix_shot):
    left = Image.open(baseline_shot).convert("RGB")
    right = Image.open(fix_shot).convert("RGB")
    if left.size != right.size:
        return {"size": [list(left.size), list(right.size)], "pixels": None}
    box = ImageChops.difference(left, right).getbbox()
    if box is None:
        return {"size": [list(left.size), list(right.size)], "pixels": 0}
    delta = ImageChops.difference(left, right)
    pixels = sum(1 for value in delta.convert("L").getdata() if value)
    return {"size": [list(left.size), list(right.size)], "pixels": pixels, "box": list(box)}


def main():
    OUT.mkdir(exist_ok=True)
    SHOTS.mkdir(exist_ok=True)
    trees = {}
    for tree, port in (("baseline", 8020), ("fix", 8022)):
        trees[tree] = capture(tree, port)
        print("captured", tree, flush=True)

    report = {"pages": {}, "failures": []}
    for label, base in trees["baseline"].items():
        fixed = trees["fix"][label]
        pair = diff(SHOTS / base["shot"], SHOTS / fixed["shot"])
        same_meta = all(base[key] == fixed[key] for key in ("path", "title", "h1", "h1count", "tables", "rows", "navCurrent"))
        report["pages"][label] = {
            "path": base["path"], "baseline": base, "fix": fixed,
            "pixels": pair["pixels"], "size": pair["size"], "box": pair.get("box"),
            "meta_same": same_meta,
        }
        if pair["pixels"] != 0:
            report["failures"].append(f"{label}: 像素差异 {pair['pixels']}")
        if not same_meta:
            report["failures"].append(f"{label}: 结构信息不一致")
        if fixed["h1count"] != 1 or fixed["overflow"] > 1:
            report["failures"].append(f"{label}: 单 h1 或横向溢出异常")

    path = OUT / "regress.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    for label, row in report["pages"].items():
        print(f"{label:26} pixels={row['pixels']} meta_same={row['meta_same']} "
              f"h1={row['fix']['h1']!r} rows={row['fix']['rows']}")
    print("失败", len(report["failures"]))
    for item in report["failures"]:
        print("  -", item)


if __name__ == "__main__":
    main()
