"""Offline independent identity/content reconciliation of a future R3 wave.

Consumes client fragment, BEFORE/AFTER database and Kafka snapshots, and an
independently read broker ledger. This module never connects to any service.
It emits a gate-compatible round only if every audit check succeeds.
"""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re

from tools.a5_r3_http import ENTRIES, submission, fingerprint
from tools.a5_r3_gate import integer, LEVELS, OPERATIONS, evaluate


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def hex_digest(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def draft_event(attempt, actor, memo):
    vouchers = {code: {"memo": memo if code == "A01-01" else "", "debit_account": "", "credit_account": "",
                       "debit_amount": None, "credit_amount": None} for code, *_ in ENTRIES}
    return dict(schema=1, attempt=attempt, student=actor, revision=0, vouchers=vouchers)


def reconcile(client, before, after, kafka_before, kafka_after, ledger, monitor):
    failures = []

    def need(condition, reason):
        if not condition:
            failures.append(reason)

    def indexed(value, key, label):
        result = {}
        if not isinstance(value, list):
            need(False, f"{label}: rows absent")
            return result
        for row in value:
            if not isinstance(row, dict) or type(row.get(key)) not in (int, str):
                need(False, f"{label}: invalid identity")
                continue
            ident = row[key]
            need(ident not in result, f"{label}: duplicate identity {ident}")
            result[ident] = row
        return result

    if not all(isinstance(v, dict) for v in (client, before, after, kafka_before, kafka_after, ledger, monitor)):
        return {"pass": False, "issues": ["incomplete audit inputs"], "round": None}
    ns = client.get("namespace")
    need(isinstance(ns, str) and re.fullmatch(r"a507r3_[a-f0-9]{12}", ns), "invalid namespace")
    need(client.get("kind") == "client-fragment-not-acceptance" and client.get("state") != "incomplete"
         and client.get("poll_profile") == "browser" and client.get("confirmation_deadline_s") == 20,
         "wrong client fragment/profile")
    need(client.get("errors") == [] and client.get("confirmation_timeouts") == 0 and client.get("unexpected_errors") == 0,
         "client confirmation or request failure")
    n, rep = client.get("users"), client.get("rep")
    need(type(n) is int and n in LEVELS and integer(rep, 1) and rep <= 3, "invalid wave identity")
    for snap, kind in ((before, "mysql-snapshot"), (after, "mysql-snapshot"),
                       (kafka_before, "kafka-snapshot"), (kafka_after, "kafka-snapshot"), (ledger, "kafka-ledger")):
        need(snap.get("kind") == kind and snap.get("namespace") == ns, "mismatched snapshot class/namespace")
    for snap in (before, after):
        need(snap.get("database") == ns and snap.get("version") == "8.0.23" and snap.get("consistent_read") is True,
             "wrong database or non-consistent snapshot")
    fixture = before.get("fixture")
    need(isinstance(fixture, dict) and fixture == after.get("fixture"), "fixture identity changed")
    fixture = fixture if isinstance(fixture, dict) else {}
    actor_ids = fixture.get("actor_ids", [])
    valid_actors = isinstance(actor_ids, list) and len(actor_ids) == 100 and all(integer(i, 1) for i in actor_ids)
    need(valid_actors and len(set(actor_ids)) == 100 and integer(fixture.get("case_id"), 1)
         and integer(fixture.get("foreign_attempt_id"), 1) and integer(fixture.get("foreign_actor_id"), 1)
         and fixture.get("foreign_actor_id") not in actor_ids, "invalid public fixture identity")
    need(isinstance(before.get("server_uuid"), str) and bool(before.get("server_uuid"))
         and before.get("server_uuid") == after.get("server_uuid"), "database instance changed")
    group = f"accounting.{ns}.practice.draft.v1.writer"
    cluster = kafka_before.get("cluster_id")
    need(isinstance(cluster, str) and bool(cluster) and cluster == kafka_after.get("cluster_id") == ledger.get("cluster_id"),
         "broker instance changed")
    need(kafka_before.get("group") == kafka_after.get("group") == group, "wrong business group")

    expected = indexed(client.get("expected_attempts"), "attempt_id", "client")
    exp_commands = set()
    exp_actors = set()
    shape = {}
    for aid, exp in expected.items():
        actor, command, memo = exp.get("actor_id"), exp.get("command_id"), exp.get("expected_memo")
        if not (integer(aid, 1) and integer(actor, 1) and isinstance(command, str)
                and re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", command)):
            need(False, "invalid client identity")
            continue
        expected_base = f"{ns}-{aid}-actor{actor}"
        need(memo == expected_base + "-A01-01", f"{aid}: client memo not derived from fixture")
        need(command not in exp_commands, f"{aid}: repeated command UUID")
        exp_commands.add(command); exp_actors.add(actor)
        _, vouchers = submission(expected_base)
        command_fp = fingerprint(command, actor, aid, vouchers)
        need(exp.get("expected_fingerprint") == command_fp, f"{aid}: client command fingerprint mismatch")
        shape[aid] = (actor, command, expected_base, command_fp, digest(vouchers))
    need(len(exp_actors) == n and valid_actors and exp_actors == set(actor_ids[:n] if type(n) is int else []),
         "active actors not the planned synthetic cohort")
    need(type(n) is int and len(expected) >= n and len(shape) == len(expected), "insufficient expected lifecycle identities")
    samples = client.get("requests")
    counters = defaultdict(Counter)
    if not isinstance(samples, list):
        need(False, "missing client request samples")
        samples = []
    for sample in samples:
        if not isinstance(sample, dict):
            need(False, "invalid client request record")
            continue
        aid, op, status = sample.get("attempt_id"), sample.get("operation"), sample.get("status")
        if not integer(aid, 1) or aid not in shape or sample.get("actor_id") != shape[aid][0] or not isinstance(op, str) or op not in OPERATIONS or type(status) is not int or status not in OPERATIONS[op]:
            need(False, "unexpected/mismatched client request")
            continue
        counters[aid][op, status] += 1
    for aid in shape:
        for op, allowed in OPERATIONS.items():
            required = 200 if op.endswith("_poll") else next(iter(allowed))
            need(counters[aid][op, required] == 1, f"{aid}: incomplete or duplicate client lifecycle {op}")

    old_attempts = indexed(before.get("attempts"), "attempt_id", "before attempts")
    new_attempts = indexed(after.get("attempts"), "attempt_id", "after attempts")
    old_receipts = indexed(before.get("receipts"), "command_id", "before receipts")
    new_receipts = indexed(after.get("receipts"), "command_id", "after receipts")
    old_rejected = indexed(before.get("rejected"), "source", "before rejected")
    new_rejected = indexed(after.get("rejected"), "source", "after rejected")
    for records in (old_attempts, new_attempts, old_receipts, new_receipts, old_rejected, new_rejected):
        need(all(hex_digest(row.get("row_sha256")) for row in records.values()), "invalid independent row fingerprint")
    sentinel = old_attempts.get(fixture.get("foreign_attempt_id")) if integer(fixture.get("foreign_attempt_id"), 1) else None
    need(sentinel is not None and sentinel.get("actor_id") == fixture.get("foreign_actor_id"), "foreign sentinel missing")
    need(not old_rejected and not new_rejected, "quarantined records present in synthetic database")
    inactive_changed = sum(new_attempts.get(key) != row for key, row in old_attempts.items())
    inactive_changed += len((set(new_attempts) - set(old_attempts)) - set(expected))
    need(inactive_changed == 0, "prior/foreign attempt changed or unexpected new attempt")
    need(all(new_receipts.get(key) == row for key, row in old_receipts.items()), "prior receipt changed/deleted")
    need(not set(expected) & set(old_attempts) and set(new_attempts) - set(old_attempts) == set(expected),
         "new MySQL attempt ID delta differs from client lifecycle set")
    need(not exp_commands & set(old_receipts) and set(new_receipts) - set(old_receipts) == exp_commands,
         "new MySQL command UUID delta differs from client set")
    merged = []
    for aid, (actor, command, base, expected_fp, voucher_fp) in shape.items():
        stored, receipt = new_attempts.get(aid, {}), new_receipts.get(command, {})
        need(stored.get("actor_id") == actor and stored.get("case_id") == fixture.get("case_id")
             and stored.get("revision") == 2 and stored.get("score") == 100 and stored.get("completed") is True,
             f"{aid}: MySQL ownership/revision/score/completion mismatch")
        need(stored.get("memo") == base + "-A01-01" and stored.get("vouchers_sha256") == voucher_fp,
             f"{aid}: full stored voucher content mismatch")
        need(receipt.get("actor_id") == actor and receipt.get("payload_fingerprint") == expected_fp
             and receipt.get("error") == "", f"{aid}: MySQL receipt mismatch")
        merged.append(dict(attempt_id=aid, actor_id=actor, command_id=command, stored_actor_id=stored.get("actor_id"),
                           receipt_actor_id=receipt.get("actor_id"), score=stored.get("score"), revision=stored.get("revision"),
                           completed=stored.get("completed"), expected_memo=base + "-A01-01", stored_memo=stored.get("memo"),
                           expected_fingerprint=expected_fp, receipt_fingerprint=receipt.get("payload_fingerprint"),
                           receipt_error=receipt.get("error")))

    draft = f"accounting.{ns}.practice.draft.v1:0"
    task = f"accounting.{ns}.teaching.task.v1:0"
    pre, post = kafka_before.get("partitions"), kafka_after.get("partitions")
    offsets = {}
    if isinstance(pre, dict) and isinstance(post, dict) and set(pre) == set(post) == {draft, task}:
        for topic in (draft, task):
            a, b = pre[topic], post[topic]
            if not isinstance(a, dict) or not isinstance(b, dict):
                need(False, "invalid Kafka partition record")
                continue
            lo, hi, committed = a.get("low"), a.get("high"), a.get("committed")
            lo2, hi2, committed2 = b.get("low"), b.get("high"), b.get("committed")
            if not all(integer(v) for v in (lo, hi, committed, lo2, hi2, committed2)):
                need(False, "invalid/uninitialized Kafka position; do not convert to zero")
                continue
            need(lo <= hi and lo2 <= hi2 and lo2 == lo and committed == hi and committed2 == hi2,
                 "undrained, expired or discontinuous Kafka range")
            need(hi2 - hi == (2 * len(expected) if topic == draft else 0), "Kafka message delta mismatch")
            offsets[topic] = dict(high_before=hi, high_after=hi2, committed_before=committed, committed_after=committed2)
    else:
        need(False, "incomplete Kafka topic/partition metadata")
    records = ledger.get("records")
    received = set()
    observed = defaultdict(list)
    if not isinstance(records, list):
        need(False, "Kafka event ledger missing")
        records = []
    need(len(records) == 2 * len(expected), "Kafka ledger event count mismatch")
    for record in records:
        if not isinstance(record, dict):
            need(False, "invalid Kafka ledger event")
            continue
        position, aid, schema = record.get("offset"), record.get("attempt_id"), record.get("schema")
        if not integer(position) or not integer(aid, 1) or aid not in shape or record.get("topic_partition") != draft or type(schema) is not int or schema not in (1, 2):
            need(False, "unexpected Kafka event/topic/identity")
            continue
        need(position not in received, "duplicate Kafka offset in ledger")
        received.add(position)
        actor, command, base, fp, _ = shape[aid]
        need(record.get("key") == str(aid) and record.get("actor_id") == actor, "Kafka key/actor mismatch")
        need(record.get("payload_sha256") == (digest(draft_event(aid, actor, base)) if schema == 1 else fp),
             "Kafka event payload mismatch")
        need(record.get("command_id") == (None if schema == 1 else command), "Kafka command identity mismatch")
        observed[aid].append((position, schema))
    if draft in offsets:
        lo, hi = offsets[draft]["high_before"], offsets[draft]["high_after"]
        need(len(received) == hi - lo and all(lo <= pos < hi for pos in received), "Kafka offset coverage mismatch")
    for aid in shape:
        need([schema for _, schema in sorted(observed[aid])] == [1, 2], f"{aid}: missing, duplicate or reversed lifecycle events")

    row = dict(users=n, rep=rep, steady_window_s=client.get("steady_window_s"), requests=client.get("requests"), attempts=merged,
               confirmation_timeouts=client.get("confirmation_timeouts"), unexpected_errors=client.get("unexpected_errors"),
               receipt_count=len(set(new_receipts) - set(old_receipts)), rejected_messages=len(new_rejected),
               inactive_rows_changed=inactive_changed, offsets=offsets, monitor=monitor)
    row["audit_inputs_sha256"] = {key: digest(value) for key, value in zip(
        ("client", "mysql_before", "mysql_after", "kafka_before", "kafka_after", "ledger", "monitor"),
        (client, before, after, kafka_before, kafka_after, ledger, monitor))}
    return {"pass": not failures, "issues": failures, "counts": {"expected_attempts": len(expected),
            "mysql_new_attempts": len(set(new_attempts) - set(old_attempts)), "mysql_new_receipts": len(set(new_receipts) - set(old_receipts)),
            "kafka_records": len(records)}, "round": row if not failures else None}


def reconcile_campaign(stack, waves):
    """Re-audit raw inputs for every round, then apply the original capacity gate.

    The order is acquisition order, not a sorted matrix: adjacent DB/offset
    snapshots must match to detect mutations between measured rounds.
    """
    if not isinstance(stack, dict) or not isinstance(waves, list):
        return {"pass": False, "issues": ["missing campaign stack/waves"], "rounds": [], "gate": None}
    issues, rows, audits = [], [], []
    previous_db, previous_kafka = None, None
    for index, wave in enumerate(waves, 1):
        labels = ("client", "mysql_before", "mysql_after", "kafka_before", "kafka_after", "ledger", "monitor")
        if not isinstance(wave, dict) or not all(isinstance(wave.get(label), dict) for label in labels):
            issues.append(f"wave {index}: missing raw audit input")
            continue
        if previous_db is not None and previous_db != wave["mysql_before"]:
            issues.append(f"wave {index}: MySQL snapshot discontinuity outside workload")
        if previous_kafka is not None and previous_kafka != wave["kafka_before"]:
            issues.append(f"wave {index}: Kafka snapshot discontinuity outside workload")
        if wave["client"].get("namespace") != stack.get("namespace"):
            issues.append(f"wave {index}: campaign namespace mismatch")
        result = reconcile(*(wave[label] for label in labels))
        audits.append(dict(wave=index, passed=result["pass"], counts=result.get("counts")))
        if result["pass"]:
            rows.append(result["round"])
        else:
            issues.extend(f"wave {index}: {problem}" for problem in result["issues"])
        previous_db, previous_kafka = wave["mysql_after"], wave["kafka_after"]
    gate = evaluate(dict(stack=stack, poll_profile="browser", confirmation_deadline_s=20, rounds=rows))
    return {"pass": not issues and gate["pass"], "issues": issues, "rounds": audits, "gate": gate}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    fields = ("client", "before", "after", "kafka_before", "kafka_after", "ledger", "monitor")
    for name in fields:
        parser.add_argument("--" + name.replace("_", "-"), type=Path)
    parser.add_argument("--campaign", type=Path, help="JSON with stack and ordered waves of raw input objects")
    args = parser.parse_args(argv)
    try:
        paths = [getattr(args, field) for field in fields]
        if args.campaign:
            if any(path is not None for path in paths):
                raise ValueError("campaign and individual inputs are mutually exclusive")
            data = json.loads(args.campaign.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("invalid campaign")
            result = reconcile_campaign(data.get("stack"), data.get("waves"))
        else:
            if any(path is None for path in paths):
                raise ValueError("missing inputs")
            result = reconcile(*(json.loads(path.read_text(encoding="utf-8")) for path in paths))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        result = {"pass": False, "issues": [f"invalid audit input: {type(exc).__name__}"], "round": None}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
