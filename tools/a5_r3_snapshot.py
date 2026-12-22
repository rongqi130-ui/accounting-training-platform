"""Future approved R3 independent read-only MySQL/Kafka evidence collector.

No service startup, migrations, writes, topic creation or consumer offset commit.
Only the reserved loopback fixture, known server UUID and known cluster ID are
allowed. Do not execute live while diagnostic approval remains unresolved.
"""
import argparse
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import time

from tools.a5_r3_audit import digest
from tools.a5_r3_gate import integer


ROOT = Path(__file__).resolve().parents[1]
MAX_ROWS = 100001


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def validate_config(c):
    require(isinstance(c, dict), "invalid audit config")
    ns = c.get("namespace")
    require(isinstance(ns, str) and re.fullmatch(r"a507r3_[a-f0-9]{12}", ns), "invalid isolated namespace")
    require(c.get("host") == "127.0.0.1" and c.get("database") == ns, "invalid database host/name")
    ports = [c.get("mysql_port"), c.get("kafka_port")]
    require(all(integer(p, 29000) and p < 29100 for p in ports) and ports[0] != ports[1], "invalid reserved ports")
    require(isinstance(c.get("mysql_user"), str) and re.fullmatch(r"a5_r3_read_[a-f0-9]{8}", c["mysql_user"]), "dedicated read-only account required")
    require(isinstance(c.get("mysql_password"), str) and bool(c["mysql_password"]), "missing audit credential")
    require(isinstance(c.get("server_uuid"), str) and re.fullmatch(r"[a-f0-9-]{36}", c["server_uuid"]), "missing server identity")
    require(isinstance(c.get("cluster_id"), str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", c["cluster_id"]), "missing cluster identity")
    f = c.get("fixture")
    require(isinstance(f, dict) and set(f) == {"actor_ids", "case_id", "foreign_attempt_id", "foreign_actor_id"}, "invalid public fixture")
    ids = f["actor_ids"]
    require(isinstance(ids, list) and len(ids) == 100 and all(integer(i, 1) for i in ids) and len(set(ids)) == 100,
            "invalid synthetic actor list")
    require(all(integer(f[key], 1) for key in ("case_id", "foreign_attempt_id", "foreign_actor_id")) and f["foreign_actor_id"] not in ids,
            "invalid foreign sentinel")
    return c


def normalize(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, bytes):
        return {"bytes_sha256": sha256(value).hexdigest(), "length": len(value)}
    if isinstance(value, dict):
        return {k: normalize(v) for k, v in value.items()}
    if isinstance(value, list):
        return [normalize(v) for v in value]
    return value


def attempt_record(row):
    row = dict(row)
    for key in ("vouchers", "opening_balances", "grading"):
        if isinstance(row[key], (str, bytes)):
            row[key] = json.loads(row[key])
    v = row["vouchers"]
    require(isinstance(v, dict), "invalid stored voucher map")
    first = v.get("A01-01", {})
    return dict(attempt_id=row["id"], actor_id=row["student_id"], case_id=row["case_id"], revision=row["revision"],
                score=row["score"], completed=row["completed_at"] is not None, memo=first.get("memo") if isinstance(first, dict) else None,
                vouchers_sha256=digest(v), row_sha256=digest(normalize(row)))


def receipt_record(row):
    command = str(row["command_id"])
    if re.fullmatch(r"[a-fA-F0-9]{32}", command):
        from uuid import UUID
        command = str(UUID(command))
    return dict(command_id=command, actor_id=row["actor_id"], payload_fingerprint=row["payload_fingerprint"],
                error="present" if row["error"] else "", row_sha256=digest(normalize(row)))


def limited(cur, sql):
    cur.execute(sql + " LIMIT %s", (MAX_ROWS + 1,))
    rows = cur.fetchall()
    require(len(rows) <= MAX_ROWS, "audit row cap exceeded")
    return rows


def mysql_snapshot(c):
    validate_config(c)
    import pymysql
    db = pymysql.connect(host="127.0.0.1", port=c["mysql_port"], database=c["database"], user=c["mysql_user"],
                         password=c["mysql_password"], cursorclass=pymysql.cursors.DictCursor, charset="utf8mb4",
                         connect_timeout=3, read_timeout=20, write_timeout=5, autocommit=False)
    try:
        with db.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
            cur.execute("SELECT DATABASE() AS db, @@server_uuid AS server_uuid, VERSION() AS version")
            identity = cur.fetchone()
            require(identity == {"db": c["namespace"], "server_uuid": c["server_uuid"], "version": "8.0.23"}, "unexpected MySQL instance")
            users = limited(cur, "SELECT id, username FROM auth_user ORDER BY id")
            expected_users = set(c["fixture"]["actor_ids"]) | {c["fixture"]["foreign_actor_id"]}
            require({r["id"] for r in users} == expected_users and all(r["username"].startswith(c["namespace"] + "-") for r in users),
                    "database contains non-fixture users")
            attempts = limited(cur, "SELECT id, student_id, case_id, opening_balances, vouchers, revision, started_at, updated_at, completed_at, score, grading FROM practice_practiceattempt ORDER BY id")
            receipts = limited(cur, "SELECT command_id, actor_id, payload_fingerprint, error, created_at FROM teaching_commandreceipt ORDER BY command_id")
            rejected = limited(cur, "SELECT source, message_key, payload, reason, created_at FROM teaching_rejectedmessage ORDER BY source")
            require(all(r["student_id"] in expected_users for r in attempts) and all(r["actor_id"] in expected_users for r in receipts),
                    "non-fixture business identity")
            return dict(kind="mysql-snapshot", namespace=c["namespace"], database=identity["db"], version=identity["version"],
                        server_uuid=identity["server_uuid"], consistent_read=True, fixture=c["fixture"],
                        attempts=[attempt_record(r) for r in attempts], receipts=[receipt_record(r) for r in receipts],
                        rejected=[dict(source=r["source"], row_sha256=digest(normalize(r))) for r in rejected])
    finally:
        # No application writes; rollback releases the consistent read snapshot.
        try:
            db.rollback()
        finally:
            db.close()


def broker_config(c):
    return {"bootstrap.servers": f"127.0.0.1:{c['kafka_port']}", "socket.timeout.ms": 3000,
            "enable.auto.commit": False, "enable.auto.offset.store": False, "allow.auto.create.topics": False}


def verify_metadata(c, consumer):
    meta = consumer.list_topics(timeout=4)
    require(meta.cluster_id == c["cluster_id"], "unexpected Kafka cluster")
    topics = [f"accounting.{c['namespace']}.practice.draft.v1", f"accounting.{c['namespace']}.teaching.task.v1"]
    for name in topics:
        topic = meta.topics.get(name)
        require(topic is not None and not topic.error and set(topic.partitions) == {0}
                and not topic.partitions[0].error and topic.partitions[0].leader >= 0, "unexpected Kafka partition metadata")
    return topics


def kafka_snapshot(c):
    validate_config(c)
    from confluent_kafka import Consumer, TopicPartition
    group = f"accounting.{c['namespace']}.practice.draft.v1.writer"
    reader = Consumer({**broker_config(c), "group.id": group})
    try:
        topics = verify_metadata(c, reader)
        wanted = {(t, 0) for t in topics}
        records = reader.committed([TopicPartition(t, 0) for t in topics], timeout=4)
        require(isinstance(records, list) and len(records) == 2 and {(p.topic, p.partition) for p in records} == wanted,
                "incomplete business offset lookup")
        result = {}
        for part in records:
            require(not part.error, "committed position error")
            lo, hi = reader.get_watermark_offsets(TopicPartition(part.topic, 0), timeout=4, cached=False)
            require(integer(lo) and integer(hi) and lo <= hi, "invalid watermark")
            # Preserve the actual negative offset sentinel; never coerce to 0.
            result[f"{part.topic}:0"] = dict(low=lo, high=hi, committed=part.offset)
        return dict(kind="kafka-snapshot", namespace=c["namespace"], cluster_id=c["cluster_id"], group=group, partitions=result)
    finally:
        reader.close()


def ledger_record(message):
    raw = message.value()
    require(isinstance(raw, bytes), "unexpected Kafka tombstone")
    try:
        event = json.loads(raw)
    except (ValueError, TypeError):
        event = {}
    if not isinstance(event, dict):
        event = {}
    schema = event.get("schema")
    key = message.key()
    key = key.decode("ascii") if isinstance(key, bytes) and re.fullmatch(rb"[0-9]+", key) else None
    aid = event.get("attempt") if schema == 1 else event.get("pk")
    actor = event.get("student") if schema == 1 else event.get("actor")
    command = event.get("command") if schema == 2 else None
    return dict(topic_partition=f"{message.topic()}:{message.partition()}", offset=message.offset(), key=key,
                schema=schema if type(schema) is int else None, attempt_id=aid if integer(aid, 1) else None,
                actor_id=actor if integer(actor, 1) else None,
                command_id=command if isinstance(command, str) and re.fullmatch(r"[a-f0-9-]{36}", command) else None,
                payload_sha256=sha256(raw).hexdigest())


def kafka_ledger(c, before, after):
    validate_config(c)
    from confluent_kafka import Consumer, TopicPartition
    expected_group = f"accounting.{c['namespace']}.practice.draft.v1.writer"
    for snap in (before, after):
        require(snap.get("kind") == "kafka-snapshot" and snap.get("namespace") == c["namespace"]
                and snap.get("cluster_id") == c["cluster_id"] and snap.get("group") == expected_group, "invalid ledger snapshot identity")
    reader = Consumer({**broker_config(c), "group.id": expected_group + ".independent-audit"})
    rows = []
    try:
        topics = verify_metadata(c, reader)
        for snap in (before, after):
            require(set(snap["partitions"]) == {t + ":0" for t in topics}, "invalid ledger partition set")
        for topic in topics:
            start = before["partitions"][topic + ":0"]["high"]
            stop = after["partitions"][topic + ":0"]["high"]
            require(integer(start) and integer(stop) and start <= stop and stop-start <= MAX_ROWS-len(rows), "invalid or oversized ledger range")
            if start == stop:
                continue
            low, high = reader.get_watermark_offsets(TopicPartition(topic, 0), timeout=4, cached=False)
            require(low <= start and stop <= high, "Kafka ledger range unavailable")
            # Assign the independent group explicitly; never subscribe, store or commit offsets.
            reader.assign([TopicPartition(topic, 0, start)])
            deadline = time.monotonic() + 120
            for position in range(start, stop):
                message = None
                while message is None and time.monotonic() < deadline:
                    message = reader.poll(min(1, max(0, deadline - time.monotonic())))
                require(message is not None and not message.error(), "ledger read timeout or Kafka error")
                require(message.topic() == topic and message.partition() == 0 and message.offset() == position,
                        "unexpected Kafka record offset")
                rows.append(ledger_record(message))
            reader.unassign()
        return dict(kind="kafka-ledger", namespace=c["namespace"], cluster_id=c["cluster_id"], records=rows)
    finally:
        reader.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("mysql", "kafka", "ledger"))
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--before", type=Path)
    parser.add_argument("--after", type=Path)
    args = parser.parse_args(argv)
    config_path = args.config.resolve(strict=True)
    require(config_path.is_relative_to((ROOT / ".local-state").resolve()), "config must stay in ignored local state")
    c = validate_config(json.loads(config_path.read_text(encoding="utf-8")))
    require(config_path.parent.name == c["namespace"], "invalid config directory")
    evidence = (ROOT.parent / "DATA-evidence" / "DATA-07" / "A5" / "A5-07-R3-05").resolve()
    output = args.out.resolve()
    require(output.is_relative_to(evidence) and output.suffix == ".json" and output.parent.is_dir(), "new audit evidence path required")
    with output.open("x", encoding="utf-8") as file:
        json.dump({"state": "incomplete", "kind": args.mode, "namespace": c["namespace"]}, file)
    try:
        if args.mode == "mysql":
            result = mysql_snapshot(c)
        elif args.mode == "kafka":
            result = kafka_snapshot(c)
        else:
            require(args.before is not None and args.after is not None, "ledger needs before and after snapshot")
            result = kafka_ledger(c, json.loads(args.before.read_text(encoding="utf-8")), json.loads(args.after.read_text(encoding="utf-8")))
    except Exception as exc:
        result = {"state": "failed", "kind": args.mode, "namespace": c["namespace"], "error_type": type(exc).__name__}
    temp = output.with_suffix(".json.pending")
    with temp.open("x", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
    temp.replace(output)
    return 1 if result.get("state") == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
