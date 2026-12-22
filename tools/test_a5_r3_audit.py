"""Synthetic audit fixtures and mocked read-only adapters; no live services."""
import copy
from datetime import datetime
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import UUID

from tools.a5_r3_audit import reconcile, reconcile_campaign, digest, draft_event
from tools.a5_r3_gate import OPERATIONS
from tools.a5_r3_http import submission, fingerprint
from tools.a5_r3_snapshot import (mysql_snapshot, kafka_snapshot, kafka_ledger, ledger_record,
                                  validate_config)


NS = "a507r3_0123456789ab"
DRAFT = f"accounting.{NS}.practice.draft.v1:0"
TASK = f"accounting.{NS}.teaching.task.v1:0"
GROUP = f"accounting.{NS}.practice.draft.v1.writer"
SERVER = "00000000-0000-0000-0000-000000000001"
FIXTURE = {"actor_ids": list(range(1, 101)), "case_id": 1, "foreign_attempt_id": 9999, "foreign_actor_id": 101}


def config():
    return dict(namespace=NS, host="127.0.0.1", database=NS, mysql_port=29001, kafka_port=29002,
                mysql_user="a5_r3_read_01234567", mysql_password="synthetic", server_uuid=SERVER,
                cluster_id="fixture_cluster", fixture=copy.deepcopy(FIXTURE))


def watermark(draft_high):
    return dict(kind="kafka-snapshot", namespace=NS, cluster_id="fixture_cluster", group=GROUP,
                partitions={DRAFT: dict(low=0, high=draft_high, committed=draft_high),
                            TASK: dict(low=0, high=7, committed=7)})


def inputs(n=20, rep=1, first_id=101, begin=3, previous=None):
    sentinel = dict(attempt_id=9999, actor_id=101, case_id=1, revision=0, score=None, completed=False,
                    memo=None, vouchers_sha256="a"*64, row_sha256="b"*64)
    before = previous if previous is not None else dict(kind="mysql-snapshot", namespace=NS, database=NS, version="8.0.23", server_uuid=SERVER,
                  consistent_read=True, fixture=copy.deepcopy(FIXTURE), attempts=[sentinel], receipts=[], rejected=[])
    after = copy.deepcopy(before)
    client = dict(kind="client-fragment-not-acceptance", namespace=NS, users=n, rep=rep, errors=[], poll_profile="browser",
                  confirmation_deadline_s=20, confirmation_timeouts=0, unexpected_errors=0, steady_window_s=30,
                  requests=[], expected_attempts=[])
    ledger = dict(kind="kafka-ledger", namespace=NS, cluster_id="fixture_cluster", records=[])
    for actor in range(1, n + 1):
        aid = first_id + actor - 1
        command = str(UUID(int=aid))
        base = f"{NS}-{aid}-actor{actor}"
        _, vouchers = submission(base)
        fp = fingerprint(command, actor, aid, vouchers)
        client["expected_attempts"].append(dict(attempt_id=aid, actor_id=actor, command_id=command,
                                                expected_memo=base+"-A01-01", expected_fingerprint=fp))
        for i, (op, allowed) in enumerate(OPERATIONS.items()):
            client["requests"].append(dict(attempt_id=aid, actor_id=actor, operation=op, status=200 if op.endswith("_poll") else next(iter(allowed)),
                                           start_ms=i*3000, elapsed_ms=100))
        after["attempts"].append(dict(attempt_id=aid, actor_id=actor, case_id=1, revision=2, score=100, completed=True,
                                      memo=base+"-A01-01", vouchers_sha256=digest(vouchers), row_sha256="c"*64))
        after["receipts"].append(dict(command_id=command, actor_id=actor, payload_fingerprint=fp, error="", row_sha256="d"*64))
        ledger["records"].extend([dict(topic_partition=DRAFT, offset=begin+2*(actor-1), key=str(aid), schema=1, attempt_id=aid,
                                        actor_id=actor, command_id=None, payload_sha256=digest(draft_event(aid, actor, base))),
                                  dict(topic_partition=DRAFT, offset=begin+1+2*(actor-1), key=str(aid), schema=2, attempt_id=aid,
                                       actor_id=actor, command_id=command, payload_sha256=fp)])
    monitor = dict(host_cpu_pct_peak=25, host_memory_mib_peak=1000, web_memory_mib_peak=100, consumer_memory_mib_peak=100,
                   mysql_connections_peak=8, row_lock_waits_delta=0, deadlocks_delta=0, queue_peak_lag=n, drain_ms=1,
                   sample_count=31, sample_span_s=30)
    return [client, before, after, watermark(begin), watermark(begin+2*n), ledger, monitor]


