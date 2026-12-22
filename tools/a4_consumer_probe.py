"""Backlog drain, restart recovery and zero-lag graceful exit on the isolated broker.

Messages are duplicates of an already completed practice attempt: the consumer
parses and validates them, then rejects them as superseded, so the probe can
measure throughput without changing teaching data.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
EVID = Path(r"E:\software\kuaiji\DATA-evidence\DATA-07\A4")
A3 = Path(r"E:\software\kuaiji\DATA-evidence\DATA-07\A3")
sys.path.insert(0, str(BASE))

COUNT = 600
ATTEMPT = 1
STUDENT = 3
REVISION = 1


def kafka_env():
    state = json.loads((A3 / "env-env01" / "state.json").read_text(encoding="utf-8"))
    return dict(os.environ, **{
        "ACCOUNTING_MYSQL_DATABASE": "a3_load", "ACCOUNTING_MYSQL_USER": state["user"],
        "ACCOUNTING_MYSQL_PASSWORD": state["password"], "ACCOUNTING_MYSQL_PORT": "15391",
        "ACCOUNTING_MYSQL_HOST": "127.0.0.1", "ACCOUNTING_DRAFT_KAFKA": "1",
        "ACCOUNTING_KAFKA_NAMESPACE": "a3_load", "ACCOUNTING_KAFKA_SERVERS": "127.0.0.1:19092",
        "DJANGO_SETTINGS_MODULE": "platform_config.settings_mysql",
        "PYTHONUNBUFFERED": "1",
    })


def lag():
    from confluent_kafka import Consumer, TopicPartition
    from confluent_kafka.admin import AdminClient
    topic = "accounting.a3_load.practice.draft.v1"
    config = {"bootstrap.servers": "127.0.0.1:19092", "socket.timeout.ms": 3000}
    admin = AdminClient(config)
    metadata = admin.list_topics(timeout=4)
    parts = [TopicPartition(topic, pid) for pid, part in metadata.topics[topic].partitions.items()
             if not part.error]
    reader = Consumer({**config, "group.id": topic + ".writer", "enable.auto.commit": False,
                       "allow.auto.create.topics": False})
    try:
        committed = reader.committed(parts, timeout=4)
        total = 0
        for part in committed:
            low, high = reader.get_watermark_offsets(part, timeout=4, cached=False)
            total += high - (low if part.offset < 0 else max(low, part.offset))
        return total
    finally:
        reader.close()


def load_vouchers():
    import pymysql
    state = json.loads((A3 / "env-env01" / "state.json").read_text(encoding="utf-8"))
    conn = pymysql.connect(host="127.0.0.1", port=15391, user=state["user"],
                           password=state["password"], database="a3_load", connect_timeout=5)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT vouchers FROM practice_practiceattempt WHERE id=%s", (ATTEMPT,))
            return json.loads(cur.fetchone()[0])
    finally:
        conn.close()


def produce(env, count, vouchers):
    from confluent_kafka import Producer
    producer = Producer({"bootstrap.servers": "127.0.0.1:19092", "enable.idempotence": True,
                         "acks": "all", "linger.ms": 5})
    payload = json.dumps({"schema": 1, "student": STUDENT, "attempt": ATTEMPT,
                          "revision": REVISION, "vouchers": vouchers}, ensure_ascii=False).encode()
    done = []
    for index in range(count):
        producer.produce("accounting.a3_load.practice.draft.v1", key=str(ATTEMPT).encode(),
                         value=payload, on_delivery=lambda err, msg: done.append(err))
    producer.flush(30)
    if any(done) or len(done) != count:
        raise RuntimeError("Produce failed")


def start_consumer(env, run, tag):
    stop = run / f"{tag}.stop"
    ready = run / f"{tag}.ready"
    for path in (stop, ready):
        path.unlink(missing_ok=True)
    process = subprocess.Popen([sys.executable, str(BASE / "manage.py"), "kafka_consumer",
                                "--stop-file", str(stop), "--ready-file", str(ready)],
                               cwd=BASE, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if ready.exists():
            return process, stop
        if process.poll() is not None:
            raise RuntimeError(f"consumer exited early ({process.returncode})")
        time.sleep(0.2)
    raise RuntimeError("consumer did not become ready")


def drain(start_lag, limit=120):
    begin = time.monotonic()
    while time.monotonic() - begin < limit:
        current = lag()
        if current == 0:
            return time.monotonic() - begin
        time.sleep(0.3)
    raise RuntimeError(f"backlog did not drain, lag={lag()}")


def main():
    env = kafka_env()
    run = EVID / "consumer-run"
    run.mkdir(exist_ok=True)
    vouchers = load_vouchers()
    produce(env, COUNT, vouchers)
    time.sleep(1)
    before = lag()
    process, stop = start_consumer(env, run, "graceful")
    drained = drain(before)
    stop.touch()
    code = process.wait(timeout=120)
    after = lag()
    result = {"count": COUNT, "lag_before": before, "drain_seconds": round(drained, 2),
              "drain_rate_per_s": round(before / drained, 1) if drained else None,
              "graceful_exit_code": code, "lag_after_exit": after}

    # Restart recovery: kill mid-drain, start again, and confirm offsets are honoured.
    produce(env, COUNT, vouchers)
    time.sleep(1)
    killed_lag = lag()
    process, _ = start_consumer(env, run, "recovery")
    time.sleep(2)
    process.kill()
    process.wait(timeout=30)
    process2, stop2 = start_consumer(env, run, "recovery2")
    recovered = drain(lag(), limit=180)
    stop2.touch()
    code2 = process2.wait(timeout=120)
    result.update({"recovery_lag_before": killed_lag, "recovery_drain_seconds": round(recovered, 2),
                   "recovery_exit_code": code2, "lag_final": lag()})
    (EVID / "consumer-probe.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
