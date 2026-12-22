"""Pure configuration preparation for a future approved R3 isolated stack.

No subprocess, socket, filesystem write or credential generation. A real
supervisor must independently verify ownership, paths, binaries and readiness.
This module intentionally has no service-launch entry point.
"""
import re

from tools.a5_r3_gate import integer
from tools.a5_r3_snapshot import require, validate_config
from tools.a5_r3_http import validate_manifest


PORT_ROLES = ('mysql', 'kafka', 'controller', 'web1', 'web2', 'nginx')
PROCESS_ROLES = ('mysql', 'kafka', 'web1', 'web2', 'consumer', 'nginx')
START_ORDER = ('reserve_fresh_paths_and_ports', 'initialize_mysql', 'start_mysql', 'verify_mysql_identity',
               'create_isolated_schema_and_accounts', 'migrate', 'seed_fixture', 'format_fresh_kafka',
               'start_kafka', 'verify_kafka_identity_and_topics', 'start_consumer', 'start_web1', 'start_web2',
               'start_nginx', 'verify_marker_and_session', 'review_business_warmup', 'verify_drained_baseline')
STOP_ORDER = ('stop_load_admission', 'drain_http', 'stop_nginx', 'stop_web2', 'stop_web1',
              'verify_queue_drained', 'stop_consumer', 'stop_kafka', 'stop_mysql', 'verify_no_owned_listeners')


def build_plan(namespace, ports, marker):
    require(isinstance(namespace, str) and re.fullmatch(r'a507r3_[a-f0-9]{12}', namespace), 'invalid isolation namespace')
    require(isinstance(marker, str) and re.fullmatch(r'[a-f0-9]{32}', marker), 'invalid HTTP marker')
    require(isinstance(ports, dict) and set(ports) == set(PORT_ROLES) and
            all(integer(p, 29000) and p < 29100 for p in ports.values()) and len(set(ports.values())) == 6,
            'six different reserved ports required')
    return dict(kind='offline-deployment-plan-not-runtime', namespace=namespace, marker=marker,
                ports=dict(ports), host='127.0.0.1', state=f'.local-state/{namespace}',
                start_order=list(START_ORDER), stop_order=list(STOP_ORDER),
                topics=[f'accounting.{namespace}.practice.draft.v1', f'accounting.{namespace}.teaching.task.v1'],
                group=f'accounting.{namespace}.practice.draft.v1.writer', threads=4)


def checked_plan(plan):
    require(isinstance(plan, dict) and plan == build_plan(plan['namespace'], plan['ports'], plan['marker']),
            'modified deployment plan')
    return plan


def render(plan):
    """Return configs and option lists only; paths relative to reserved state.

    Operator must set cwd/prefix explicitly and create the fresh subdirectories.
    No credentials are included. No fallback to existing ports/data.
    """
    checked_plan(plan)
    port, ns = plan['ports'], plan['namespace']
    kafka = f'''process.roles=broker,controller
node.id=1
controller.quorum.bootstrap.servers=127.0.0.1:{port['controller']}
listeners=PLAINTEXT://127.0.0.1:{port['kafka']},CONTROLLER://127.0.0.1:{port['controller']}
advertised.listeners=PLAINTEXT://127.0.0.1:{port['kafka']}
controller.listener.names=CONTROLLER
inter.broker.listener.name=PLAINTEXT
listener.security.protocol.map=CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT
log.dirs=kafka-data
num.partitions=1
offsets.topic.replication.factor=1
transaction.state.log.replication.factor=1
transaction.state.log.min.isr=1
group.initial.rebalance.delay.ms=0
auto.create.topics.enable=false
'''
    nginx = f'''worker_processes 1;
pid logs/nginx.pid;
error_log logs/error.log warn;
events {{ worker_connections 2048; }}
http {{
    access_log logs/access.log;
    client_body_temp_path client_body_temp;
    proxy_temp_path proxy_temp;
    fastcgi_temp_path fastcgi_temp;
    uwsgi_temp_path uwsgi_temp;
    scgi_temp_path scgi_temp;
    client_max_body_size 4m;
    keepalive_timeout 65;
    upstream fixture_backend {{
        server 127.0.0.1:{port['web1']};
        server 127.0.0.1:{port['web2']};
        keepalive 64;
    }}
    server {{
        listen 127.0.0.1:{port['nginx']};
        server_name 127.0.0.1;
        add_header X-A5-R3-Fixture {plan['marker']} always;
        location / {{
            proxy_hide_header X-A5-R3-Fixture;
            proxy_pass http://fixture_backend;
            proxy_http_version 1.1;
            proxy_set_header Connection "";
            proxy_set_header Host $http_host;
            proxy_connect_timeout 5s;
            proxy_read_timeout 120s;
            proxy_send_timeout 120s;
            proxy_next_upstream off;
        }}
    }}
}}
'''
    env = dict(ACCOUNTING_MYSQL_DATABASE=ns, ACCOUNTING_MYSQL_HOST='127.0.0.1',
               ACCOUNTING_MYSQL_PORT=str(port['mysql']), ACCOUNTING_DRAFT_KAFKA='1',
               ACCOUNTING_KAFKA_NAMESPACE=ns, ACCOUNTING_KAFKA_SERVERS=f"127.0.0.1:{port['kafka']}",
               ACCOUNTING_CAMPUS_ADDRESS=f"127.0.0.1:{port['nginx']}", ACCOUNTING_DB_CONN_MAX_AGE='0')
    return dict(mysql_options=['--no-defaults', '--datadir=mysql-data', '--mysqlx=OFF', '--skip-log-bin',
                    '--bind-address=127.0.0.1', f"--port={port['mysql']}", '--innodb-buffer-pool-size=256M',
                    '--max-connections=300', '--console'], kafka_properties=kafka, nginx_config=nginx, app_env=env,
                required_private_env=['ACCOUNTING_MYSQL_USER', 'ACCOUNTING_MYSQL_PASSWORD', 'ACCOUNTING_SECRET_KEY'],
                web_options={role: ['-m', 'platform_config.serve_campus', '--threads', '4', '--bind-address',
                                    f'127.0.0.1:{port[role]}', '--stop-file', f'{role}.stop'] for role in ('web1', 'web2')})


def validate_bindings(plan, manifest, audit, runtime):
    """Cross-check supplied runtime records; NOT independent proof of ownership."""
    checked_plan(plan)
    validate_manifest(manifest)
    validate_config(audit)
    port = plan['ports']
    require(plan['namespace'] == manifest['namespace'] == audit['namespace'] == runtime.get('namespace'), 'namespace mismatch')
    require(manifest['port'] == port['nginx'] and manifest['marker'] == plan['marker'] and
            audit['mysql_port'] == port['mysql'] and audit['kafka_port'] == port['kafka'], 'fixture port/marker mismatch')
    f = audit['fixture']
    require(f['actor_ids'] == [a['actor_id'] for a in manifest['actors']] and f['case_id'] == manifest['case_id'] and
            f['foreign_attempt_id'] == manifest['foreign_attempt_id'], 'fixture identity mismatch')
    require(runtime.get('ports') == port and runtime.get('server_uuid') == audit['server_uuid'] and
            runtime.get('cluster_id') == audit['cluster_id'], 'runtime identity mismatch')
    pids = runtime.get('pids')
    require(isinstance(pids, dict) and set(pids) == set(PROCESS_ROLES) and
            all(integer(p, 1) for p in pids.values()) and len(set(pids.values())) == 6, 'invalid runtime PIDs')
    return pids
