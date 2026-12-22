"""A4 performance matrix: 1/2/4 Waitress processes x 5 levels x 3 repetitions.

Reuses the A3 31-endpoint load generator and dataset; nginx is the public entry.
"""
import argparse
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
from tools.a4_stack import Stack, STATE_DIR, WEB_BASE_PORT, port_open, PUBLIC_PORT, PYTHON  # noqa: E402

A3 = Path(r"E:\software\kuaiji\DATA-evidence\DATA-07\A3")
EVID = Path(r"E:\software\kuaiji\DATA-evidence\DATA-07\A4")
NGINX = BASE / ".local-state" / "nginx" / "nginx-1.26.2" / "nginx.exe"
NGINX_PREFIX = STATE_DIR / "nginx"


def stop_web():
    for i in range(8):
        (STATE_DIR / f"web-{i}.stop").touch()
    for _ in range(120):
        if not any(port_open(WEB_BASE_PORT + i) for i in range(8)):
            return
        time.sleep(0.5)
    raise SystemExit("web instances did not stop")


def reload_nginx(stack):
    stack.write_nginx()
    if not port_open(PUBLIC_PORT):
        stack.start_nginx()
        return
    subprocess.run([str(NGINX), "-p", str(NGINX_PREFIX) + "\\", "-c", "conf/nginx.conf", "-s", "reload"],
                   cwd=NGINX.parent, timeout=30)
    time.sleep(1.5)


def run_load(n, rep, level_list, duration, warmup, out):
    pids = [str(p) for p in (json.loads((STATE_DIR / "state.json").read_text(encoding="utf-8")).get("web_pids") or []) if p]
    a3_state = json.loads((A3 / "env-env01" / "state.json").read_text(encoding="utf-8"))
    mysql_pid = str(json.loads((STATE_DIR / "state.json").read_text(encoding="utf-8")).get("mysql_pid") or "")
    cmd = [
        str(PYTHON), str(A3 / "a3_load.py"), "--base", f"http://127.0.0.1:{PUBLIC_PORT}",
        "--host", "127.0.0.1", "--port", str(PUBLIC_PORT),
        "--ids", str(A3 / "ids.json"), "--state", str(A3 / "env-env01" / "state.json"),
        "--levels", ",".join(str(x) for x in level_list),
        "--duration", str(duration), "--warmup", str(warmup),
        "--out", str(out), "--server-pid", ",".join(pids), "--mysql-pid", mysql_pid,
    ]
    log = out.with_suffix(".log")
    with log.open("wb") as fh:
        subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT, timeout=60 * 60, cwd=BASE)
    return json.loads(out.read_text(encoding="utf-8"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", default="1,2,4")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--duration", type=float, default=30)
    ap.add_argument("--warmup", type=float, default=8)
    ap.add_argument("--levels", default="1,10,20,50,100")
    args = ap.parse_args()
    levels = [int(x) for x in args.levels.split(",")]
    configs = [int(x) for x in args.configs.split(",")]
    results = []
    for n in configs:
        stop_web()
        stack = Stack(n)
        stack.start_web(n)
        reload_nginx(stack)
        time.sleep(2)
        for rep in range(1, args.reps + 1):
            out = EVID / f"perf-n{n}-r{rep}.json"
            print(f"run n={n} rep={rep}", flush=True)
            data = run_load(n, rep, levels, args.duration, args.warmup, out)
            for row in data["levels"]:
                results.append({"processes": n, "rep": rep, **row})
            (EVID / "matrix-partial.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    (EVID / "matrix-raw.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    summary = {}
    for n in configs:
        summary[n] = {}
        for lv in levels:
            rows = [r for r in results if r["processes"] == n and r["level"] == lv]
            summary[n][lv] = {
                "p95_median": statistics.median([r["p95_ms"] for r in rows]) if rows else None,
                "p50_median": statistics.median([r["p50_ms"] for r in rows]) if rows else None,
                "p99_median": statistics.median([r["p99_ms"] for r in rows]) if rows else None,
                "rps_median": statistics.median([r["rps"] for r in rows]) if rows else None,
                "error_rate_max": max([r["error_rate"] for r in rows]) if rows else None,
                "reps": len(rows),
            }
    (EVID / "matrix-summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
