"""Real, local recovery probes for a fresh R3 synthetic deployment.

The production monitor_checkpoint is exercised with actual service handles.
The commit-window consumer uses the real broker and consume_batch, with a
test-only barrier immediately before the broker commit.
"""
import json
import os
from pathlib import Path
import re
import time
from unittest.mock import patch
from uuid import uuid4

from tools.a5_r3_audit import digest
from tools.a5_r3_fixture import check_django
from tools.a5_r3_http import ActorLoad, HttpSession, submission
from tools.a5_r3_runner import drained, write_new
from tools.a5_r3_snapshot import kafka_ledger, require, validate_config
from tools.campus_supervisor import Supervisor as CampusSupervisor


ROOT = Path(__file__).resolve().parents[1]
APP_ROLES = ('consumer', 'web1', 'web2', 'nginx')


def wait_for(predicate, reason, seconds=100):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(.25)
    raise RuntimeError(reason)


def fault_worker(state, mode):
    from confluent_kafka import Consumer
    from django.conf import settings
    from django.db import connection
    from practice import draft_queue

    state = Path(state).resolve(strict=True)
    require(state.parent == (ROOT / '.local-state').resolve() and mode in ('rollback', 'postcommit'),
            'invalid recovery worker')
    config = validate_config(json.loads((state / 'audit.json').read_text(encoding='utf-8')))
    require(state.name == config['namespace'], 'wrong recovery namespace')
    check_django(config, connection, settings)
    client = Consumer({'bootstrap.servers': settings.DRAFT_KAFKA_SERVERS,
        'group.id': draft_queue.topic() + '.writer', 'enable.auto.commit': False,
        'enable.auto.offset.store': False, 'auto.offset.reset': 'earliest',
        'allow.auto.create.topics': False})
    marker = state / (mode + '-barrier.json')
    original = draft_queue.apply_message

    class CommitBarrier:
        def consume(self, **kwargs):
            return client.consume(**kwargs)

        def commit(self, *, offsets, asynchronous):
            require(not asynchronous and mode == 'postcommit', 'unexpected commit')
            write_new(marker, {'offsets': [
                {'topic': item.topic, 'partition': item.partition, 'offset': item.offset} for item in offsets]})
            # The parent observes the durable DB rows independently, then
            # terminates this exact process before any broker commit.
            while True:
                time.sleep(.25)

    def fail_inside_transaction(message):
        original(message)
        write_new(marker, {'topic': message.topic(), 'partition': message.partition(), 'offset': message.offset()})
        raise RuntimeError('injected failure inside durable message transaction')

    try:
        client.subscribe([draft_queue.topic(), draft_queue.task_topic()])
        if mode == 'rollback':
            with patch.object(draft_queue, 'apply_message', fail_inside_transaction):
                while True:
                    draft_queue.consume_batch(client)
        else:
            while True:
                draft_queue.consume_batch(CommitBarrier())
    finally:
        client.close()


def retire(adapter, role, tag):
    old = adapter.children.pop(role)
    require(old.poll() is not None, 'cannot retire a live child')
    for name in (role + '.log', role + '.stop', role + '.ready',
                 *(['nginx-quit.log', 'nginx/logs/nginx.pid'] if role == 'nginx' else [])):
        file = adapter._file(name)
        if file.exists():
            file.rename(file.with_name(file.name + '.' + tag))


class RecoveryHarness(CampusSupervisor):
    """Uses the production recovery policy with the isolated adapter's I/O."""

    def __init__(self, adapter, supervisor, evidence):
        # Deliberately do not instantiate the production-path constructor.
        self.adapter, self.supervisor, self.evidence = adapter, supervisor, evidence
        self.children = supervisor.owned
        self.run = adapter.state
        self.phase, self.detail, self.lag = 'running', '', None
        self.interrupted, self.restart_count = False, 0
        self.host = self.web_host = '127.0.0.1'
        self.port = adapter.plan['ports']['nginx']
        self.web_ports = [adapter.plan['ports'][name] for name in self.web_names()]

    def web_names(self):
        return ['web1', 'web2']

    def status(self, phase=None, detail=None):
        self.phase = phase or self.phase
        self.detail = detail or self.detail
        with (self.evidence / 'recovery-lifecycle.jsonl').open('a', encoding='utf-8') as file:
            file.write(json.dumps(dict(phase=self.phase, detail=self.detail, restart_count=self.restart_count,
                lag=self.lag, pids={r: h.pid for r, h in self.children.items()}, time=time.time()))+'\n')

    def stop_app(self, name):
        return self.adapter.stop(name, self.children[name], self.adapter.plan)

    def stop_nginx(self):
        return self.adapter.stop('nginx', self.children['nginx'], self.adapter.plan)

    def start_apps(self):
        for role in APP_ROLES:
            retire(self.adapter, role, 'before-restart')
        self.adapter.admission_closed = False
        for role in APP_ROLES:
            self.supervisor._start(role)
        self.supervisor._step('verify_marker_and_session')


