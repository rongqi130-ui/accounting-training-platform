"""Prepare two legitimate R3 business messages before a separately approved run.

No live entry point, offset mutation, artificial acknowledgements or Kafka
connection defaults. The real consumer must apply BOTH messages and commit
them before a measured campaign can start.
"""
from uuid import uuid4
from pathlib import Path
import time

from tools.a5_r3_audit import digest
from tools.a5_r3_http import submission
from tools.a5_r3_deployment import checked_plan
from tools.a5_r3_fixture import check_django
from tools.a5_r3_snapshot import require, validate_config


def _prepare_rows(config):
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Group
    from django.db import transaction
    from practice.access import can_practice
    from practice.models import PracticeAttempt
    from practice.services import start_attempt
    from teaching.models import Case, Classroom, Team, Task, CommandReceipt, RejectedMessage
    from teaching.services import save_enrollment, publish_tasks, TEACHER_GROUP

    f, ns = config['fixture'], config['namespace']
    User = get_user_model()
    with transaction.atomic():
        users = list(User.objects.order_by('pk'))
        require({u.pk for u in users} == set(f['actor_ids']) | {f['foreign_actor_id']} and
                all(u.username.startswith(ns+'-') for u in users), 'nonfixture users')
        require(not any(m.objects.exists() for m in (Classroom, Task, CommandReceipt, RejectedMessage)), 'warmup is not fresh')
        sentinel = PracticeAttempt.objects.get(pk=f['foreign_attempt_id'], student_id=f['foreign_actor_id'], case_id=f['case_id'])
        require(PracticeAttempt.objects.count() == 1 and sentinel.revision == 0 and sentinel.completed_at is None,
                'unexpected initial practice state')
        people = {u.pk: u for u in users}
        teacher = people[f['foreign_actor_id']]
        students = [people[i] for i in f['actor_ids'][:3]]
        require(all(can_practice(people[i]) for i in f['actor_ids']), 'invalid synthetic student')
        # The sentinel is never a measured actor. Retain its foreign attempt.
        teacher.groups.add(Group.objects.get_or_create(name=TEACHER_GROUP)[0])
        classroom = Classroom.objects.create(teacher=teacher, name=ns+'-warmup')
        team = Team.objects.create(classroom=classroom, name='warmup-team')
        for student in students:
            save_enrollment(classroom, student, team)
        b01 = Case.objects.get(code='B01', version=1, mode=Case.Mode.TEAM)
        publish_tasks(classroom, b01, uuid4())
        task = Task.objects.get(publication__classroom=classroom, team=team)
        attempt = start_attempt(students[0], sentinel.case)
        _, vouchers = submission(ns+'-warmup')
        # Use the same command envelope and consumer handlers as production.
        practice = dict(schema=2, command=str(uuid4()), actor=students[0].pk, kind='practice', pk=attempt.pk,
                        action='submit', data=dict(revision=0, vouchers=vouchers))
        roles = dict(schema=2, command=str(uuid4()), actor=teacher.pk, kind='roles', pk=task.pk, action='assign',
                     data=dict(revision='0', maker=str(students[0].pk), reviewer=str(students[1].pk), cashier=str(students[2].pk)))
        require(all(can_practice(people[i]) for i in f['actor_ids']), 'warmup changed measured student role')
        return [practice, roles]


def prepare(plan, config):
    """Guarded future DB-only preparation after checking a genuinely empty broker."""
    from django.db import connection
    from django.conf import settings
    checked_plan(plan); validate_config(config)
    require(plan['namespace'] == config['namespace'] and plan['ports']['mysql'] == config['mysql_port'] and
            plan['ports']['kafka'] == config['kafka_port'], 'warmup plan mismatch')
    check_django({**config, 'port': plan['ports']['nginx'], 'marker': plan['marker']}, connection, settings)
    return _prepare_rows(config)


def initial_watermark(config, snapshot):
    validate_config(config)
    ns = config['namespace']
    topics = {f'accounting.{ns}.practice.draft.v1:0', f'accounting.{ns}.teaching.task.v1:0'}
    require(snapshot.get('namespace') == ns and snapshot.get('cluster_id') == config['cluster_id'] and
            snapshot.get('group') == f'accounting.{ns}.practice.draft.v1.writer' and
            set(snapshot.get('partitions', {})) == topics, 'wrong warmup broker identity')
    require(all(p == dict(low=0, high=0, committed=-1001) or p == dict(low=0, high=0, committed=0)
                for p in snapshot['partitions'].values()), 'warmup requires two genuinely empty topics')


