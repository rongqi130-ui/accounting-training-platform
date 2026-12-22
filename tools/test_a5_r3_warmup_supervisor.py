"""Local SQLite and fake Kafka/process adapter tests only."""
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase as UnitTest, mock

from django.test import TransactionTestCase, override_settings

from tools.a5_r3_fixture import _seed_rows
from tools.a5_r3_snapshot import attempt_record, receipt_record, ledger_record
from tools.a5_r3_warmup import _prepare_rows, capture, review, initial_watermark, read_domain
from tools.a5_r3_supervisor import Supervisor, BOOT, reserve_state, capture_ready_campaign
from tools.test_a5_r3_fixture_monitor import plan as fixture_plan
from tools.test_a5_r3_runner import bound
from tools.test_a5_r3_audit import NS, DRAFT, TASK, GROUP, config


def db_snapshot(c):
    from practice.models import PracticeAttempt
    from teaching.models import CommandReceipt, RejectedMessage
    rows = PracticeAttempt.objects.order_by('pk').values('id', 'student_id', 'case_id', 'opening_balances', 'vouchers',
        'revision', 'started_at', 'updated_at', 'completed_at', 'score', 'grading')
    receipts = [receipt_record({**r, 'command_id': str(r['command_id'])}) for r in CommandReceipt.objects.order_by('command_id').values()]
    return dict(kind='mysql-snapshot', namespace=NS, database=NS, server_uuid=c['server_uuid'], version='8.0.23',
                consistent_read=True, fixture=c['fixture'], attempts=[attempt_record(r) for r in rows],
                receipts=receipts, rejected=list(RejectedMessage.objects.values('source')))


def kafka_snapshot(c, committed):
    return dict(kind='kafka-snapshot', namespace=NS, cluster_id=c['cluster_id'], group=GROUP,
                partitions={topic: dict(low=0, high=0 if committed == -1001 else 1, committed=committed) for topic in (DRAFT, TASK)})


@override_settings(DRAFT_KAFKA_NAMESPACE=NS)
class WarmupBusinessTests(TransactionTestCase):
    def test_two_real_business_handlers_under_fake_broker(self):
        from practice import draft_queue
        from practice.models import PracticeAttempt
        from teaching.models import CommandReceipt
        from practice.access import can_practice
        from django.contrib.auth import get_user_model

        _, c = _seed_rows(fixture_plan())
        messages, committed = [], []

        def publisher(event, *, destination, key):
            messages.append(SimpleNamespace(topic=lambda: destination, key=lambda: key, offset=lambda: 0,
                partition=lambda: 0, error=lambda: None, value=lambda: draft_queue.encode(event)))

        def fetch_kafka():
            if not messages:
                return kafka_snapshot(c, -1001)
            if not committed:
                consumer = mock.Mock()
                consumer.consume.return_value = messages

                def commit(*, offsets, asynchronous):
                    # The actual ORM state is committed before the mocked broker ack.
                    self.assertFalse(asynchronous)
                    self.assertEqual(CommandReceipt.objects.filter(error='').count(), 2)
                    self.assertEqual(PracticeAttempt.objects.filter(score=100).count(), 1)
                    self.assertEqual({(p.topic, p.offset) for p in offsets}, {(DRAFT[:-2], 1), (TASK[:-2], 1)})
                    committed.extend(offsets)
                    return offsets

                consumer.commit.side_effect = commit
                self.assertEqual(draft_queue.consume_batch(consumer), 2)
            return kafka_snapshot(c, 1)

        with TemporaryDirectory() as d:
            out = Path(d)/'warmup'
            result = capture(out, c, read_mysql=lambda: db_snapshot(c), read_kafka=fetch_kafka,
                prepare_events=lambda: _prepare_rows(c), publish=publisher,
                read_ledger=lambda *_: dict(kind='kafka-ledger', namespace=NS, cluster_id=c['cluster_id'],
                                            records=[ledger_record(m) for m in messages]), domain_reader=read_domain)
            self.assertEqual(result['kind'], 'warmup-proof-not-capacity')
            baseline = review(out, c)
            self.assertEqual(baseline['kafka_after']['partitions'][TASK]['committed'], 1)
            self.assertEqual(get_user_model().objects.count(), 101)
            self.assertTrue(all(can_practice(u) for u in get_user_model().objects.filter(pk__in=c['fixture']['actor_ids'])))
            self.assertFalse(can_practice(get_user_model().objects.get(pk=c['fixture']['foreign_actor_id'])))
            with self.assertRaises(RuntimeError): _prepare_rows(c)
            record = json.loads((out/'domain.json').read_text(encoding='utf-8')); record['revision'] = 0
            (out/'domain.json').write_text(json.dumps(record), encoding='utf-8')
            with self.assertRaises(RuntimeError): review(out, c)


class WarmupGuardTests(UnitTest):
    def test_dirty_topic_refused_without_preparing_or_publishing(self):
        c = config(); kafka = kafka_snapshot(c, 1)
        prepare, publish = mock.Mock(), mock.Mock()
        with TemporaryDirectory() as d:
            out = Path(d)/'warmup'
            with self.assertRaises(RuntimeError): capture(out, c, read_mysql=lambda: {}, read_kafka=lambda: kafka,
                prepare_events=prepare, publish=publish, read_ledger=mock.Mock(), domain_reader=mock.Mock())
            prepare.assert_not_called(); publish.assert_not_called()
            self.assertTrue((out/'failed.json').is_file())
        with self.assertRaises(RuntimeError): initial_watermark(c, kafka_snapshot({**c, 'cluster_id': 'other'}, -1001))


