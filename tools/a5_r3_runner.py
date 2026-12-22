"""R3 wave orchestration preparation, with explicitly supplied adapters only.

No live CLI or subprocess startup. The existing diagnostic-approval blocker
must be resolved before supplying adapters that connect to real services.
Raw monitor observations, not operator-entered peaks, drive campaign audit.
"""
import json
from pathlib import Path
from threading import Event, Lock, Thread
import time

from tools.a5_r3_audit import digest, reconcile, reconcile_campaign
from tools.a5_r3_gate import integer, finite_number, evaluate
from tools.a5_r3_monitor import summarize
from tools.a5_r3_snapshot import require


MATRIX = [(n, rep) for n in (20, 50, 100) for rep in (1, 2, 3)]


def drained(partitions):
    return isinstance(partitions, dict) and len(partitions) == 2 and all(
        isinstance(p, dict) and all(integer(p.get(k)) for k in ('low', 'high', 'committed'))
        and p['low'] <= p['high'] == p['committed'] for p in partitions.values())


def write_new(path, value):
    with path.open('x', encoding='utf-8') as file:
        json.dump(value, file, ensure_ascii=False, indent=2, allow_nan=False)


class Recorder:
    """One sampling thread. No catch-and-continue on failed observations."""
    def __init__(self, path, probe, interval=1.0):
        self.path, self.probe, self.interval = path, probe, interval
        self.stop, self.ready, self.changed = Event(), Event(), Event()
        self.lock = Lock()
        self.rows, self.error = [], None
        self.thread = Thread(target=self._run, name='r3-monitor', daemon=True)

    def _run(self):
        try:
            with self.path.open('x', encoding='utf-8') as stream:
                while not self.stop.is_set():
                    start = time.perf_counter()
                    row = self.probe()
                    stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False)+'\n')
                    stream.flush()
                    with self.lock:
                        self.rows.append(row)
                    self.ready.set()
                    self.changed.set()
                    self.stop.wait(max(0, self.interval-(time.perf_counter()-start)))
        except Exception as exc:
            with self.lock:
                self.error = type(exc).__name__
        finally:
            self.ready.set()
            self.changed.set()

    def snapshot(self):
        with self.lock:
            require(self.error is None, 'monitor failed: '+str(self.error))
            return list(self.rows)

    def start(self):
        self.thread.start()
        require(self.ready.wait(10) and self.snapshot(), 'monitor did not produce first sample')

    def finish_after(self, not_before, timeout=20):
        deadline = time.perf_counter()+timeout
        while True:
            self.changed.clear()
            rows = self.snapshot()
            if rows and rows[-1]['t'] >= not_before and drained(rows[-1]['partitions']):
                return
            remaining = deadline-time.perf_counter()
            require(remaining > 0, 'monitor did not observe drained endpoint')
            self.changed.wait(min(remaining, 1))

    def close(self):
        self.stop.set()
        self.thread.join(30)
        require(not self.thread.is_alive(), 'monitor thread did not terminate')


def request_end(client):
    origin, window = client.get('monotonic_origin_s'), client.get('steady_window_s')
    require(finite_number(origin) and finite_number(window, 30), 'missing client clock')
    rows = client.get('requests')
    require(isinstance(rows, list) and rows and all(finite_number(r.get('start_ms')) and
            finite_number(r.get('elapsed_ms')) for r in rows), 'missing request timeline')
    return max(origin+window, *(origin+(r['start_ms']+r['elapsed_ms'])/1000 for r in rows))


def observed_summary(wave, web_pids, consumer_pid):
    """Select latest baseline before actual workload, preserving all raw rows."""
    require(wave.get('state') == 'captured' and wave.get('monitor_error') is None, 'wave not fully captured')
    rows, client = wave.get('raw_monitor'), wave['client']
    require(isinstance(rows, list) and rows, 'raw monitor samples absent')
    end = request_end(client)
    origin = client['monotonic_origin_s']
    eligible = [i for i, row in enumerate(rows) if row['ended'] <= origin]
    require(eligible, 'no pre-workload observation')
    start = eligible[-1]
    # Keep every sample from the selected baseline through the final observation.
    chosen = rows[start:]
    require(chosen[-1]['t'] >= end, 'monitor stopped before client finished')
    before, after = wave['kafka_before']['partitions'], wave['kafka_after']['partitions']
    require(drained(before) and drained(after) and chosen[0]['partitions'] == before and
            chosen[-1]['partitions'] == after, 'monitor and independent Kafka endpoints differ')
    require(all(row['partitions'] == before for row in rows[:start+1]), 'queue changed during client preparation')
    # Validate that earlier preflight samples are not a way to hide process restarts,
    # counter reset or missing observation. Full span must be contiguous as well.
    for row in rows:
        require(finite_number(row.get('t')) and finite_number(row.get('ended')) and
                0 <= row['ended']-row['t'] <= 3 and row.get('deadlocks') == chosen[0]['deadlocks'],
                'slow/invalid observation or deadlock during raw capture')
    for left, right in zip(rows, rows[1:]):
        require(left['ended'] <= right['t'] and 0 < right['t']-left['t'] <= 3, 'raw monitor gap')
        require(set(left['processes']) == set(right['processes']) and
                all(left['processes'][p]['birth'] == right['processes'][p]['birth'] for p in left['processes']),
                'raw monitor process identity changed')
        require(all(right[k] >= left[k] for k in ('lock_waits', 'deadlocks', 'cpu_total', 'cpu_idle')), 'raw counter reset')
    return summarize(chosen, client, web_pids, consumer_pid)


