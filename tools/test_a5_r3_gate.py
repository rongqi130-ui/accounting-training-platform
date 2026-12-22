"""Synthetic unit fixtures only; not measurements or live service evidence."""
import copy
import unittest
from uuid import UUID

from tools.a5_r3_gate import EXPECTED, OPERATIONS, evaluate


def unit_bundle():
    namespace = "a507r3_0123456789ab"
    practice = f"accounting.{namespace}.practice.draft.v1:0"
    task = f"accounting.{namespace}.teaching.task.v1:0"
    stack = {"namespace": namespace, "database": namespace, "database_engine": "mysql", "mysql_version": "8.0.23",
             "transport": "http-nginx-waitress", "queue": "kafka-real", "bind_host": "127.0.0.1",
             "fresh_synthetic_data": True, "web_processes": 2, "threads_per_process": 4, "consumer_processes": 1,
             "ports": list(range(29000, 29006)), "process_ids": list(range(101, 107)),
             "consumer_group": f"accounting.{namespace}.practice.draft.v1.writer"}
    rows = []
    attempt_id = 0
    watermark = 0
    for n, rep in sorted(EXPECTED):
        attempts, requests = [], []
        for actor in range(1, n + 1):
            attempt_id += 1
            memo = f"{namespace}-{attempt_id}-test"
            attempts.append({"attempt_id": attempt_id, "actor_id": actor, "stored_actor_id": actor,
                             "receipt_actor_id": actor, "command_id": str(UUID(int=attempt_id)), "score": 100,
                             "revision": 2, "completed": True, "expected_memo": memo, "stored_memo": memo,
                             "expected_fingerprint": "a" * 64, "receipt_fingerprint": "a" * 64, "receipt_error": ""})
            for index, (op, allowed) in enumerate(OPERATIONS.items()):
                requests.append({"operation": op, "status": 200 if op.endswith("_poll") else next(iter(allowed)),
                                 "attempt_id": attempt_id, "actor_id": actor, "start_ms": index * 3300, "elapsed_ms": 100})
        offsets = {practice: {"high_before": watermark, "high_after": watermark + 2*n,
                              "committed_before": watermark, "committed_after": watermark + 2*n},
                   task: {"high_before": 0, "high_after": 0, "committed_before": 0, "committed_after": 0}}
        watermark += 2*n
        monitor = dict.fromkeys(("host_cpu_pct_peak", "host_memory_mib_peak", "web_memory_mib_peak",
                                "consumer_memory_mib_peak", "mysql_connections_peak", "row_lock_waits_delta",
                                "deadlocks_delta", "queue_peak_lag", "drain_ms"), 0)
        monitor.update(host_memory_mib_peak=1000, web_memory_mib_peak=100, consumer_memory_mib_peak=100,
                       mysql_connections_peak=8, sample_count=31, sample_span_s=30)
        rows.append({"users": n, "rep": rep, "steady_window_s": 30, "confirmation_timeouts": 0,
                     "unexpected_errors": 0, "attempts": attempts, "receipt_count": n,
                     "rejected_messages": 0, "inactive_rows_changed": 0, "requests": requests,
                     "offsets": offsets, "monitor": monitor})
    return {"stack": stack, "poll_profile": "browser", "confirmation_deadline_s": 20, "rounds": rows}


class GateTests(unittest.TestCase):
    def test_complete_consistent_unit_fixture(self):
        result = evaluate(unit_bundle())
        self.assertTrue(result["pass"], result["issues"])
        self.assertEqual(len(result["rounds"]), 9)

    def test_old_simulated_or_incomplete_artifact_rejected(self):
        self.assertFalse(evaluate([{"users": 100, "correctness_pass": True}])["pass"])
        bundle = unit_bundle()
        bundle["stack"]["queue"] = "memory-queue"
        bundle["rounds"].pop()
        self.assertFalse(evaluate(bundle)["pass"])

    def test_detection_of_each_false_pass(self):
        for label, change in (
            ("timeouts", lambda b: b["rounds"][0].update(confirmation_timeouts=1)),
            ("changed deadline", lambda b: b.update(confirmation_deadline_s=30)),
            ("score", lambda b: b["rounds"][0]["attempts"][0].update(score=99)),
            ("cross actor", lambda b: b["rounds"][0]["attempts"][0].update(stored_actor_id=2)),
            ("memo", lambda b: b["rounds"][0]["attempts"][0].update(stored_memo="other")),
            ("fingerprint", lambda b: b["rounds"][0]["attempts"][0].update(receipt_fingerprint="b"*64)),
            ("missing monitor", lambda b: b["rounds"][0]["monitor"].pop("deadlocks_delta")),
            ("zero memory", lambda b: b["rounds"][0]["monitor"].update(web_memory_mib_peak=0)),
            ("short actor span", lambda b: [req.update(start_ms=0) for req in b["rounds"][0]["requests"]]),
            ("wrong request actor", lambda b: b["rounds"][0]["requests"][0].update(actor_id=999)),
            ("deadlock", lambda b: b["rounds"][0]["monitor"].update(deadlocks_delta=1)),
            ("unconfirmed lag", lambda b: next(iter(b["rounds"][0]["offsets"].values())).update(committed_after=0)),
            ("duplicate request", lambda b: b["rounds"][0]["requests"].append(copy.deepcopy(b["rounds"][0]["requests"][0]))),
            ("unexpected 202", lambda b: b["rounds"][0]["requests"][0].update(status=202)),
            ("missing lifecycle", lambda b: b["rounds"][0]["requests"].pop()),
            ("latency", lambda b: [req.update(elapsed_ms=2000) for req in b["rounds"][0]["requests"]]),
            ("port", lambda b: b["stack"]["ports"].__setitem__(0, 13326)),
            ("short steady window", lambda b: b["rounds"][0].update(steady_window_s=1)),
        ):
            with self.subTest(label=label):
                bundle = unit_bundle()
                change(bundle)
                self.assertFalse(evaluate(bundle)["pass"], label)


if __name__ == "__main__":
    unittest.main()
