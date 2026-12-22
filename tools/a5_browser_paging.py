"""Synthetic real-database seed and local Chrome paging verification."""
import json
from pathlib import Path
import shutil
import subprocess
import time

from tools.a5_r3_fixture import check_django
from tools.a5_r3_http import submission
from tools.a5_r3_snapshot import require, validate_config


ROOT = Path(__file__).resolve().parents[1]


def seed(state, count):
    from django.conf import settings
    from django.contrib.auth import get_user_model
    from django.db import connection
    from practice.services import start_attempt, save_attempt
    from teaching.models import Case

    state = Path(state).resolve(strict=True)
    require(state.parent == (ROOT / '.local-state').resolve() and count in (45, 1), 'invalid browser fixture')
    config = validate_config(json.loads((state/'audit.json').read_text(encoding='utf-8')))
    require(config['namespace'] == state.name, 'wrong browser fixture namespace')
    check_django(config, connection, settings)
    actor = get_user_model().objects.get(pk=config['fixture']['actor_ids'][0])
    case = Case.objects.get(pk=config['fixture']['case_id'])
    for index in range(count):
        attempt = start_attempt(actor, case)
        _, vouchers = submission(f'browser-{attempt.pk}')
        result = save_attempt(attempt.pk, actor, vouchers, attempt.revision, submit=True)
        require(result.completed_at is not None and result.score == 100, 'browser fixture score mismatch')


def run(adapter, evidence):
    def populate(count):
        adapter.env['A5_R3_STATE'] = str(adapter.state)
        try:
            adapter._run([*adapter._manage(), 'shell', '-c', 'import os; from tools.a5_browser_paging import seed; '
                          f'seed(os.environ["A5_R3_STATE"], {count})'], f'browser-seed-{count}', cwd=ROOT, timeout=100)
        finally:
            adapter.env.pop('A5_R3_STATE', None)

    populate(45)
    node = shutil.which('node')
    require(node is not None, 'Node.js absent')
    with adapter._file('browser-run.log').open('xb') as log:
        child = subprocess.Popen([node, str(ROOT/'tools/a5_browser_paging.mjs'), str(adapter.state), str(evidence)],
            cwd=ROOT, env=adapter.native_env, stdout=log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        deadline = time.monotonic()+80
        while time.monotonic()<deadline and child.poll() is None and not adapter._file('browser-insert-request').is_file():
            time.sleep(.25)
        if child.poll() is None and adapter._file('browser-insert-request').is_file():
            populate(1)
            adapter._write('browser-insert-done', 'done')
        require(child.wait(60) == 0, 'real browser test failed')
        result = json.loads((evidence/'browser-result.json').read_text(encoding='utf-8'))
        require(result['pass'], 'browser result failed')
        return result
    finally:
        # Node has its own bounded Chrome cleanup in finally.
        if child.poll() is None:
            child.wait(60)
