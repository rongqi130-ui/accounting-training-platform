"""Synthetic deployment/campaign tests. Never launch processes or connect."""
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from tools.a5_r3_deployment import build_plan, render, validate_bindings, PROCESS_ROLES
from tools.a5_r3_runner import (Recorder, MATRIX, capture_wave, capture_campaign, observed_summary,
                                 audit_recorded_campaign, review_archive)
from tools.test_a5_r3_audit import NS, DRAFT, TASK, inputs, config
from tools.test_a5_r3_http import manifest
from tools.test_a5_r3_gate import unit_bundle


PORTS = dict(mysql=29001, kafka=29002, controller=29000, web1=29003, web2=29004, nginx=29005)
PIDS = dict(zip(PROCESS_ROLES, range(101, 107)))
WEB = [PIDS['web1'], PIDS['web2']]
CONSUMER = PIDS['consumer']


def bound():
    m, c = manifest(), config()
    plan = build_plan(NS, PORTS, m['marker'])
    runtime = dict(namespace=NS, pids=PIDS, ports=PORTS, server_uuid=c['server_uuid'], cluster_id=c['cluster_id'])
    return plan, m, c, runtime


def waves_fixture():
    waves, first, begin, previous = [], 101, 3, None
    for i, (n, rep) in enumerate(MATRIX):
        parts = inputs(n, rep, first, begin, previous)
        w = dict(zip(('client', 'mysql_before', 'mysql_after', 'kafka_before', 'kafka_after', 'ledger', 'monitor'), parts))
        origin = 100+i*50
        w['client']['monotonic_origin_s'] = origin
        rows = []
        for offset in range(-2, 33):
            t = origin+offset
            high = begin if offset < 10 else begin+2*n
            committed = begin if offset < 22 else high
            rows.append(dict(t=t, ended=t+.1, host_mib=1000, cpu_total=t*100, cpu_idle=t*75,
                processes={str(p): dict(birth=p+1000, rss_mib=50) for p in [*WEB, CONSUMER]},
                connections=8, lock_waits=0, deadlocks=0,
                partitions={DRAFT: dict(low=0, high=high, committed=committed), TASK: dict(low=0, high=7, committed=7)}))
        w.update(state='captured', monitor_error=None, raw_monitor=rows)
        w['monitor'] = observed_summary(w, WEB, CONSUMER)
        waves.append(w)
        first += n; begin += 2*n; previous = parts[2]
    return waves


class DeploymentTests(TestCase):
    def test_isolated_config_only(self):
        p, m, c, runtime = bound()
        r = render(p)
        self.assertIn('listen 127.0.0.1:29005;', r['nginx_config'])
        self.assertIn('X-A5-R3-Fixture '+m['marker']+' always', r['nginx_config'])
        self.assertIn('proxy_next_upstream off;', r['nginx_config'])
        self.assertIn('auto.create.topics.enable=false', r['kafka_properties'])
        self.assertIn('--datadir=mysql-data', r['mysql_options'])
        self.assertNotIn('PASSWORD', r['app_env'])
        self.assertEqual(validate_bindings(p, m, c, runtime), PIDS)
        self.assertNotIn('kuaiji_platform', json.dumps(r))

    def test_reject_bad_config_and_bindings(self):
        p, m, c, runtime = bound()
        for ports in ({**PORTS, 'mysql': 13326}, {**PORTS, 'mysql': PORTS['kafka']}, {**PORTS, 'extra': 29009}):
            with self.assertRaises(RuntimeError): build_plan(NS, ports, m['marker'])
        for name, value in [('marker', 'b'*32), ('port', 29006), ('case_id', 99)]:
            with self.assertRaises(RuntimeError): validate_bindings(p, {**m, name: value}, c, runtime)
        for name, value in [('server_uuid', 'other'), ('cluster_id', 'other'), ('pids', {**PIDS, 'web1': PIDS['web2']})]:
            with self.assertRaises(RuntimeError): validate_bindings(p, m, c, {**runtime, name: value})
        with self.assertRaises(RuntimeError): render({**p, 'state': '.local-state/campus-control'})