def start_fault(adapter, supervisor, mode):
    adapter.env.update(A5_R3_STATE=str(adapter.state), A5_R3_FAULT=mode)
    try:
        handle = adapter._spawn('consumer', [*adapter._manage(), 'shell', '-c',
            'import os; from tools.a5_real_recovery import fault_worker; '
            'fault_worker(os.environ["A5_R3_STATE"],os.environ["A5_R3_FAULT"])'], cwd=ROOT)
        supervisor.owned['consumer'] = handle
        return handle
    finally:
        adapter.env.pop('A5_R3_STATE', None)
        adapter.env.pop('A5_R3_FAULT', None)


def business_cycle(adapter, evidence):
    actor = adapter.manifest['actors'][0]
    session = HttpSession(adapter.manifest, actor)
    try:
        session.verify()
        load = ActorLoad(adapter.manifest, actor, session, time.perf_counter())
        load.cycle()
        write_new(evidence / 'post-recovery-http.json', {'requests': load.rows, 'expected': load.expected})
    finally:
        session.close()
    expected = load.expected[0]
    snap = adapter._checked_mysql_snapshot()
    attempts = {r['attempt_id']: r for r in snap['attempts']}
    receipts = {r['command_id']: r for r in snap['receipts']}
    attempt = attempts[expected['attempt_id']]
    receipt = receipts[expected['command_id']]
    require(attempt['actor_id'] == actor['actor_id'] and attempt['revision'] == 2 and
            attempt['score'] == 100 and attempt['completed'] and
            receipt['payload_fingerprint'] == expected['expected_fingerprint'] and not receipt['error'],
            'post-recovery business cycle failed')
    kafka = wait_for(lambda: (s if drained((s := adapter._checked_kafka_snapshot())['partitions']) else None),
                     'post-recovery queue not drained')
    write_new(evidence / 'post-recovery-mysql.json', snap)
    write_new(evidence / 'post-recovery-kafka.json', kafka)


def assert_restarted(harness, before):
    harness.monitor_checkpoint()
    after = {role: handle.pid for role, handle in harness.children.items()}
    require(harness.restart_count == 1 and all(before[r] == after[r] for r in ('mysql', 'kafka')) and
            all(before[r] != after[r] for r in APP_ROLES), 'incorrect recovery process identities')
    write_new(harness.evidence / 'restarted-pids.json', {'before': before, 'after': after})


def prepare_events(adapter):
    actor = adapter.manifest['actors'][0]
    session = HttpSession(adapter.manifest, actor)
    try:
        session.verify()
        status, _, location = session.request('/practice/cases/%s/start/' % adapter.manifest['case_id'], {})
        match = re.fullmatch(r'/practice/([1-9][0-9]*)/edit/', location or '')
        require(status == 302 and match is not None, 'could not start isolated recovery attempt')
        attempt = int(match[1])
    finally:
        session.close()

    def event(revision, action='save', memo=None):
        _, vouchers = submission(memo or f'recovery-{revision}')
        return dict(schema=2, command=str(uuid4()), actor=actor['actor_id'], kind='practice',
                    pk=attempt, action=action, data=dict(revision=revision, vouchers=vouchers))

    # An ahead-of-state command, 60 ordered writes, an identical duplicate,
    # a conflicting UUID, a stale revision, then the final scored submission.
    ordered = [event(i) for i in range(60)]
    ahead, stale, final = event(90), event(0, memo='stale'), event(60, 'submit')
    conflicting = {**ordered[0], 'data': {**ordered[0]['data'], 'vouchers': event(0, memo='conflict')['data']['vouchers']}}
    events = [ordered[0], ahead, ordered[0], conflicting, *ordered[1:], stale, final]
    return events, ordered, ahead, stale, final


