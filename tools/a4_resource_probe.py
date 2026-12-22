"""Sample CPU/RSS of the isolated stack plus MySQL connection counters.

The A3 load generator's own sampler reports cpu=0 for elevated processes on this
Windows host, so A4 measures resources independently: process CPU time is read
through the Win32 API and MySQL counters through the application account.
"""
import argparse
import ctypes
import ctypes.wintypes as wt
import json
import time
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
STATE = BASE / ".local-state" / "a4" / "state.json"
A3_STATE = Path(r"E:\software\kuaiji\DATA-evidence\DATA-07\A3\env-env01\state.json")

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


def process_sample(pid):
    handle = kernel32.OpenProcess(0x1000 | 0x0010, False, pid)  # QUERY_LIMITED_INFORMATION | VM_READ
    if not handle:
        return None
    try:
        creation, exit_, kernel, user = wt.FILETIME(), wt.FILETIME(), wt.FILETIME(), wt.FILETIME()
        if not kernel32.GetProcessTimes(handle, ctypes.byref(creation), ctypes.byref(exit_),
                                        ctypes.byref(kernel), ctypes.byref(user)):
            return None
        cpu = (kernel.dwHighDateTime << 32 | kernel.dwLowDateTime) / 1e7 + \
              (user.dwHighDateTime << 32 | user.dwLowDateTime) / 1e7
        counters = PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(counters)
        if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            return None
        return {"cpu_s": cpu, "rss_mb": counters.WorkingSetSize / 1048576}
    finally:
        kernel32.CloseHandle(handle)


def mysql_status(state):
    import pymysql
    conn = pymysql.connect(host="127.0.0.1", port=state["port"], user=state["user"],
                           password=state["password"], database=state["database"],
                           connect_timeout=3, read_timeout=5)
    try:
        with conn.cursor() as cur:
            cur.execute("SHOW GLOBAL STATUS WHERE Variable_name IN "
                        "('Threads_connected','Threads_running','Slow_queries','Innodb_row_lock_waits',"
                        "'Innodb_row_lock_time_avg','Aborted_connects','Max_used_connections')")
            return {name: int(value) for name, value in cur.fetchall()}
    finally:
        conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seconds", type=float, default=30)
    ap.add_argument("--interval", type=float, default=1)
    args = ap.parse_args()
    stack = json.loads(STATE.read_text(encoding="utf-8"))
    env = json.loads(A3_STATE.read_text(encoding="utf-8"))
    db = {"port": env["port"], "user": env["user"], "password": env["password"], "database": env["database"]}
    pids = [int(p) for p in stack.get("web_pids") or []]
    pids.append(int(stack["mysql_pid"]))
    previous, samples, errors = {}, [], []
    deadline = time.monotonic() + args.seconds
    while time.monotonic() < deadline:
        row = {"t": round(time.time(), 3), "proc": {}}
        for pid in pids:
            sample = process_sample(pid)
            if sample is None:
                continue
            old = previous.get(pid)
            if old:
                row["proc"][str(pid)] = {
                    "cpu_pct": round((sample["cpu_s"] - old["cpu_s"]) / args.interval * 100, 1),
                    "rss_mb": round(sample["rss_mb"], 1),
                }
            previous[pid] = sample
        try:
            row["mysql"] = mysql_status(db)
        except Exception as exc:  # keep sampling even if one probe fails
            errors.append(str(exc))
        if row["proc"]:
            samples.append(row)
        time.sleep(args.interval)
    Path(args.out).write_text(json.dumps({"samples": samples, "errors": errors[:3]}, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