class RunnerTests(TestCase):
    def test_exact_raw_campaign_and_tamper_detection(self):
        stack, waves = unit_bundle()['stack'], waves_fixture()
        r = audit_recorded_campaign(stack, waves, PIDS)
        self.assertTrue(r['pass'], r)
        self.assertEqual(len(r['raw_monitor_sha256']), 9)
        for label, change in [('missing wave', lambda w: w.pop()),
                              ('summary tamper', lambda w: w[0]['monitor'].update(queue_peak_lag=0)),
                              ('raw gap', lambda w: w[0]['raw_monitor'].__delitem__(slice(5, 9))),
                              ('bad end', lambda w: w[0]['raw_monitor'][-1]['partitions'][DRAFT].update(high=999)),
                              ('preflight offset', lambda w: w[0]['raw_monitor'][0]['partitions'][TASK].update(committed=-1001)),
                              ('new process', lambda w: [r['processes'][str(WEB[0])].update(birth=9999) for r in w[1]['raw_monitor']]),
                              ('clock reversal', lambda w: w[1]['raw_monitor'][0].update(t=1)),
                              ('monitor failure', lambda w: w[0].update(monitor_error='TimeoutError'))]:
            with self.subTest(label=label):
                changed = copy.deepcopy(waves); change(changed)
                self.assertFalse(audit_recorded_campaign(stack, changed, PIDS)['pass'])

    def test_recorder_failure_keeps_first_line(self):
        with TemporaryDirectory() as d:
            path = Path(d)/'monitor.jsonl'
            probe = mock.Mock(side_effect=[{'value': 1}, RuntimeError('private')])
            r = Recorder(path, probe, interval=.01)
            r.thread.start()
            r.thread.join(2)
            r.close()
            self.assertEqual(path.read_text().splitlines(), ['{"value": 1}'])
            self.assertEqual(r.error, 'RuntimeError')
            with self.assertRaises(RuntimeError): r.snapshot()

    def test_uninitialized_offset_blocks_load_and_preserves_partial_files(self):
        wave = waves_fixture()[0]
        wave['kafka_before']['partitions'][TASK]['committed'] = -1001
        load, probe = mock.Mock(), mock.Mock()
        with TemporaryDirectory() as d:
            out = Path(d)/'wave'
            with self.assertRaises(RuntimeError):
                capture_wave(out, 20, 1, WEB, CONSUMER, read_mysql=lambda: wave['mysql_before'],
                    read_kafka=lambda: wave['kafka_before'], read_ledger=mock.Mock(), load=load, probe=probe)
            load.assert_not_called(); probe.assert_not_called()
            self.assertTrue((out/'failed.json').is_file())
            self.assertEqual(json.loads((out/'kafka_before.json').read_text())['partitions'][TASK]['committed'], -1001)
            with self.assertRaises(FileExistsError):
                capture_wave(out, 20, 1, WEB, CONSUMER, read_mysql=mock.Mock(), read_kafka=mock.Mock(),
                    read_ledger=mock.Mock(), load=load, probe=probe)

    def test_fake_wave_capture_writes_raw_and_audits(self):
        w = waves_fixture()[0]
        fake = mock.Mock(error=None)
        fake.snapshot.return_value = w['raw_monitor']
        with TemporaryDirectory() as d, mock.patch('tools.a5_r3_runner.Recorder', return_value=fake):
            out = Path(d)/'wave'
            result = capture_wave(out, 20, 1, WEB, CONSUMER,
                read_mysql=mock.Mock(side_effect=[w['mysql_before'], w['mysql_after']]),
                read_kafka=mock.Mock(side_effect=[w['kafka_before'], w['kafka_after']]),
                read_ledger=lambda *_: w['ledger'], load=lambda *_: w['client'], probe=mock.Mock())
            self.assertEqual(result['raw_monitor'], w['raw_monitor'])
            self.assertTrue(json.loads((out/'audit.json').read_text())['pass'])
            self.assertTrue((out/'wave.json').is_file())
            fake.close.assert_called_once()

    def test_campaign_stops_after_first_failed_wave(self):
        p, m, c, runtime = bound()
        stack = unit_bundle()['stack']
        with TemporaryDirectory() as d, mock.patch('tools.a5_r3_runner.capture_wave', side_effect=RuntimeError('test')) as run:
            out = Path(d)/'campaign'
            with self.assertRaises(RuntimeError): capture_campaign(out, p, m, c, runtime, stack, read_mysql=mock.Mock(),
                read_kafka=mock.Mock(), read_ledger=mock.Mock(), load=mock.Mock(), probe=mock.Mock())
            run.assert_called_once()
            self.assertEqual(json.loads((out/'failed.json').read_text())['completed_waves'], 0)

    def test_campaign_sequential_adapter_contract_and_per_wave_gate(self):
        p, m, c, runtime = bound()
        stack, waves = unit_bundle()['stack'], waves_fixture()
        calls = []

        def fake_capture(path, users, rep, *_, **kwargs):
            i = len(calls)
            self.assertEqual((users, rep), MATRIX[i])
            self.assertIs(kwargs['previous'], waves[i-1] if i else None)
            calls.append((users, rep))
            path.mkdir()
            wave = waves[i]
            (path/'wave.json').write_text(json.dumps(wave), encoding='utf-8')
            (path/'monitor.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in wave['raw_monitor']), encoding='utf-8')
            for name in ('client', 'mysql_before', 'mysql_after', 'kafka_before', 'kafka_after', 'ledger'):
                (path/(name+'.json')).write_text(json.dumps(wave[name]), encoding='utf-8')
            return waves[i]

        with TemporaryDirectory() as d, mock.patch('tools.a5_r3_runner.capture_wave', side_effect=fake_capture):
            out = Path(d)/'campaign'
            result = capture_campaign(out, p, m, c, runtime, stack, read_mysql=mock.Mock(), read_kafka=mock.Mock(),
                read_ledger=mock.Mock(), load=mock.Mock(), probe=mock.Mock())
            self.assertTrue(result['pass'])
            self.assertEqual(calls, MATRIX)
            self.assertTrue((out/'campaign-audit.json').is_file())
            self.assertTrue(review_archive(out, stack, PIDS)['pass'])
            with (out/'20-r1'/'monitor.jsonl').open('a', encoding='utf-8') as file:
                file.write('{}\n')
            self.assertFalse(review_archive(out, stack, PIDS)['pass'])

    def test_previous_snapshot_discontinuity_prevents_client(self):
        w = waves_fixture()[0]
        previous = {'mysql_after': w['mysql_before'], 'kafka_after': w['kafka_after']}
        load = mock.Mock()
        with TemporaryDirectory() as d:
            with self.assertRaises(RuntimeError): capture_wave(Path(d)/'wave', 20, 1, WEB, CONSUMER,
                read_mysql=lambda: w['mysql_before'], read_kafka=lambda: w['kafka_before'], read_ledger=mock.Mock(),
                load=load, probe=mock.Mock(), previous=previous)
            load.assert_not_called()