def publish_events(adapter, events, evidence):
    from confluent_kafka import Producer
    require(adapter._owned('kafka', adapter.children['kafka']), 'unowned broker')
    sender = Producer({'bootstrap.servers': f"127.0.0.1:{adapter.plan['ports']['kafka']}",
                       'acks': 'all', 'enable.idempotence': True, 'message.timeout.ms': 8000})
    delivery = []
    def delivered(error, msg):
        delivery.append({'error': error is not None, 'partition': msg.partition(), 'offset': msg.offset()})
    for event in events:
        sender.produce(adapter.plan['topics'][0], key=str(event['pk']).encode(),
                       value=json.dumps(event, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode(),
                       on_delivery=delivered)
    require(sender.flush(12) == 0 and len(delivery) == len(events) and
            all(not d['error'] and d['partition'] == 0 for d in delivery), 'recovery message delivery failed')
    write_new(evidence / 'published.json', {'events': events, 'delivery': delivery})


def consumer_recovery(adapter, supervisor, harness, evidence):
    events, ordered, ahead, stale, final = prepare_events(adapter)
    initial = adapter._checked_mysql_snapshot()
    before = adapter._checked_kafka_snapshot()
    write_new(evidence / 'initial-mysql.json', initial)
    write_new(evidence / 'initial-kafka.json', before)
    supervisor._stop('consumer')
    retire(adapter, 'consumer', 'warmup')
    publish_events(adapter, events, evidence)
    pending = adapter._checked_kafka_snapshot()
    write_new(evidence / 'pending-kafka.json', pending)
    topic = adapter.plan['topics'][0]+':0'
    require(pending['partitions'][topic]['high'] - pending['partitions'][topic]['committed'] == len(events),
            'positive actual lag not established')

    rollback = start_fault(adapter, supervisor, 'rollback')
    require(rollback.wait(100) != 0 and adapter._file('rollback-barrier.json').is_file(), 'rollback injection missing')
    rolled_back = adapter._checked_mysql_snapshot()
    rollback_offsets = adapter._checked_kafka_snapshot()
    write_new(evidence / 'rollback-mysql.json', rolled_back)
    write_new(evidence / 'rollback-kafka.json', rollback_offsets)
    require(rolled_back == initial and rollback_offsets == pending, 'transaction failure changed DB or committed offsets')
    del supervisor.owned['consumer']
    retire(adapter, 'consumer', 'rollback')

    fault = start_fault(adapter, supervisor, 'postcommit')
    wait_for(lambda: adapter._file('postcommit-barrier.json').is_file() and fault.poll() is None,
             'real DB-commit/broker-commit window not reached')
    mid = adapter._checked_mysql_snapshot()
    mid_kafka = adapter._checked_kafka_snapshot()
    marker = json.loads(adapter._file('postcommit-barrier.json').read_text(encoding='utf-8'))
    write_new(evidence / 'postcommit-window.json', marker)
    write_new(evidence / 'postcommit-mysql.json', mid)
    write_new(evidence / 'postcommit-kafka.json', mid_kafka)
    committed_attempt = next(row for row in mid['attempts'] if row['attempt_id'] == final['pk'])
    require(committed_attempt['revision'] > 0 and mid != initial and mid_kafka == pending and marker['offsets'] and
            all(item['offset'] > pending['partitions'][item['topic']+':'+str(item['partition'])]['committed']
                for item in marker['offsets']), 'durable commit with real uncommitted Kafka offset unproven')
    before_pids = {r: h.pid for r, h in supervisor.owned.items()}
    # Terminate only the retained handle to the dedicated fault worker.
    require(adapter.children['consumer'] is fault and fault.poll() is None, 'foreign consumer')
    fault.terminate()
    require(fault.wait(15) != 0, 'fault worker did not fail')
    assert_restarted(harness, before_pids)
    after = wait_for(lambda: (s if drained((s := adapter._checked_kafka_snapshot())['partitions']) else None),
                     'real broker lag did not drain', seconds=150)
    mysql = adapter._checked_mysql_snapshot()
    ledger = kafka_ledger(adapter.audit, before, after)
    for name, value in [('after-mysql', mysql), ('after-kafka', after), ('kafka-ledger', ledger)]:
        write_new(evidence / (name+'.json'), value)
    receipts = {r['command_id']: r for r in mysql['receipts']}
    old = {r['command_id']: r for r in initial['receipts']}
    middle = {r['command_id']: r for r in mid['receipts']}
    require(all(receipts.get(k) == v for k, v in middle.items()), 'replayed receipt changed')
    expected = {e['command']: e for e in [*ordered, ahead, stale, final]}
    require(set(receipts)-set(old) == set(expected) and all(receipts.get(k) == v for k, v in old.items()),
            'receipt count or identities changed')
    for command, event in expected.items():
        row = receipts[command]
        require(row['actor_id'] == event['actor'] and row['payload_fingerprint'] == digest(event) and
                bool(row['error']) == (event in (ahead, stale)), 'wrong command outcome/fingerprint')
    attempt = next(r for r in mysql['attempts'] if r['attempt_id'] == final['pk'])
    require(attempt['revision'] == 61 and attempt['completed'] and attempt['score'] == 100 and
            attempt['actor_id'] == final['actor'] and attempt['vouchers_sha256'] == digest(final['data']['vouchers']),
            'recovery attempt state incorrect')
    require(len(mysql['rejected']) == len(initial['rejected'])+1 and
            len(ledger['records']) == len(events) and all(
                row['key'] == str(event['pk']) and row['payload_sha256'] == digest(event) and
                row['command_id'] == event['command'] and row['topic_partition'] == topic
                for row, event in zip(ledger['records'], events)), 'actual message ledger/quarantine mismatch')
    require(after['partitions'][topic]['committed'] == pending['partitions'][topic]['high'],
            'final real committed offset mismatch')
    return {'published': len(events), 'receipts': len(expected), 'revision': attempt['revision'],
            'initial_lag': len(events), 'final_lag': 0, 'score': attempt['score']}


def crash_mysql(adapter, handle):
    import ctypes
    from ctypes import wintypes as wt
    from tools.a5_r3_windows import process_children, tcp_listeners

    require(adapter._owned('mysql', handle), 'unowned MySQL guardian')
    binary = adapter.binaries['mysqld']
    children = process_children(handle.pid, binary)
    listeners = {pid for address, port, pid in tcp_listeners()
                 if address == '127.0.0.1' and port == adapter.plan['ports']['mysql']}
    require(len(listeners) == 1 and listeners <= (children | {handle.pid}), 'unexpected MySQL listener')
    pid = next(iter(listeners))
    if pid == handle.pid:
        handle.terminate()
        return
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel.OpenProcess.restype = wt.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
    kernel.TerminateProcess.argtypes = [wt.HANDLE, wt.UINT]
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    child = kernel.OpenProcess(0x1000 | 1, False, pid)
    require(child, 'isolated MySQL child access denied')
    try:
        size = wt.DWORD(32768)
        path = ctypes.create_unicode_buffer(size.value)
        require(kernel.QueryFullProcessImageNameW(child, 0, path, ctypes.byref(size)) and
                Path(path.value).resolve() == binary and pid in process_children(handle.pid, binary),
                'MySQL child process identity changed')
        require(kernel.TerminateProcess(child, 99), 'MySQL crash injection failed')
    finally:
        kernel.CloseHandle(child)


def backend_probe_statements(namespace):
    require(isinstance(namespace, str) and re.fullmatch(r'a507r3_[a-f0-9]{12}', namespace),
            'invalid backend probe namespace')
    table = f'`{namespace}`.practice_practiceattempt'
    return (f'UPDATE {table} SET revision=revision+100 WHERE id=%s',
            f'SELECT revision FROM {table} WHERE id=%s')


def backend_recovery(adapter, supervisor, harness, evidence, mode):
    mysql_before = adapter._checked_mysql_snapshot()
    kafka_before = adapter._checked_kafka_snapshot()
    require(drained(kafka_before['partitions']), 'backend fault requires drained queue')
    write_new(evidence/'backend-before-mysql.json', mysql_before)
    write_new(evidence/'backend-before-kafka.json', kafka_before)
    old_pids = {r: h.pid for r, h in supervisor.owned.items()}
    handle = supervisor.owned[mode]
    require(adapter._owned(mode, handle), 'unowned backend')
    if mode == 'mysql':
        # An independently visible transaction is deliberately never committed.
        # The root probe connection has no default schema, so qualify the table.
        update_sql, select_sql = backend_probe_statements(adapter.plan['namespace'])
        db = adapter._root_db()
        try:
            row = mysql_before['attempts'][0]
            with db.cursor() as cursor:
                cursor.execute('START TRANSACTION')
                cursor.execute(update_sql, (row['attempt_id'],))
                cursor.execute(select_sql, (row['attempt_id'],))
                require(cursor.fetchone()[0] == row['revision']+100, 'uncommitted write not observed')
            require(adapter._checked_mysql_snapshot() == mysql_before, 'uncommitted write leaked')
            crash_mysql(adapter, handle)
            require(handle.wait(30) != 0, 'MySQL crash was not observed')
        finally:
            db.close()
    else:
        handle.terminate()
        require(handle.wait(30) != 0, 'Kafka crash was not observed')
    backend_ports = ('mysql',) if mode=='mysql' else ('kafka','controller')
    adapter._free({adapter.plan['ports'][r] for r in backend_ports})
    try:
        harness.monitor_checkpoint()
    except RuntimeError as error:
        require(str(error).startswith(mode+' exited with code'), 'wrong backend failure detection')
    else:
        raise RuntimeError('backend failure not recognized')
    require(harness.restart_count == 0 and {r: h.pid for r,h in supervisor.owned.items()} == old_pids,
            'backend failure triggered unintended restart')
    write_new(evidence/'backend-failure.json', {'role': mode, 'old_pid': handle.pid,
        'exit_code': handle.poll(), 'automatic_restart_count': harness.restart_count})

    # Operator-controlled recovery after the backend identity and free ports
    # are inspected. Keep the existing data directories and cluster identities.
    for role in ('nginx', 'web2', 'web1', 'consumer'):
        supervisor._stop(role)
    del supervisor.owned[mode]
    retire(adapter, mode, 'crashed')
    supervisor._start(mode)
    require(supervisor.owned[mode].pid != old_pids[mode], 'backend did not restart')
    restored_mysql = adapter._checked_mysql_snapshot()
    restored_kafka = adapter._checked_kafka_snapshot()
    require(restored_mysql == mysql_before and restored_kafka == kafka_before,
            'same-directory recovery changed durable data, instance ID, or offsets')
    write_new(evidence/'backend-restored-mysql.json', restored_mysql)
    write_new(evidence/'backend-restored-kafka.json', restored_kafka)
    harness.start_apps()
    return {'automatic_restart_count': 0, 'manual_restart': True,
            'same_database_and_cluster_identity': True, 'uncommitted_transaction_rolled_back': mode=='mysql'}


def run(adapter, supervisor, evidence, mode):
    harness = RecoveryHarness(adapter, supervisor, evidence)
    if mode == 'consumer':
        summary = consumer_recovery(adapter, supervisor, harness, evidence)
    elif mode in ('mysql', 'kafka'):
        summary = backend_recovery(adapter, supervisor, harness, evidence, mode)
    else:
        before = {r: h.pid for r, h in supervisor.owned.items()}
        handle = supervisor.owned[mode]
        require(adapter._owned(mode, handle), 'failure target not owned')
        if mode == 'nginx':
            # Fast Nginx stop closes its own master and workers; the campus
            # supervisor observes their unexpected exit and rebuilds the group.
            adapter._run([*adapter._nginx_args(), '-s', 'stop'], 'nginx-injected-stop', timeout=15)
            handle.wait(30)
        else:
            handle.terminate()
            require(handle.wait(15) != 0, 'Web failure was not injected')
        assert_restarted(harness, before)
        summary = {}
    business_cycle(adapter, evidence)
    result = {'pass': True, 'mode': mode, 'restart_count': harness.restart_count, **summary}
    write_new(evidence / 'recovery-result.json', result)
    return result
