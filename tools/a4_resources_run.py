"""Run the A4 resource probe alongside a fixed 50-user load for each deployment size."""
import json
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
EVID = Path(r"E:\software\kuaiji\DATA-evidence\DATA-07\A4")
A3 = Path(r"E:\software\kuaiji\DATA-evidence\DATA-07\A3")
PYTHON = Path(r"E:\software\kuaiji\accounting-training-platform\.venv\Scripts\python.exe")


def run(configs):
    for processes in configs:
        cluster = subprocess.run([str(PYTHON), str(BASE / "tools/a4_stack.py"), "cluster",
                                  "--processes", str(processes)], capture_output=True, text=True, timeout=300)
        if cluster.returncode:
            raise SystemExit(cluster.stdout + cluster.stderr)
        out = EVID / f"resource-n{processes}.json"
        load = subprocess.Popen([
            str(PYTHON), str(A3 / "a3_load.py"), "--base", "http://127.0.0.1:18080",
            "--host", "127.0.0.1", "--port", "18080",
            "--ids", str(A3 / "ids.json"), "--state", str(A3 / "env-env01" / "state.json"),
            "--levels", "50", "--duration", "25", "--warmup", "5",
            "--out", str(EVID / f"resource-load-n{processes}.json"),
        ], cwd=BASE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(6)
        probe = subprocess.run([str(PYTHON), str(BASE / "tools/a4_resource_probe.py"),
                                "--out", str(out), "--seconds", "25"], cwd=BASE,
                               capture_output=True, text=True, timeout=120)
        load.wait(timeout=300)
        print(f"n={processes} probe_rc={probe.returncode} {probe.stderr.strip()[:200]}", flush=True)


if __name__ == "__main__":
    run([int(x) for x in (sys.argv[1:] or ["1", "2", "4"])])