def prove(config, events, mysql_before, mysql_after, kafka_before, kafka_after, ledger, domain):
    """Require receipts, exact payload hashes, actual watermarks and domain state.

    `domain` is independently read from the B01 exercise/handoff, not derived
    from the submitted command. No fabricated success from receipt alone.
    """
    initial_watermark(config, kafka_before)
    f, ns = config['fixture'], config['namespace']
    require(len(events) == 2, 'two warmup commands required')
    a, b = events
    require(a['kind'] == 'practice' and a['action'] == 'submit' and a['actor'] == f['actor_ids'][0] and
            b['kind'] == 'roles' and b['action'] == 'assign' and b['actor'] == f['foreign_actor_id'] and
            a['command'] != b['command'], 'wrong warmup actors/actions')
    _, correct_vouchers = submission(ns+'-warmup')
    require(a['schema'] == b['schema'] == 2 and a['data'] == dict(revision=0, vouchers=correct_vouchers) and
            b['data'] == dict(revision='0', maker=str(f['actor_ids'][0]), reviewer=str(f['actor_ids'][1]),
                              cashier=str(f['actor_ids'][2])), 'warmup command content mismatch')
    for snap in (mysql_before, mysql_after):
        require(snap.get('kind') == 'mysql-snapshot' and snap.get('database') == ns and
                snap.get('namespace') == ns and snap.get('server_uuid') == config['server_uuid'] and
                snap.get('version') == '8.0.23' and snap.get('fixture') == f and snap.get('consistent_read') is True and
                snap.get('rejected') == [], 'invalid warmup MySQL snapshot')
    require(mysql_before['receipts'] == [], 'unexpected prewarmup receipt')
    old_attempts = {r['attempt_id']: r for r in mysql_before['attempts']}
    new_attempts = {r['attempt_id']: r for r in mysql_after['attempts']}
    require(set(old_attempts) == {f['foreign_attempt_id']} and set(new_attempts) == {f['foreign_attempt_id'], a['pk']} and
            old_attempts[f['foreign_attempt_id']] == new_attempts[f['foreign_attempt_id']], 'warmup changed sentinel or unrelated attempt')
    attempt = new_attempts[a['pk']]
    require(attempt['actor_id'] == a['actor'] and attempt['case_id'] == f['case_id'] and attempt['completed'] is True and
            attempt['score'] == 100 and attempt['revision'] == 1 and attempt['vouchers_sha256'] == digest(a['data']['vouchers']),
            'warmup practice not committed correctly')
    receipts = {r['command_id']: r for r in mysql_after['receipts']}
    require(len(mysql_after['receipts']) == 2 and set(receipts) == {e['command'] for e in events} and all(
        receipts[e['command']]['actor_id'] == e['actor'] and receipts[e['command']]['error'] == '' and
        receipts[e['command']]['payload_fingerprint'] == digest(e) for e in events), 'warmup receipt failure')
    require(domain == dict(task_id=b['pk'], teacher_id=b['actor'], revision=1, stage='ready',
        maker_id=f['actor_ids'][0], reviewer_id=f['actor_ids'][1], cashier_id=f['actor_ids'][2], handoff_count=1,
        handoff_actor_id=b['actor'], handoff_action='assigned'), 'warmup B01 domain state mismatch')
    require(kafka_after.get('namespace') == ns and kafka_after.get('cluster_id') == kafka_before['cluster_id'] and
            kafka_after.get('group') == kafka_before['group'] and set(kafka_after['partitions']) == set(kafka_before['partitions']) and
            all(p == dict(low=0, high=1, committed=1) for p in kafka_after['partitions'].values()), 'warmup offsets not actually drained')
    require(ledger.get('namespace') == ns and ledger.get('cluster_id') == config['cluster_id'] and len(ledger['records']) == 2,
            'wrong warmup ledger')
    records = {r['topic_partition']: r for r in ledger['records']}
    for event, suffix in zip(events, ('practice.draft.v1:0', 'teaching.task.v1:0')):
        record = records.get(f'accounting.{ns}.{suffix}', {})
        require(record.get('offset') == 0 and record.get('schema') == 2 and record.get('key') == str(event['pk']) and
                record.get('actor_id') == event['actor'] and record.get('attempt_id') == event['pk'] and
                record.get('command_id') == event['command'] and record.get('payload_sha256') == digest(event), 'warmup ledger mismatch')
    return dict(kind='warmup-proof-not-capacity', namespace=ns, events_sha256=digest(events),
                mysql_before_sha256=digest(mysql_before), mysql_after_sha256=digest(mysql_after),
                kafka_before_sha256=digest(kafka_before), kafka_after_sha256=digest(kafka_after),
                ledger_sha256=digest(ledger), domain_sha256=digest(domain))


