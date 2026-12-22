"""Synthetic R3 fixture provisioning, for a separately approved isolated stack only.

No service startup or Kafka offset manipulation. The caller must provision a
fresh migrated database and stop all other writers before calling provision.
Session secrets must stay in the ignored local-state directory.
"""
import json
import os
from pathlib import Path
import re

from tools.a5_r3_http import validate_manifest
from tools.a5_r3_snapshot import validate_config, require


ROOT = Path(__file__).resolve().parents[1]


def validate_plan(plan):
    ns = plan.get('namespace')
    require(isinstance(ns, str) and re.fullmatch(r'a507r3_[a-f0-9]{12}', ns), 'invalid fixture namespace')
    ports = [plan.get(k) for k in ('mysql_port', 'kafka_port', 'port')]
    require(all(type(p) is int and 29000 <= p < 29100 for p in ports) and len(set(ports)) == 3,
            'distinct reserved ports required')
    require(plan.get('host') == '127.0.0.1' and plan.get('database') == ns, 'isolated database required')
    require(isinstance(plan.get('marker'), str) and re.fullmatch(r'[a-f0-9]{32}', plan['marker']), 'invalid marker')
    # Validate the audit credentials and identity before mutating anything.
    validate_config({**plan, 'fixture': dict(actor_ids=list(range(1, 101)), case_id=1,
                                               foreign_attempt_id=1, foreign_actor_id=101)})
    return plan


def check_django(plan, connection, settings):
    db = connection.settings_dict
    require(connection.vendor == 'mysql' and db['NAME'] == plan['namespace'] and db['HOST'] == '127.0.0.1'
            and str(db['PORT']) == str(plan['mysql_port']), 'refusing non-isolated Django database')
    require(settings.DRAFT_KAFKA_ENABLED and settings.DRAFT_KAFKA_NAMESPACE == plan['namespace']
            and settings.DRAFT_KAFKA_SERVERS == f"127.0.0.1:{plan['kafka_port']}", 'wrong isolated Kafka profile')
    require(bool(os.environ.get('ACCOUNTING_SECRET_KEY')) and settings.SECRET_KEY == os.environ['ACCOUNTING_SECRET_KEY']
            and settings.SESSION_ENGINE == 'django.contrib.sessions.backends.db', 'shared explicit session key required')
    with connection.cursor() as cur:
        cur.execute('SELECT DATABASE(), @@server_uuid, VERSION()')
        require(cur.fetchone() == (plan['namespace'], plan['server_uuid'], '8.0.23'), 'wrong database identity')


def _seed_rows(plan):
    from django.contrib.auth import get_user_model, SESSION_KEY, BACKEND_SESSION_KEY, HASH_SESSION_KEY
    from django.contrib.sessions.backends.db import SessionStore
    from django.contrib.sessions.models import Session
    from django.db import transaction
    from django.middleware.csrf import _get_new_csrf_string
    from practice.catalog import available_cases
    from practice.models import PracticeAttempt
    from practice.services import start_attempt
    from teaching.models import CommandReceipt, RejectedMessage

    User = get_user_model()
    with transaction.atomic():
        require(not any(model.objects.exists() for model in (User, Session, PracticeAttempt, CommandReceipt, RejectedMessage)),
                'fixture database is not fresh; do not reuse or delete existing data')
        case = available_cases().get(code='A01', version=1)
        actors = []
        for i in range(101):
            user = User(username=f"{plan['namespace']}-student-{i+1:03d}")
            user.set_unusable_password()
            user.save(force_insert=True)
            if i == 100:
                sentinel = start_attempt(user, case)
                continue
            session = SessionStore()
            session[SESSION_KEY] = str(user.pk)
            session[BACKEND_SESSION_KEY] = 'django.contrib.auth.backends.ModelBackend'
            session[HASH_SESSION_KEY] = user.get_session_auth_hash()
            session.create()
            actors.append(dict(actor_id=user.pk, session=session.session_key, csrf=_get_new_csrf_string()))
        manifest = validate_manifest(dict(namespace=plan['namespace'], host=plan['host'], port=plan['port'],
            marker=plan['marker'], case_id=case.pk, foreign_attempt_id=sentinel.pk, actors=actors))
        audit = validate_config({k: plan[k] for k in ('namespace', 'host', 'database', 'mysql_port', 'kafka_port',
            'mysql_user', 'mysql_password', 'server_uuid', 'cluster_id')} | {'fixture': dict(
            actor_ids=[a['actor_id'] for a in actors], case_id=case.pk, foreign_attempt_id=sentinel.pk,
            foreign_actor_id=sentinel.student_id)})
    return manifest, audit


def provision(plan):
    """Explicit future operator entry point; no implicit setup or retry."""
    from django.conf import settings
    from django.db import connection
    validate_plan(plan)
    state = ROOT / '.local-state' / plan['namespace']
    require(state.is_dir() and state.resolve().parent == (ROOT / '.local-state').resolve(), 'reserved state directory required')
    check_django(plan, connection, settings)
    # Exclusive reservation prevents two instances using the same state directory.
    with (state / 'seed-state.json').open('x', encoding='utf-8') as reservation:
        json.dump({'state': 'incomplete', 'namespace': plan['namespace']}, reservation)
    require(not any((state / f).exists() for f in ('fixture.json', 'audit.json')), 'existing fixture files')
    manifest, audit = _seed_rows(plan)
    for name, content in [('fixture.json', manifest), ('audit.json', audit)]:
        with (state / name).open('x', encoding='utf-8') as file:
            json.dump(content, file, indent=2)
    # If disk output fails, leave incomplete state and require manual review.
    (state / 'seed-state.json').write_text(json.dumps({'state': 'ready', 'namespace': plan['namespace']}), encoding='utf-8')
    return audit['fixture']