def capture_wave(output, users, rep, web_pids, consumer_pid, *, read_mysql, read_kafka, read_ledger, load, probe,
                 previous=None):
    """Future coordinator. Adapters are injected; no implicit network operations.

    Caller must independently verify deployment and authorization before any
    live adapter is passed. Each output directory is exclusive and append-only
    during acquisition. On failure it is deliberately not reused or deleted.
    """
    require(type(users) is int and type(rep) is int and (users, rep) in MATRIX, 'invalid wave')
    output = Path(output)
    output.mkdir(exist_ok=False)
    write_new(output/'started.json', dict(users=users, rep=rep, state='incomplete'))
    wave, recorder = {}, None
    try:
        wave['mysql_before'] = read_mysql()
        write_new(output/'mysql_before.json', wave['mysql_before'])
        wave['kafka_before'] = read_kafka()
        write_new(output/'kafka_before.json', wave['kafka_before'])
        require(drained(wave['kafka_before']['partitions']), 'pre-workload Kafka offsets not initialized/drained')
        if previous is not None:
            require(previous['mysql_after'] == wave['mysql_before'] and previous['kafka_after'] == wave['kafka_before'],
                    'snapshot discontinuity before next workload')
        recorder = Recorder(output/'monitor.jsonl', probe)
        try:
            recorder.start()
            wave['client'] = load(users, rep)
            write_new(output/'client.json', wave['client'])
            require(wave['client'].get('users') == users and wave['client'].get('rep') == rep and
                    wave['client'].get('errors') == [], 'client wave failed or mismatched')
            recorder.finish_after(request_end(wave['client']))
        finally:
            recorder.close()
        wave['raw_monitor'] = recorder.snapshot()
        wave['mysql_after'] = read_mysql()
        write_new(output/'mysql_after.json', wave['mysql_after'])
        wave['kafka_after'] = read_kafka()
        write_new(output/'kafka_after.json', wave['kafka_after'])
        wave['ledger'] = read_ledger(wave['kafka_before'], wave['kafka_after'])
        write_new(output/'ledger.json', wave['ledger'])
        wave.update(state='captured', monitor_error=None)
        wave['monitor'] = observed_summary(wave, web_pids, consumer_pid)
        audit = reconcile(*(wave[k] for k in ('client', 'mysql_before', 'mysql_after', 'kafka_before', 'kafka_after', 'ledger', 'monitor')))
        write_new(output/'audit.json', audit)
        require(audit['pass'], 'independent wave audit failed')
        write_new(output/'wave.json', wave)
        return wave
    except Exception as exc:
        # Never persist arbitrary driver exception text (may contain credentials).
        write_new(output/'failed.json', dict(state='failed', error_type=type(exc).__name__,
                  monitor_error=recorder.error if recorder is not None else None))
        raise


