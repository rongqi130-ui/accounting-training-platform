"""A4-03 failure recovery: kill one backend, verify service continuity, restart it."""
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR))
from tools.a4_stack import Stack, STATE_DIR, WEB_BASE_PORT, port_open  # noqa: E402

OUT = Path(r"E:\software\kuaiji\DATA-evidence\DATA-07\A4")
TARGET_INDEX = 2  # 18103


def hit(path="/login/"):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    start = time.perf_counter()
    try:
        with opener.open("http://127.0.0.1:18080" + path, timeout=30) as response:
            response.read()
            return response.status, round((time.perf_counter() - start) * 1000, 1)
    except urllib.error.HTTPError as exc:
        return exc.code, round((time.perf_counter() - start) * 1000, 1)
    except Exception as exc:  # noqa: BLE001
        return 0, round((time.perf_counter() - start) * 1000, 1)


def main():
    state = json.loads((STATE_DIR / "state.json").read_text(encoding="utf-8"))
    pids = state.get("web_pids") or []
    target_pid = pids[TARGET_INDEX]
    target_port = WEB_BASE_PORT + TARGET_INDEX
    report = {"target_port": target_port, "target_pid": target_pid, "before": [], "during": [], "after_restart": []}
    for _ in range(5):
        report["before"].append(hit())
    subprocess.run(["taskkill", "/PID", str(target_pid), "/F"], capture_output=True)
    for _ in range(60):
        if not port_open(target_port):
            break
        time.sleep(0.2)
    for _ in range(12):
        report["during"].append(hit())
    stack = Stack(4)
    stack.start_web(4)
    time.sleep(2)
    for _ in range(20):
        report["after_restart"].append(hit())
    state = json.loads((STATE_DIR / "state.json").read_text(encoding="utf-8"))
    report["pids_after"] = state.get("web_pids")
    report["port_open_after"] = port_open(target_port)
    bad_during = [s for s, _ in report["during"] if s != 200]
    bad_after = [s for s, _ in report["after_restart"] if s != 200]
    report["summary"] = {"during_errors": bad_during, "after_errors": bad_after}
    OUT.joinpath("recovery.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    print("during", report["during"])
    print("after", report["after_restart"])


if __name__ == "__main__":
    raise SystemExit(main())