def read_domain(task_id):
    """Future caller must bind to verified isolated DB before this ORM read."""
    from finance_roles.models import Exercise
    exercise = Exercise.objects.select_related('task__publication__classroom').get(task_id=task_id)
    handoff = exercise.handoffs.get()
    return dict(task_id=task_id, teacher_id=exercise.task.publication.classroom.teacher_id,
                revision=exercise.revision, stage=exercise.stage, maker_id=exercise.maker_id,
                reviewer_id=exercise.reviewer_id, cashier_id=exercise.cashier_id, handoff_count=exercise.handoffs.count(),
                handoff_actor_id=handoff.actor_id, handoff_action=handoff.action)


def capture(output, config, *, read_mysql, read_kafka, prepare_events, publish, read_ledger, domain_reader):
    """Explicit adapter coordinator. Requires prior approval for live adapters.

    Publish exactly once per event. No retry if acknowledgement is uncertain.
    Read-only polling must see both actual committed offsets, not guessed ones.
    """
    from tools.a5_r3_runner import write_new
    validate_config(config)
    output = Path(output)
    output.mkdir(exist_ok=False)
    write_new(output/'started.json', {'state': 'incomplete', 'namespace': config['namespace']})
    try:
        before_db, before_kafka = read_mysql(), read_kafka()
        write_new(output/'mysql_before.json', before_db)
        write_new(output/'kafka_before.json', before_kafka)
        initial_watermark(config, before_kafka)
        require(before_db.get('kind') == 'mysql-snapshot' and before_db.get('database') == config['namespace'] and
                before_db.get('namespace') == config['namespace'] and before_db.get('version') == '8.0.23' and
                before_db.get('consistent_read') is True and before_db.get('fixture') == config['fixture'] and
                before_db.get('server_uuid') == config['server_uuid'] and
                before_db.get('attempts') and len(before_db['attempts']) == 1 and before_db.get('receipts') == [] and
                before_db.get('rejected') == [], 'warmup before snapshot not fresh')
        sentinel = before_db['attempts'][0]
        require(sentinel.get('attempt_id') == config['fixture']['foreign_attempt_id'] and
                sentinel.get('actor_id') == config['fixture']['foreign_actor_id'] and
                sentinel.get('case_id') == config['fixture']['case_id'] and sentinel.get('revision') == 0 and
                sentinel.get('completed') is False, 'warmup sentinel mismatch')
        events = prepare_events()
        write_new(output/'events.json', events)
        require(len(events) == 2 and events[0]['kind'] == 'practice' and events[1]['kind'] == 'roles', 'wrong warmup events')
        for event, suffix in zip(events, ('practice.draft.v1', 'teaching.task.v1')):
            publish(event, destination=f"accounting.{config['namespace']}.{suffix}", key=str(event['pk']).encode())
        deadline = time.monotonic()+20
        with (output/'kafka_progress.jsonl').open('x', encoding='utf-8') as file:
            while True:
                import json
                require(time.monotonic() < deadline, 'warmup confirmation timeout')
                after_kafka = read_kafka()
                file.write(json.dumps(after_kafka, ensure_ascii=False)+'\n'); file.flush()
                require(time.monotonic() < deadline, 'warmup confirmation timeout')
                require(after_kafka.get('cluster_id') == config['cluster_id'] and after_kafka.get('group') == before_kafka['group'] and
                        set(after_kafka['partitions']) == set(before_kafka['partitions']) and all(
                            p['low'] == 0 and p['high'] in (0, 1) and p['committed'] in (-1001, 0, 1) and
                            p['committed'] <= p['high'] for p in after_kafka['partitions'].values()), 'unexpected warmup broker mutation')
                if all(p == dict(low=0, high=1, committed=1) for p in after_kafka['partitions'].values()):
                    break
                time.sleep(.35)
        after_db = read_mysql()
        ledger = read_ledger(before_kafka, after_kafka)
        domain = domain_reader(events[1]['pk'])
        for name, value in [('mysql_after', after_db), ('kafka_after', after_kafka), ('ledger', ledger), ('domain', domain)]:
            write_new(output/(name+'.json'), value)
        proof = prove(config, events, before_db, after_db, before_kafka, after_kafka, ledger, domain)
        write_new(output/'proof.json', proof)
        return proof
    except Exception as exc:
        write_new(output/'failed.json', dict(state='failed', error_type=type(exc).__name__))
        raise


def review(output, config):
    """Read proof back from independent archived fragments; return actual baseline."""
    import json
    p = Path(output)
    require(not (p/'failed.json').exists(), 'warmup failed')
    values = {name: json.loads((p/(name+'.json')).read_text(encoding='utf-8')) for name in
              ('events', 'mysql_before', 'mysql_after', 'kafka_before', 'kafka_after', 'ledger', 'domain', 'proof')}
    actual = prove(config, *(values[k] for k in ('events', 'mysql_before', 'mysql_after', 'kafka_before', 'kafka_after', 'ledger', 'domain')))
    require(actual == values['proof'], 'warmup proof digest mismatch')
    return {'mysql_after': values['mysql_after'], 'kafka_after': values['kafka_after']}