def audit_recorded_campaign(stack, waves, pids):
    """Recompute every monitor summary from raw samples before legacy audit."""
    issues, checked, raw_digests = [], [], []
    try:
        require(isinstance(waves, list) and [(w['client']['users'], w['client']['rep']) for w in waves] == MATRIX,
                'exact ordered nine-wave matrix required')
        require(set(pids) == {'mysql', 'kafka', 'web1', 'web2', 'consumer', 'nginx'} and
                all(integer(p, 1) for p in pids.values()) and len(set(pids.values())) == 6 and
                set(pids.values()) == set(stack['process_ids']), 'runtime PID mismatch')
        web = [pids['web1'], pids['web2']]
        previous_birth = None
        previous_end = None
        previous_counters = None
        for wave in waves:
            raw = wave['raw_monitor']
            monitor = observed_summary(wave, web, pids['consumer'])
            births = {p: v['birth'] for p, v in raw[0]['processes'].items()}
            require(previous_birth is None or previous_birth == births, 'process restarted between waves')
            require(previous_end is None or raw[0]['t'] > previous_end, 'wave clock overlap or reversal')
            if previous_counters is not None:
                require(all(raw[0][k] >= previous_counters[k] for k in ('cpu_total', 'cpu_idle', 'lock_waits')) and
                        raw[0]['deadlocks'] == previous_counters['deadlocks'], 'counter reset or deadlock between waves')
            previous_birth, previous_end = births, raw[-1]['ended']
            previous_counters = raw[-1]
            require(wave.get('monitor') == monitor, 'stored monitor summary differs from raw data')
            raw_digests.append(digest(raw))
            checked.append({**wave, 'monitor': monitor})
    except (RuntimeError, ValueError, TypeError, KeyError, IndexError) as exc:
        issues.append(str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__)
    if issues:
        return {'pass': False, 'issues': issues, 'gate': None, 'raw_monitor_sha256': raw_digests}
    result = reconcile_campaign(stack, checked)
    result['raw_monitor_sha256'] = raw_digests
    return result


def review_archive(output, stack, pids):
    """Offline reread of the authoritative per-wave acquisition files."""
    try:
        output = Path(output)
        require(not (output/'failed.json').exists(), 'campaign marked failed')
        waves = []
        for users, rep in MATRIX:
            folder = output/f'{users}-r{rep}'
            require(not (folder/'failed.json').exists(), 'wave marked failed')
            wave = json.loads((folder/'wave.json').read_text(encoding='utf-8'))
            raw = [json.loads(line) for line in (folder/'monitor.jsonl').read_text(encoding='utf-8').splitlines()]
            require(raw == wave.get('raw_monitor'), 'raw monitor archive mismatch')
            for name in ('client', 'mysql_before', 'mysql_after', 'kafka_before', 'kafka_after', 'ledger'):
                require(json.loads((folder/(name+'.json')).read_text(encoding='utf-8')) == wave.get(name),
                        'independent archive fragment mismatch: '+name)
            waves.append(wave)
        return audit_recorded_campaign(stack, waves, pids)
    except (OSError, RuntimeError, ValueError, TypeError, KeyError) as exc:
        return {'pass': False, 'issues': [str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__], 'gate': None}


def capture_campaign(output, plan, manifest, audit_config, runtime, stack, *, read_mysql, read_kafka,
                     read_ledger, load, probe, initial_baseline=None):
    """Sequential wave coordinator for the future separately approved runner.

    No automatic service startup/shutdown. No retry, no skips. Each wave is
    independently audited and checked against the prior one before continuing.
    """
    from tools.a5_r3_deployment import validate_bindings
    pids = validate_bindings(plan, manifest, audit_config, runtime)
    require(stack.get('namespace') == plan['namespace'] and stack.get('database') == plan['namespace'] and
            len(stack.get('ports', [])) == 6 and set(stack['ports']) == set(plan['ports'].values()) and
            set(stack.get('process_ids', [])) == set(pids.values()),
            'stack record does not match isolated deployment')
    output = Path(output)
    output.mkdir(exist_ok=False)
    write_new(output/'started.json', dict(state='incomplete', namespace=plan['namespace'], matrix=MATRIX))
    waves = []
    try:
        for users, rep in MATRIX:
            wave = capture_wave(output/f'{users}-r{rep}', users, rep, [pids['web1'], pids['web2']], pids['consumer'],
                                read_mysql=read_mysql, read_kafka=read_kafka, read_ledger=read_ledger, load=load, probe=probe,
                                previous=waves[-1] if waves else initial_baseline)
            audit = reconcile(*(wave[k] for k in ('client', 'mysql_before', 'mysql_after', 'kafka_before', 'kafka_after', 'ledger', 'monitor')))
            require(audit['pass'], 'wave audit failed')
            single = evaluate(dict(stack=stack, poll_profile='browser', confirmation_deadline_s=20, rounds=[audit['round']]))
            write_new(output/f'{users}-r{rep}'/'wave-gate.json', single)
            require(single['issues'] == ['incomplete 20/50/100 x 3 matrix: 1/9'], 'single wave capacity gate failed')
            waves.append(wave)
        result = review_archive(output, stack, pids)
        write_new(output/'campaign-audit.json', result)
        require(result['pass'], 'campaign audit failed')
        return result
    except Exception as exc:
        write_new(output/'failed.json', dict(state='failed', completed_waves=len(waves), error_type=type(exc).__name__))
        raise