class ReconciliationTests(unittest.TestCase):
    def test_exact_identity_matching(self):
        result = reconcile(*inputs())
        self.assertTrue(result["pass"], result["issues"])
        self.assertEqual(result["counts"], {"expected_attempts": 20, "mysql_new_attempts": 20, "mysql_new_receipts": 20, "kafka_records": 40})
        self.assertEqual(result["round"]["inactive_rows_changed"], 0)
        self.assertEqual(len(result["round"]["attempts"]), 20)

    def test_fail_closed_cases(self):
        for label, change in (
            ("client timeout", lambda p: p[0].update(confirmation_timeouts=1)),
            ("missing request", lambda p: p[0]["requests"].pop()),
            ("duplicate request", lambda p: p[0]["requests"].append(p[0]["requests"][0])),
            ("client fingerprint", lambda p: p[0]["expected_attempts"][0].update(expected_fingerprint="f"*64)),
            ("wrong score", lambda p: p[2]["attempts"][1].update(score=99)),
            ("cross student", lambda p: p[2]["attempts"][1].update(actor_id=2)),
            ("different line", lambda p: p[2]["attempts"][1].update(vouchers_sha256="f"*64)),
            ("unchanged count alternate id", lambda p: p[2]["attempts"][1].update(attempt_id=8000)),
            ("sentinel changed", lambda p: p[2]["attempts"][0].update(row_sha256="f"*64)),
            ("sentinel deleted", lambda p: p[2]["attempts"].pop(0)),
            ("duplicate receipt", lambda p: p[2]["receipts"].append(p[2]["receipts"][0])),
            ("receipt fingerprint mismatch", lambda p: p[2]["receipts"][0].update(payload_fingerprint="f"*64)),
            ("receipt error", lambda p: p[2]["receipts"][0].update(error="present")),
            ("rejected record", lambda p: p[2]["rejected"].append(dict(source="bad", row_sha256="a"*64))),
            ("wrong server", lambda p: p[2].update(server_uuid="other")),
            ("wrong cluster", lambda p: p[4].update(cluster_id="other")),
            ("uninitialized", lambda p: p[3]["partitions"][TASK].update(committed=-1001)),
            ("lag", lambda p: p[4]["partitions"][DRAFT].update(committed=42)),
            ("retention", lambda p: p[4]["partitions"][DRAFT].update(low=1)),
            ("offset gap", lambda p: p[5]["records"][0].update(offset=44)),
            ("duplicate offset", lambda p: p[5]["records"][0].update(offset=4)),
            ("payload altered", lambda p: p[5]["records"][0].update(payload_sha256="f"*64)),
            ("same count wrong key", lambda p: p[5]["records"][0].update(key="102")),
            ("reversed events", lambda p: (p[5]["records"][0].update(offset=4), p[5]["records"][1].update(offset=3))),
            ("broker event lost", lambda p: p[5]["records"].pop()),
        ):
            with self.subTest(label=label):
                sample = inputs(); change(sample)
                result = reconcile(*sample)
                self.assertFalse(result["pass"], label)
                self.assertIsNone(result["round"])

    def test_draft_fingerprint_matches_actual_form_and_encoder(self):
        from basic_accounting.forms import voucher_forms
        from practice.views import vouchers_from
        from practice.draft_queue import fingerprint as server_fp
        memo = f"{NS}-101-actor1"
        rows = voucher_forms({"A01-01-memo": memo}, {}, submitting=False)
        self.assertTrue(all(f.is_valid() for _, f in rows))
        event = dict(schema=1, attempt=101, student=1, revision=0, vouchers=vouchers_from(rows))
        self.assertEqual(draft_event(101, 1, memo), event)
        self.assertEqual(digest(event), server_fp(event))

    def test_campaign_requires_raw_audit_and_between_wave_continuity(self):
        from tools.test_a5_r3_gate import unit_bundle
        stack = unit_bundle()["stack"]
        waves = []
        first_id, begin, previous = 101, 3, None
        for n in (20, 50, 100):
            for rep in range(1, 4):
                sample = inputs(n, rep, first_id, begin, previous)
                waves.append(dict(zip(("client", "mysql_before", "mysql_after", "kafka_before", "kafka_after", "ledger", "monitor"), sample)))
                first_id += n; begin += 2*n; previous = sample[2]
        result = reconcile_campaign(stack, waves)
        self.assertTrue(result["pass"], result)
        self.assertFalse(reconcile_campaign(stack, waves[:-1])["pass"])
        changed = copy.deepcopy(waves)
        for field in ("mysql_before", "mysql_after"):
            changed[1][field] = copy.deepcopy(changed[1][field])
            changed[1][field]["attempts"][0]["row_sha256"] = "f"*64
        result = reconcile_campaign(stack, changed)
        self.assertFalse(result["pass"])
        self.assertTrue(any("discontinuity" in problem for problem in result["issues"]))


