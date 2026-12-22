"""DATA-08-R2-NGINX-PROD P1 deterministic consistency verification.

Runs only against an isolated MySQL/Kafka stack created by r2_nginx_verify.Stack.
Scenarios:
  P1-1 application receives MySQL 1213 and retries the whole transaction
  P1-2 DatabaseBusyMiddleware turns a real request lock-wait timeout into 503
  P1-3 real Kafka publish failure, consumer outage and replay compensation
  P1-4 cross-process session/CSRF/business write across two Waitress processes
  P1-5 check_platform_mysql on MySQL 8.0.23 (indexes, session, rollback)
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from uuid import uuid4

import pymysql

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r2_nginx_verify as r2

PYTHON = r2.PYTHON
BASE = r2.BASE


def read_jsonl(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def kafka_offsets(stack, topic):
    from confluent_kafka import Consumer, TopicPartition
    probe = Consumer({"bootstrap.servers": f"127.0.0.1:{stack.kafka_port}",
                      "group.id": topic + ".writer", "enable.auto.commit": False})
    try:
        part = TopicPartition(topic, 0)
        committed = probe.committed([part], timeout=10)[0]
        high = probe.get_watermark_offsets(part, timeout=10)[1]
        return {"committed": committed.offset, "high": high}
    finally:
        probe.close()


class P1Runner:
    def __init__(self, stack, fixture, evidence):
        self.stack = stack
        self.fixture = fixture
        self.evidence = evidence
        self.db = stack.admin_db()
        self.password = fixture["password"]
        self.book1 = fixture["books"]["teacher1"]
        self.book2 = fixture["books"]["teacher2"]
        self.book3 = fixture["books"]["teacher3"]
        self.retry_marker = evidence / "retry.jsonl"

    # ------------------------------------------------------------ P1-1
    def app_deadlock_retry(self):
        fx = self.fixture
        voucher = fx["vouchers"]["deadlock"]["id"]
        rev = self.db.scalar("SELECT revision FROM teaching_dynamicvoucher WHERE id=%s", (r2.db_id(voucher),))
        self.retry_marker.unlink(missing_ok=True)
        external = {"updated_rows": 0, "result": None}
        locker = pymysql.connect(host="127.0.0.1", port=self.stack.mysql_port, user="root",
                                 password="", database=self.stack.db_name, autocommit=False)
        with locker.cursor() as cursor:
            # Modify every voucher row in the book so this transaction carries a
            # large undo weight and InnoDB picks the smaller app transaction as
            # the deadlock victim. The target row is overwritten by the retry.
            cursor.execute("UPDATE teaching_dynamicvoucher SET memo = CONCAT(memo, '-P1LOCK') "
                           "WHERE book_id=%s", (r2.db_id(self.book1),))
            external["updated_rows"] = cursor.rowcount
        client = r2.login(self.stack.backend1, "r2_teacher", self.password)
        holder = {}

        def external_finish():
            try:
                with locker.cursor() as cursor:
                    cursor.execute("SELECT id FROM teaching_accountingbook WHERE id=%s FOR UPDATE",
                                   (r2.db_id(self.book1),))
                locker.commit()
                external["result"] = "committed"
            except Exception as error:
                external["result"] = repr(error)
                try:
                    locker.rollback()
                except Exception:
                    pass

        thread_app = threading.Thread(target=lambda: holder.update(response=client.request(
            "PATCH", f"/api/books/{self.book1}/vouchers/{voucher}/",
            json_body=r2.update_body(fx, rev, "DZ-059", "P1-死锁重试", variant=1), timeout=60)))
        thread_app.start()
        time.sleep(0.4)
        thread_ext = threading.Thread(target=external_finish)
        thread_ext.start()
        thread_app.join(timeout=60)
        thread_ext.join(timeout=60)
        try:
            locker.close()
        except Exception:
            pass
        response = holder.get("response")
        stored = self.db.one("SELECT memo, revision FROM teaching_dynamicvoucher WHERE id=%s", (r2.db_id(voucher),))
        lines = r2.actual_lines(self.db, voucher)
        status_row = self.db.one("SHOW ENGINE INNODB STATUS")
        text = status_row["Status"] if status_row else ""
        index = text.find("LATEST DETECTED DEADLOCK")
        section = text[index:] if index >= 0 else ""
        victim = re.search(r"WE ROLL BACK TRANSACTION \((\d)\)", section)
        blocks = dict(re.findall(
            r"\*\*\* \((\d)\) TRANSACTION:(.*?)(?=\*\*\* \(\d\) TRANSACTION:|\*\*\* WE ROLL BACK|$)",
            section, re.S))
        victim_block = blocks.get(victim.group(1), "") if victim else ""
        victim_is_app = ("r2_app" in victim_block or "UPDATE `teaching_dynamicvoucher`" in victim_block)
        retries = read_jsonl(self.retry_marker)
        launcher_pid = self.stack.backends[self.stack.backend1].pid
        log_text = (self.evidence / f"waitress-{self.stack.backend1}.log").read_text(
            encoding="utf-8", errors="replace")
        match = re.search(r"pid=(\d+)", log_text)
        app_pid = int(match.group(1)) if match else launcher_pid
        errors = [entry for entry in retries if entry.get("event") == "error"]
        successes = [entry for entry in retries if entry.get("event") == "success"]
        passed = (
            response is not None and response.status == 200
            and external["result"] == "committed"
            and bool(victim) and victim_is_app
            and any(entry.get("code") == 1213 and entry.get("pid") == app_pid for entry in errors)
            and any(entry.get("pid") == app_pid for entry in successes)
            and stored["memo"] == "P1-死锁重试" and stored["revision"] == rev + 1
            and lines == r2.expected_lines(fx, 1)
        )
        checks = {
            "response_200": response is not None and response.status == 200,
            "external_committed": external["result"] == "committed",
            "victim_is_app": bool(victim) and victim_is_app,
            "retry_1213_same_pid": any(entry.get("code") == 1213 and entry.get("pid") == app_pid for entry in errors),
            "retry_success_same_pid": any(entry.get("pid") == app_pid for entry in successes),
            "final_memo": stored["memo"] == "P1-死锁重试",
            "final_revision": stored["revision"] == rev + 1,
            "final_lines": lines == r2.expected_lines(fx, 1),
        }
        return {"passed": passed, "checks": checks, "rev_before": rev,
                "app_pid": app_pid, "launcher_pid": launcher_pid,
                "external_updated_rows": external["updated_rows"],
                "external_result": external["result"], "request": response.summary() if response else None,
                "victim_transaction": victim.group(1) if victim else None,
                "rollback_line": victim.group(0) if victim else None,
                "victim_is_app": victim_is_app,
                "victim_block_head": victim_block[:500],
                "app_retry_attempts": retries,
                "deadlock_recorded": bool(section),
                "deadlock_section": section[:3500],
                "db_final": {**stored, "lines": lines}}

    # ------------------------------------------------------------ P1-2
    def middleware_real_chain(self):
        fx = self.fixture
        attempt = fx["practice"]["attempt_autosave"]
        before_timeout = self.db.scalar("SELECT @@global.innodb_lock_wait_timeout")
        with self.db.connection.cursor() as cursor:
            cursor.execute("SET GLOBAL innodb_lock_wait_timeout=1")
        during_timeout = self.db.scalar("SELECT @@global.innodb_lock_wait_timeout")
        client = r2.login(self.stack.backend1, "r2_practice", self.password)
        form = {"revision": "0", "A01-01-memo": "P1-中间件",
                "A01-01-debit_account": "1002", "A01-01-debit_amount": "100.00",
                "A01-01-credit_account": "4001", "A01-01-credit_amount": "100.00"}
        locker = pymysql.connect(host="127.0.0.1", port=self.stack.mysql_port, user="root",
                                 password="", database=self.stack.db_name, autocommit=False)
        try:
            with locker.cursor() as cursor:
                cursor.execute("SELECT id FROM practice_practiceattempt WHERE id=%s FOR UPDATE", (attempt,))
            holder = {}
            thread = threading.Thread(target=lambda: holder.update(response=client.request(
                "POST", f"/practice/{attempt}/autosave/", form=form, timeout=30)))
            thread.start()
            waits = []
            deadline = time.monotonic() + 5.0
            while thread.is_alive() and time.monotonic() < deadline:
                waits.extend(r2.capture_lock_waits(self.db, 0.15))
                if waits:
                    break
            thread.join(timeout=30)
            locker.rollback()
        finally:
            locker.close()
            with self.db.connection.cursor() as cursor:
                cursor.execute("SET GLOBAL innodb_lock_wait_timeout=%s", (before_timeout,))
            restored_timeout = self.db.scalar("SELECT @@global.innodb_lock_wait_timeout")
        response = holder.get("response")
        after_timeout = self.db.one("SELECT revision, completed_at FROM practice_practiceattempt WHERE id=%s", (attempt,))
        header = {k.lower(): v for k, v in (response.headers or {}).items()} if response else {}
        body_text = response.text(400) if response else ""
        passed = (
            response is not None and response.status == 503
            and "系统繁忙" in body_text
            and header.get("retry-after") == "1"
            and during_timeout == 1 and after_timeout["revision"] == 0
            and bool(waits)
        )
        # After releasing the lock, the same request must succeed normally.
        normal = client.request("POST", f"/practice/{attempt}/autosave/", form=form, timeout=30)
        normal_row = self.db.one("SELECT revision FROM practice_practiceattempt WHERE id=%s", (attempt,))
        passed = passed and normal.status == 200 and normal_row["revision"] == 1
        return {"passed": passed, "request": response.summary() if response else None,
                "retry_after": header.get("retry-after"), "content_type": header.get("content-type"),
                "body": body_text,
                "lock_wait_timeout_s": {"before": before_timeout, "during": during_timeout,
                                        "restored": restored_timeout},
                "lock_waits": waits[:2], "db_after_timeout": after_timeout,
                "normal_retry": normal.summary(), "db_final": normal_row}

    # ------------------------------------------------------------ P1-3
    def _start_consumer(self):
        env = dict(self.stack.base_env)
        env.update({
            "ACCOUNTING_DRAFT_KAFKA": "1",
            "ACCOUNTING_KAFKA_SERVERS": f"127.0.0.1:{self.stack.kafka_port}",
            "ACCOUNTING_KAFKA_NAMESPACE": self.stack.db_name,
        })
        self.consumer_stop = self.stack.state / "p1-consumer.stop"
        self.consumer_ready = self.stack.state / "p1-consumer.ready"
        self.consumer_stop.unlink(missing_ok=True)
        self.consumer_ready.unlink(missing_ok=True)
        log = (self.evidence / "consumer.log").open("ab")
        proc = subprocess.Popen(
            [str(PYTHON), "manage.py", "kafka_consumer", "--stop-file", str(self.consumer_stop),
             "--ready-file", str(self.consumer_ready)],
            cwd=BASE, env=env, stdout=log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW)
        deadline = time.monotonic() + 90
        while not self.consumer_ready.exists() and time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError("kafka consumer exited early")
            time.sleep(0.2)
        if not self.consumer_ready.exists():
            raise RuntimeError("kafka consumer not ready")
        return proc

    def _stop_consumer(self, proc):
        self.consumer_stop.touch()
        try:
            proc.wait(20)
        except subprocess.TimeoutExpired:
            proc.kill()

    def kafka_failure_recovery(self):
        fx = self.fixture
        attempt = fx["practice"]["attempt_kafka"]
        topic = f"accounting.{self.stack.db_name}.practice.draft.v1"
        student = "r2_kafka"
        form = {"revision": "0", "A01-01-memo": "P1-Kafka队列",
                "A01-01-debit_account": "", "A01-01-debit_amount": "",
                "A01-01-credit_account": "", "A01-01-credit_amount": ""}
        consumer = self._start_consumer()
        try:
            self._stop_consumer(consumer)
            consumer = None
            # 1) Consumer down: publish succeeds, message is retained in Kafka.
            kafka_port = r2.free_port(18781, 18840)
            env = dict(self.stack.base_env)
            env.update({
                "ACCOUNTING_DRAFT_KAFKA": "1",
                "ACCOUNTING_KAFKA_SERVERS": f"127.0.0.1:{self.stack.kafka_port}",
                "ACCOUNTING_KAFKA_NAMESPACE": self.stack.db_name,
                "R2_RETRY_MARKER": str(self.retry_marker),
            })
            self.stack.backends[kafka_port] = self.stack.start_backend(kafka_port, env)
            client = r2.login(kafka_port, student, self.password)
            queued = client.request("POST", f"/practice/{attempt}/autosave/", form=form, timeout=30)
            row_queued = self.db.one("SELECT revision FROM practice_practiceattempt WHERE id=%s", (attempt,))
            offsets_queued = kafka_offsets(self.stack, topic)
            # 2) Consumer starts: queued event is applied exactly once.
            consumer = self._start_consumer()
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                row = self.db.one("SELECT revision, vouchers FROM practice_practiceattempt WHERE id=%s", (attempt,))
                if row["revision"] == 1:
                    break
                time.sleep(0.2)
            time.sleep(1.0)
            row_after_consume = self.db.one("SELECT revision, vouchers FROM practice_practiceattempt WHERE id=%s", (attempt,))
            vouchers = (row_after_consume["vouchers"] if isinstance(row_after_consume["vouchers"], dict)
                        else json.loads(row_after_consume["vouchers"]))
            offsets_consumed = kafka_offsets(self.stack, topic)
            self._stop_consumer(consumer)
            consumer = None
            # 3) Broker down: publish must fail clearly, with no database write.
            self.stack.stop_kafka()
            failed = client.request("POST", f"/practice/{attempt}/autosave/",
                                    form={**form, "revision": "1", "A01-01-memo": "P1-Kafka故障"}, timeout=30)
            row_after_failure = self.db.one("SELECT revision, vouchers FROM practice_practiceattempt WHERE id=%s", (attempt,))
            # 4) Broker returns and consumer restarts; client retry succeeds.
            self.stack.start_kafka()
            consumer = self._start_consumer()
            retried = client.request("POST", f"/practice/{attempt}/autosave/",
                                     form={**form, "revision": "1", "A01-01-memo": "P1-Kafka故障"}, timeout=30)
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                row = self.db.one("SELECT revision, vouchers FROM practice_practiceattempt WHERE id=%s", (attempt,))
                if row["revision"] == 2:
                    break
                time.sleep(0.2)
            time.sleep(1.0)
            final_row = self.db.one("SELECT revision, vouchers FROM practice_practiceattempt WHERE id=%s", (attempt,))
            final_vouchers = (final_row["vouchers"] if isinstance(final_row["vouchers"], dict)
                              else json.loads(final_row["vouchers"]))
            offsets_final = kafka_offsets(self.stack, topic)
            # 5) Client replay of the already applied revision is idempotent.
            replay = client.request("POST", f"/practice/{attempt}/autosave/",
                                    form={**form, "revision": "1", "A01-01-memo": "P1-Kafka故障", "replay": "1"},
                                    timeout=30)
            time.sleep(1.0)
            offsets_replay = kafka_offsets(self.stack, topic)
            final_again = self.db.one("SELECT revision, vouchers FROM practice_practiceattempt WHERE id=%s", (attempt,))
            again_vouchers = (final_again["vouchers"] if isinstance(final_again["vouchers"], dict)
                              else json.loads(final_again["vouchers"]))
            passed = (
                queued.status == 202 and (queued.json() or {}).get("status") == "queued"
                and row_queued["revision"] == 0
                and offsets_queued["committed"] in (-1001, 0) and offsets_queued["high"] == 1
                and row_after_consume["revision"] == 1
                and vouchers["A01-01"]["memo"] == "P1-Kafka队列"
                and offsets_consumed["committed"] == 1 and offsets_consumed["high"] == 1
                and failed.status == 503 and (failed.json() or {}).get("status") == "unconfirmed"
                and row_after_failure["revision"] == 1
                and retried.status == 202 and (retried.json() or {}).get("status") == "queued"
                and final_row["revision"] == 2 and final_vouchers["A01-01"]["memo"] == "P1-Kafka故障"
                and offsets_final["committed"] == 2 and offsets_final["high"] == 2
                and replay.status == 200 and (replay.json() or {}).get("status") == "saved"
                and final_again["revision"] == 2 and again_vouchers["A01-01"]["memo"] == "P1-Kafka故障"
                and offsets_replay == offsets_final
            )
            return {"passed": passed,
                    "consumer_down_publish": {"response": queued.summary(), "db_revision": row_queued["revision"],
                                              "kafka": offsets_queued},
                    "after_consumer_applied": {"revision": row_after_consume["revision"],
                                               "memo": vouchers["A01-01"]["memo"], "kafka": offsets_consumed},
                    "broker_down_publish": {"response": failed.summary(),
                                            "db_revision": row_after_failure["revision"]},
                    "after_broker_retry": {"response": retried.summary(), "revision": final_row["revision"],
                                           "memo": final_vouchers["A01-01"]["memo"], "kafka": offsets_final},
                    "client_replay": {"response": replay.summary(), "revision": final_again["revision"],
                                      "memo": again_vouchers["A01-01"]["memo"], "kafka": offsets_replay}}
        finally:
            if consumer is not None:
                self._stop_consumer(consumer)

    # ------------------------------------------------------------ P1-4
    def cross_process_session(self):
        fx = self.fixture
        voucher = fx["vouchers"]["v1"]["id"]
        rev = self.db.scalar("SELECT revision FROM teaching_dynamicvoucher WHERE id=%s", (r2.db_id(voucher),))
        client = r2.login(self.stack.backend1, "r2_teacher", self.password)
        sessions_before = self.db.scalar("SELECT COUNT(*) FROM django_session")
        client.base = f"http://127.0.0.1:{self.stack.backend2}"
        detail = client.request("GET", "/api/books/", timeout=30)
        write = client.request("PATCH", f"/api/books/{self.book1}/vouchers/{voucher}/",
                               json_body=r2.update_body(fx, rev, "DZ-001", "P1-跨进程", variant=2), timeout=30)
        stored = self.db.one("SELECT memo, revision FROM teaching_dynamicvoucher WHERE id=%s", (r2.db_id(voucher),))
        lines = r2.actual_lines(self.db, voucher)
        sessions_after = self.db.scalar("SELECT COUNT(*) FROM django_session")
        passed = (detail.status == 200 and write.status == 200
                  and stored["memo"] == "P1-跨进程" and stored["revision"] == rev + 1
                  and lines == r2.expected_lines(fx, 2) and sessions_after >= sessions_before)
        return {"passed": passed, "login_backend": self.stack.backend1,
                "request_backend": self.stack.backend2,
                "session_rows_before": sessions_before, "session_rows_after": sessions_after,
                "read_via_other_process": detail.summary(), "write_via_other_process": write.summary(),
                "db_final": {**stored, "lines": lines}}

    # ------------------------------------------------------------ P1-5
    def platform_mysql_check(self):
        code = self.stack.run_manage(["check_platform_mysql"], "check_platform_mysql.log", timeout=240)
        log = (self.evidence / "check_platform_mysql.log").read_text(encoding="utf-8", errors="replace")
        version = self.db.scalar("SELECT VERSION()")
        return {"passed": code == 0, "exit_code": code, "mysql_version": version,
                "log_tail": log.strip().splitlines()[-8:]}


def main():
    evidence = Path(sys.argv[1])
    stack = r2.Stack(evidence)
    report = {"token": stack.token, "started_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    try:
        stack.start_mysql()
        report["mysql_port"] = stack.mysql_port
        fixture = stack.migrate_and_seed()
        retry_marker = evidence / "retry.jsonl"
        stack.hook_env = {"R2_RETRY_MARKER": str(retry_marker)}
        stack.backends[stack.backend1] = stack.start_backend(stack.backend1, stack.hook_env)
        stack.backends[stack.backend2] = stack.start_backend(stack.backend2, stack.hook_env)
        report["ports"] = {"backend1": stack.backend1, "backend2": stack.backend2}
        runner = P1Runner(stack, fixture, evidence)
        scenarios = [
            ("P1-1", "应用自身收到 MySQL 1213 并完整事务重试", runner.app_deadlock_retry),
            ("P1-2", "DatabaseBusyMiddleware 真实请求链路 503", runner.middleware_real_chain),
            ("P1-4", "跨进程 Session/CSRF/业务写入", runner.cross_process_session),
            ("P1-5", "MySQL 8.0.23 check_platform_mysql", runner.platform_mysql_check),
        ]
        results = []
        for code, name, function in scenarios:
            started = time.monotonic()
            try:
                detail = function()
            except Exception as exc:
                detail = {"passed": False, "error": repr(exc)}
            detail.update({"id": code, "name": name, "elapsed_s": round(time.monotonic() - started, 3)})
            results.append(detail)
            print(f"[{code}] {name} passed={detail['passed']} elapsed={detail['elapsed_s']}s", flush=True)
        # Kafka scenarios need a broker and a Kafka-enabled backend.
        stack.start_kafka()
        report["kafka_port"] = stack.kafka_port
        started = time.monotonic()
        try:
            detail = runner.kafka_failure_recovery()
        except Exception as exc:
            detail = {"passed": False, "error": repr(exc)}
        detail.update({"id": "P1-3", "name": "Kafka 发布失败/消费者停机/重试补偿",
                       "elapsed_s": round(time.monotonic() - started, 3)})
        results.append(detail)
        print(f"[P1-3] Kafka 发布失败/消费者停机/重试补偿 passed={detail['passed']} "
              f"elapsed={detail['elapsed_s']}s", flush=True)
        report["scenarios"] = results
        report["passed"] = sum(1 for item in results if item.get("passed"))
        report["total"] = len(results)
        report["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        (evidence / "p1-scenarios.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        print(f"RESULT {report['passed']}/{report['total']} passed", flush=True)
        return 0 if report["passed"] == report["total"] else 1
    finally:
        stack.stop_all()


if __name__ == "__main__":
    sys.exit(main())
