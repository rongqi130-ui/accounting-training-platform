"""Summarise the A4 performance matrix and compare it with the A3 baseline."""
import json
import statistics
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
EVID = Path(r"E:\software\kuaiji\DATA-evidence\DATA-07\A4")
A3_BASELINE = {50: 4629, 100: 9480}
DATA06_BASELINE = {50: 6890, 100: 12623}


def load():
    rows = []
    for path in sorted(EVID.glob("perf-n*-r*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        processes = int(path.name.split("-")[1][1:])
        for level in data["levels"]:
            rows.append({"processes": processes, "file": path.name, "level": level["level"],
                         "requests": level["requests"], "failed": level["failed"],
                         "error_rate": level["error_rate"], "mean_ms": level["mean_ms"],
                         "p50_ms": level["p50_ms"], "p95_ms": level["p95_ms"],
                         "p99_ms": level["p99_ms"], "max_ms": level["max_ms"], "rps": level["rps"]})
    return rows


def median(values):
    return round(statistics.median(values), 1) if values else None


def main():
    rows = load()
    summary = {}
    for processes in sorted({row["processes"] for row in rows}):
        summary[processes] = {}
        for level in sorted({row["level"] for row in rows}):
            group = [r for r in rows if r["processes"] == processes and r["level"] == level]
            if not group:
                continue
            summary[processes][level] = {
                "reps": len(group), "requests_median": median([g["requests"] for g in group]),
                "mean_ms": median([g["mean_ms"] for g in group]),
                "p50_ms": median([g["p50_ms"] for g in group]),
                "p95_ms": median([g["p95_ms"] for g in group]),
                "p99_ms": median([g["p99_ms"] for g in group]),
                "max_ms": median([g["max_ms"] for g in group]),
                "rps": median([g["rps"] for g in group]),
                "error_rate_max": max(g["error_rate"] for g in group),
            }
    (EVID / "matrix-summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    lines = ["# A4-05 性能对照（中位数口径）", "",
             "测试入口统一为 Nginx 18080，31 端点、6 万级数据、30 秒/档、预热 8 秒，每档 3 次。", "",
             "| 进程 | 并发 | 请求数 | P50 ms | P95 ms | P99 ms | 最大 ms | RPS | 错误率 |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for processes, levels in summary.items():
        for level, row in levels.items():
            lines.append(f"| {processes} | {level} | {row['requests_median']:.0f} | {row['p50_ms']:.0f} | "
                         f"{row['p95_ms']:.0f} | {row['p99_ms']:.0f} | {row['max_ms']:.0f} | "
                         f"{row['rps']:.1f} | {row['error_rate_max']:.2f}% |")
    lines += ["", "## 与历史基线对照", "",
              "| 指标 | A3 单进程直连 | DATA-06 历史 | A4 1 进程经 Nginx | A4 2 进程 | A4 4 进程 |",
              "| --- | --- | --- | --- | --- | --- |"]
    for level in (50, 100):
        cells = []
        for processes in sorted(summary):
            row = summary[processes].get(level)
            cells.append(f"{row['p95_ms']:.0f} ms" if row else "-")
        lines.append(f"| {level} 并发 P95 | {A3_BASELINE[level]} ms | {DATA06_BASELINE[level]} ms | "
                     + " | ".join(cells) + " |")
    targets = {20: 1500, 50: 3000, 100: 5000}
    lines += ["", "## 目标达成（2 进程推荐档位）", "", "| 并发 | 目标 P95 | 实测 P95 | 结论 |", "| --- | --- | --- | --- |"]
    for level, target in targets.items():
        row = summary.get(2, {}).get(level)
        if row:
            verdict = "达标" if row["p95_ms"] <= target else "未达标"
            lines.append(f"| {level} | ≤{target} ms | {row['p95_ms']:.0f} ms | {verdict} |")
    (EVID / "performance-comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
