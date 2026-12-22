"""Private Django worker functions for the future R3 Windows adapter.

No standalone CLI. Called in a Django subprocess with the checked isolated
app environment. Never invoke against production or to bypass approval.
"""
import json
from pathlib import Path

from tools.a5_r3_deployment import build_plan
from tools.a5_r3_fixture import check_django
from tools.a5_r3_snapshot import validate_config, require, kafka_snapshot
from tools.a5_r3_warmup import prepare, read_domain, initial_watermark


ROOT = Path(__file__).resolve().parents[1]


def action(state, name):
    from django.conf import settings
    from django.db import connection
    from practice import draft_queue
    state = Path(state).resolve(strict=True)
    require(state.parent == (ROOT/'.local-state').resolve(), 'wrong isolated state directory')
    plan = json.loads((state/'deployment-plan.json').read_text(encoding='utf-8'))
    require(plan == build_plan(plan['namespace'], plan['ports'], plan['marker']) and state.name == plan['namespace'], 'wrong deployment plan')
    config = validate_config(json.loads((state/'audit.json').read_text(encoding='utf-8')))
    require(config['namespace'] == state.name and config['mysql_port'] == plan['ports']['mysql'] and
            config['kafka_port'] == plan['ports']['kafka'], 'worker audit identity mismatch')
    check_django(config, connection, settings)
    require(json.loads((state/'seed-state.json').read_text(encoding='utf-8')) ==
            {'state': 'ready', 'namespace': state.name}, 'seed fixture not ready')
    events_path = state/'warmup-events.json'
    if name == 'prepare':
        require(not events_path.exists(), 'warmup already prepared')
        initial_watermark(config, kafka_snapshot(config))
        events = prepare(plan, config)
        with events_path.open('x', encoding='utf-8') as file: json.dump(events, file)
        return
    events = json.loads(events_path.read_text(encoding='utf-8'))
    if name in ('publish-practice', 'publish-task'):
        i = 0 if name == 'publish-practice' else 1
        event = events[i]
        require(event['kind'] == ('practice' if i == 0 else 'roles'), 'wrong warmup event kind')
        topic = plan['topics'][i]
        snap = kafka_snapshot(config)
        require(snap['partitions'][topic+':0']['high'] == 0, 'warmup topic already contains messages')
        # Exclusive attempt marker is written BEFORE publish. Uncertain delivery
        # is deliberately not retried. Actual consumer proves success later.
        with (state/(name+'.attempted')).open('x', encoding='utf-8') as file: file.write(event['command'])
        draft_queue.publish(event, destination=topic, key=str(event['pk']).encode())
        return
    if name == 'domain':
        with (state/'warmup-domain.json').open('x', encoding='utf-8') as file: json.dump(read_domain(events[1]['pk']), file)
        return
    raise RuntimeError('unknown warmup worker action')
