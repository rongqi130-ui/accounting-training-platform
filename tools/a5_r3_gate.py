"""Offline acceptance gate for future A5-07-R3 real-stack result bundles.

Reads JSON only: no service launches, database connections or external traffic.
Checks completeness and internal consistency, not authenticity of provenance.
Raw evidence and independent review remain mandatory for actual acceptance.
"""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import re


LEVELS = {20: 1500, 50: 3000, 100: 5000}
EXPECTED = {(n, rep) for n in LEVELS for rep in range(1, 4)}
OPERATIONS = {
    "attempt_start": {302}, "dashboard": {200}, "edit_read": {200}, "autosave_enqueue": {202},
    "autosave_poll": {200, 202}, "expected_stale": {409},
    "submit_enqueue": {202}, "submit_poll": {200, 202},
    "result_read": {200}, "history_read": {200}, "expected_foreign": {404},
}


def finite_number(value, minimum=0):
    try:
        return type(value) in (float, int) and math.isfinite(value) and value >= minimum
    except OverflowError:
        return False


def integer(value, minimum=0):
    return type(value) is int and value >= minimum


def percentile(values, p):
    return sorted(values)[math.ceil(len(values) * p / 100) - 1]


def evaluate(bundle):
    issues = []
    summaries = []

    def need(condition, message):
        if not condition:
            issues.append(message)

    if not isinstance(bundle, dict):
        return {"pass": False, "issues": ["not an R3 result bundle"], "rounds": []}
    stack = bundle.get("stack")
    if not isinstance(stack, dict):
        return {"pass": False, "issues": ["real-stack provenance missing"], "rounds": []}
    namespace = stack.get("namespace")
    need(isinstance(namespace, str) and re.fullmatch(r"a507r3_[a-f0-9]{12}", namespace), "invalid isolation namespace")
    need(stack.get("database") == namespace and stack.get("database_engine") == "mysql"
         and stack.get("mysql_version") == "8.0.23", "wrong database profile")
    need(stack.get("transport") == "http-nginx-waitress" and stack.get("queue") == "kafka-real",
         "WSGI-direct or simulated Kafka is not real-stack evidence")
    need(stack.get("bind_host") == "127.0.0.1" and stack.get("fresh_synthetic_data") is True,
         "must be a fresh loopback synthetic fixture")
    need(stack.get("web_processes") == 2 and stack.get("threads_per_process") == 4
         and stack.get("consumer_processes") == 1, "wrong recommended capacity profile")
    ports = stack.get("ports", [])
    need(isinstance(ports, list) and len(ports) == 6 and all(integer(p, 29000) and p < 29100 for p in ports)
         and len(set(ports)) == 6, "six distinct reserved loopback service ports required")
    pids = stack.get("process_ids", [])
    need(isinstance(pids, list) and len(pids) == 6 and all(integer(p, 1) for p in pids)
         and len(set(pids)) == 6, "six distinct process IDs required")
    need(stack.get("consumer_group") == f"accounting.{namespace}.practice.draft.v1.writer", "wrong consumer group")
    need(bundle.get("poll_profile") == "browser" and bundle.get("confirmation_deadline_s") == 20,
         "browser backoff and original 20s deadline required")
    rounds = bundle.get("rounds", [])
    if not isinstance(rounds, list):
        return {"pass": False, "issues": issues + ["rounds missing"], "rounds": []}
    seen = set()
    all_attempts = set()
    all_commands = set()
    previous_end = None
    topics = {f"accounting.{namespace}.practice.draft.v1:0", f"accounting.{namespace}.teaching.task.v1:0"}
    for row in rounds:
        if not isinstance(row, dict):
            issues.append("invalid round")
            continue
        n, rep = row.get("users"), row.get("rep")
        if not integer(n, 1) or not integer(rep, 1) or (n, rep) not in EXPECTED or (n, rep) in seen:
            issues.append("invalid or duplicate round")
            continue
        seen.add((n, rep))
        prefix = f"{n}/r{rep}: "
        before_count = len(issues)

        def check(condition, message):
            need(condition, prefix + message)

        window = row.get("steady_window_s")
        check(finite_number(window, 30), "steady workload window <30s or missing")
        check(row.get("confirmation_timeouts") == 0 and row.get("unexpected_errors") == 0,
              "confirmation timeout or unexpected response")
        attempts = row.get("attempts")
        if not isinstance(attempts, list):
            attempts = []
        check(len(attempts) >= n, "insufficient independently read attempts")
        ids = set()
        actors = set()
        owners = {}
        expected_command_count = 0
        # Each object is the join of immutable generated fixture, actual MySQL
        # attempt, and actual command receipt after broker drain.
        for item in attempts:
            if not isinstance(item, dict):
                check(False, "invalid attempt record")
                continue
            aid, actor, command = item.get("attempt_id"), item.get("actor_id"), item.get("command_id")
            if not integer(aid, 1) or not integer(actor, 1) or not isinstance(command, str) or not re.fullmatch(
                r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", command
            ):
                check(False, "invalid attempt/actor/command identity")
                continue
            check(aid not in ids and aid not in all_attempts and command not in all_commands,
                  "reused attempt or command ID")
            ids.add(aid); actors.add(actor); all_commands.add(command)
            owners[aid] = actor
            expected_command_count += 1
            check(item.get("stored_actor_id") == actor and item.get("receipt_actor_id") == actor
                  and item.get("score") == 100 and item.get("revision") == 2 and item.get("completed") is True,
                  "wrong stored ownership/version/score/completion")
            memo = item.get("expected_memo")
            check(isinstance(memo, str) and memo.startswith(f"{namespace}-{aid}-") and memo == item.get("stored_memo"),
                  "wrong or missing fixture-specific voucher memo")
            fp = item.get("expected_fingerprint")
            check(isinstance(fp, str) and re.fullmatch(r"[a-f0-9]{64}", fp) and fp == item.get("receipt_fingerprint")
                  and item.get("receipt_error") == "", "incorrect receipt fingerprint or error")
        all_attempts.update(ids)
        check(len(actors) == n, "active actor count mismatch")
        check(row.get("receipt_count") == expected_command_count and row.get("rejected_messages") == 0
              and row.get("inactive_rows_changed") == 0, "receipt/rejected/inactive row mismatch")
        raw_requests = row.get("requests", [])
        if not isinstance(raw_requests, list):
            raw_requests = []
        latencies = []
        per_attempt = defaultdict(Counter)
        actor_spans = defaultdict(list)
        for req in raw_requests:
            if not isinstance(req, dict):
                check(False, "invalid HTTP sample")
                continue
            op, status, aid, actor, elapsed, started = (req.get(k) for k in
                ("operation", "status", "attempt_id", "actor_id", "elapsed_ms", "start_ms"))
            if not isinstance(op, str) or op not in OPERATIONS or type(status) is not int or status not in OPERATIONS[op] or not integer(aid, 1) or aid not in ids or not integer(actor, 1) or actor != owners[aid] or not finite_number(elapsed) or not finite_number(started):
                check(False, "unexpected/malformed HTTP sample")
                continue
            latencies.append(elapsed)
            per_attempt[aid][op, status] += 1
            actor_spans[actor].append((started, started + elapsed))
        if finite_number(window, 30):
            for actor in actors:
                span = actor_spans[actor]
                check(bool(span) and min(s for s, _ in span) <= 1000 and max(e for _, e in span) >= window * 1000 - 1000,
                      f"actor {actor} does not span the steady measurement window")
        for aid in ids:
            counts = per_attempt[aid]
            for op, allowed in OPERATIONS.items():
                required = 200 if op.endswith("_poll") else next(iter(allowed))
                check(counts[op, required] == 1, f"incomplete or duplicated lifecycle {aid}/{op}")
        p95 = percentile(latencies, 95) if latencies else None
        check(p95 is not None and p95 <= LEVELS[n], "mixed HTTP P95 threshold not met")
        # Fresh isolated topic partitions; both before and after must be fully
        # drained. Exact per-partition deltas catch missing or duplicate events.
        offsets = row.get("offsets")
        end_positions = {}
        if isinstance(offsets, dict) and set(offsets) == topics:
            for topic, sample in offsets.items():
                if not isinstance(sample, dict):
                    check(False, "invalid offset sample")
                    continue
                start, end, committed_start, committed_end = (sample.get(k) for k in
                    ("high_before", "high_after", "committed_before", "committed_after"))
                if not all(integer(x) for x in (start, end, committed_start, committed_end)):
                    check(False, "missing/invalid watermarks")
                    continue
                expected_delta = 2 * len(ids) if ".practice.draft." in topic else 0
                check(committed_start == start and committed_end == end and end - start == expected_delta,
                      "nonzero lag or unexpected message delta")
                if previous_end is not None:
                    check(previous_end.get(topic) == start, "offset discontinuity between rounds")
                end_positions[topic] = end
        else:
            check(False, "both actual Kafka partition offset records required")
        previous_end = end_positions
        monitor = row.get("monitor")
        if not isinstance(monitor, dict):
            monitor = {}
        for metric in ("host_cpu_pct_peak", "host_memory_mib_peak", "web_memory_mib_peak",
                       "consumer_memory_mib_peak", "mysql_connections_peak", "row_lock_waits_delta",
                       "deadlocks_delta", "queue_peak_lag", "drain_ms"):
            check(finite_number(monitor.get(metric)), f"missing/invalid monitoring: {metric}")
        for metric in ("host_memory_mib_peak", "web_memory_mib_peak", "consumer_memory_mib_peak", "mysql_connections_peak"):
            check(finite_number(monitor.get(metric), 1), f"invalid zero resource peak: {metric}")
        check(finite_number(monitor.get("host_cpu_pct_peak")) and monitor["host_cpu_pct_peak"] <= 100,
              "invalid host CPU percentage")
        check(integer(monitor.get("sample_count"), 2) and finite_number(monitor.get("sample_span_s"), 30),
              "monitor does not cover the steady measurement window")
        check(monitor.get("deadlocks_delta") == 0, "database deadlock present")
        summaries.append({"users": n, "rep": rep, "requests": len(latencies), "p95_ms": p95,
                          "attempts": len(ids), "pass": len(issues) == before_count})
    need(seen == EXPECTED, f"incomplete 20/50/100 x 3 matrix: {len(seen)}/9")
    return {"pass": not issues, "issues": issues, "rounds": summaries}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args(argv)
    try:
        result = evaluate(json.loads(args.bundle.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError) as exc:
        result = {"pass": False, "issues": [f"invalid bundle: {type(exc).__name__}"], "rounds": []}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