class Handle:
    def __init__(self, pid): self.pid, self.code = pid, None
    def poll(self): return self.code


class Adapter:
    def __init__(self, fail_step=None, fail_ready=None):
        self.fail_step, self.fail_ready = fail_step, fail_ready
        self.calls, self.handles = [], {}

    def step(self, name, plan, handles):
        self.calls.append(name)
        return name != self.fail_step

    def start(self, role, plan):
        self.calls.append('start:'+role)
        handle = Handle(100+len(self.handles)); self.handles[role] = handle
        return handle

    def ready(self, role, handle, plan): return role != self.fail_ready

    def stop(self, role, handle, plan):
        assert self.handles[role] is handle
        self.calls.append('stop:'+role); handle.code = 0
        return True


class SupervisorTests(UnitTest):
    def test_order_and_graceful_stop(self):
        p, *_ = bound(); adapter, log = Adapter(), []
        s = Supervisor(p, adapter, log.append); s.start()
        self.assertEqual(adapter.calls, list(BOOT))
        self.assertEqual(s.state, 'ready_for_warmup')
        with self.assertRaises(RuntimeError): s.admit_after_warmup(lambda: {})
        s.admit_after_warmup(lambda: dict(mysql_after={'namespace': NS}, kafka_after=kafka_snapshot(config(), 1)))
        self.assertEqual(s.state, 'ready_for_load')
        s.stop()
        self.assertEqual(s.state, 'stopped'); self.assertEqual(s.owned, {})
        self.assertEqual([x for x in adapter.calls if x.startswith('stop:')],
                         ['stop:nginx', 'stop:web2', 'stop:web1', 'stop:consumer', 'stop:kafka', 'stop:mysql'])

    def test_failed_ready_rolls_back_only_owned_handles(self):
        p, *_ = bound(); a = Adapter(fail_ready='web1')
        s = Supervisor(p, a, lambda _: None)
        with self.assertRaises(RuntimeError): s.start()
        self.assertEqual(s.state, 'boot_failed'); self.assertFalse(s.owned)
        self.assertEqual([x for x in a.calls if x.startswith('stop:')], ['stop:web1', 'stop:consumer', 'stop:kafka', 'stop:mysql'])

    def test_failed_drain_keeps_queue_database(self):
        p, *_ = bound(); a = Adapter(fail_step='verify_queue_drained')
        s = Supervisor(p, a, lambda _: None); s.start()
        with self.assertRaises(RuntimeError): s.stop()
        self.assertEqual(s.state, 'cleanup_required')
        self.assertEqual(set(s.owned), {'mysql', 'kafka', 'consumer'})
        self.assertTrue(all(h.poll() is None for h in s.owned.values()))

    def test_exited_proxy_during_boot_does_not_orphan_dependencies(self):
        p, *_ = bound()
        a = Adapter()
        original_ready = a.ready

        def ready(role, handle, plan):
            if role == 'nginx':
                handle.code = 1
                return False
            return original_ready(role, handle, plan)

        a.ready = ready
        log = []
        s = Supervisor(p, a, log.append)
        with self.assertRaises(RuntimeError):
            s.start()
        self.assertEqual(s.state, 'boot_failed')
        self.assertFalse(s.owned)
        self.assertIn('verify_exited:nginx', a.calls)
        self.assertIn({'step': 'stop:nginx', 'status': 'exited_nonzero'}, log)
        self.assertIn('stop:mysql', a.calls)

    def test_exclusive_state_reservation(self):
        p, *_ = bound()
        with TemporaryDirectory() as d:
            root = Path(d); (root/'.local-state').mkdir()
            reserved = reserve_state(root, p)
            self.assertEqual(reserved.name, NS)
            with self.assertRaises(FileExistsError): reserve_state(root, p)

    def test_campaign_requires_owned_runtime_and_verified_warmup_baseline(self):
        p, m, c, runtime = bound()
        s = Supervisor(p, Adapter(), lambda _: None); s.start()
        with mock.patch('tools.a5_r3_warmup.review') as proof, mock.patch('tools.a5_r3_runner.capture_campaign') as run:
            with self.assertRaises(RuntimeError): capture_ready_campaign(s, 'unused', 'unused', m, c, runtime, {})
            proof.assert_not_called(); run.assert_not_called()
            runtime = {**runtime, 'pids': {role: handle.pid for role, handle in s.owned.items()}}
            baseline = dict(mysql_after={'namespace': NS}, kafka_after=kafka_snapshot(c, 1))
            proof.return_value = baseline
            probe = mock.Mock(return_value={'sample': True})
            capture_ready_campaign(s, 'unused', 'unused', m, c, runtime, {}, probe=probe)
            self.assertIs(run.call_args.kwargs['initial_baseline'], baseline)
            wrapped = run.call_args.kwargs['probe']
            self.assertEqual(wrapped(), {'sample': True})
            s.owned['kafka'].code = 1
            with self.assertRaises(RuntimeError): wrapped()
            probe.assert_called_once()