class ReadOnlyAdapterTests(unittest.TestCase):
    def test_boundary_before_connections(self):
        for key, value in (("database", "kuaiji_platform"), ("host", "example.test"), ("mysql_port", 13326), ("mysql_user", "root")):
            c = config(); c[key] = value
            with patch("pymysql.connect") as factory, self.assertRaises(RuntimeError):
                mysql_snapshot(c)
            factory.assert_not_called()

    def test_mysql_consistent_read_and_sanitized_records(self):
        c = validate_config(config())
        # MagicMock is needed for DB's cursor context manager.
        from unittest.mock import MagicMock
        db = MagicMock(); cur = db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value = dict(db=NS, server_uuid=SERVER, version="8.0.23")
        users = [dict(id=i, username=f"{NS}-{i}") for i in range(1, 102)]
        now = datetime(2026, 12, 20)
        attempt = dict(id=9999, student_id=101, case_id=1, opening_balances="{}", vouchers="{}", revision=0,
                       started_at=now, updated_at=now, completed_at=None, score=None, grading="{}")
        receipt = dict(command_id="0"*32, actor_id=1, payload_fingerprint="a"*64, error="private error", created_at=now)
        cur.fetchall.side_effect = [users, [attempt], [receipt], []]
        with patch("pymysql.connect", return_value=db):
            result = mysql_snapshot(c)
        statements = [call.args[0] for call in cur.execute.call_args_list]
        self.assertIn("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY", statements)
        self.assertFalse(any(s.startswith(("INSERT", "UPDATE", "DELETE")) for s in statements))
        self.assertNotIn("private error", json.dumps(result))
        self.assertEqual(result["receipts"][0]["error"], "present")
        db.rollback.assert_called_once(); db.commit.assert_not_called(); db.close.assert_called_once()

    def fake_reader(self):
        reader = Mock()
        topics = {key[:-2]: SimpleNamespace(error=None, partitions={0: SimpleNamespace(error=None, leader=1)}) for key in (DRAFT, TASK)}
        reader.list_topics.return_value = SimpleNamespace(cluster_id="fixture_cluster", topics=topics)
        return reader

    def test_kafka_snapshot_preserves_invalid_offset_and_never_joins(self):
        reader = self.fake_reader()
        reader.committed.return_value = [SimpleNamespace(topic=DRAFT[:-2], partition=0, offset=3, error=None),
                                         SimpleNamespace(topic=TASK[:-2], partition=0, offset=-1001, error=None)]
        reader.get_watermark_offsets.side_effect = [(0, 3), (0, 0)]
        with patch("confluent_kafka.Consumer", return_value=reader):
            result = kafka_snapshot(config())
        self.assertEqual(result["partitions"][TASK]["committed"], -1001)
        reader.subscribe.assert_not_called(); reader.assign.assert_not_called(); reader.commit.assert_not_called(); reader.close.assert_called_once()

    def test_independent_ledger_reads_exact_range_without_commit(self):
        reader = self.fake_reader(); reader.get_watermark_offsets.return_value = (0, 5)
        def msg(pos):
            event = draft_event(101, 1, f"{NS}-101-actor1")
            raw = json.dumps(event, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
            return SimpleNamespace(error=lambda: None, topic=lambda: DRAFT[:-2], partition=lambda: 0,
                                   offset=lambda: pos, value=lambda: raw, key=lambda: b"101")
        reader.poll.side_effect = [msg(3), msg(4)]
        with patch("confluent_kafka.Consumer", return_value=reader) as factory:
            result = kafka_ledger(config(), watermark(3), watermark(5))
        self.assertEqual([r["offset"] for r in result["records"]], [3, 4])
        self.assertTrue(factory.call_args.args[0]["group.id"].endswith(".independent-audit"))
        self.assertFalse(factory.call_args.args[0]["enable.auto.commit"])
        reader.assign.assert_called_once(); reader.unassign.assert_called_once()
        reader.subscribe.assert_not_called(); reader.commit.assert_not_called(); reader.close.assert_called_once()

    def test_malformed_record_never_exposes_payload(self):
        message = SimpleNamespace(value=lambda: b"private arbitrary payload", key=lambda: b"private key",
                                  topic=lambda: DRAFT[:-2], partition=lambda: 0, offset=lambda: 0)
        row = ledger_record(message)
        self.assertNotIn("private", json.dumps(row))
        self.assertIsNone(row["schema"])
