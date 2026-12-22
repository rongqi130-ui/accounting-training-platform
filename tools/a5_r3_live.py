"""Run the isolated, real Windows R3 stack and archive the nine-wave campaign."""
import argparse
import json
from pathlib import Path
import sys
import time
import traceback
from uuid import uuid4

from tools.a5_r3_deployment import PORT_ROLES, build_plan
from tools.a5_r3_runner import write_new
from tools.a5_r3_supervisor import Supervisor
from tools.a5_r3_windows import WindowsAdapter, tcp_listeners


ROOT = Path(__file__).resolve().parents[1]


def sustained(adapter, supervisor, evidence, runtime, stack, seconds):
    from tools.a5_r3_audit import reconcile
    from tools.a5_r3_gate import evaluate
    from tools.a5_r3_http import collect
    from tools.a5_r3_monitor import sample
    from tools.a5_r3_runner import capture_wave
    from tools.a5_r3_snapshot import kafka_ledger, require
    from tools.a5_r3_warmup import review

    baseline = supervisor.admit_after_warmup(lambda: review(evidence / 'warmup', adapter.audit))
    web = [runtime['pids']['web1'], runtime['pids']['web2']]
    consumer = runtime['pids']['consumer']
    wave = capture_wave(evidence / 'sustained', 100, 1, web, consumer,
        read_mysql=adapter._checked_mysql_snapshot, read_kafka=adapter._checked_kafka_snapshot,
        read_ledger=lambda a, b: kafka_ledger(adapter.audit, a, b),
        load=lambda n, r: collect(adapter.manifest, n, r, window=seconds),
        probe=lambda: sample(adapter.audit, web, consumer), previous=baseline)
    audit = reconcile(*(wave[key] for key in ('client', 'mysql_before', 'mysql_after', 'kafka_before',
                                               'kafka_after', 'ledger', 'monitor')))
    result = evaluate(dict(stack=stack, poll_profile='browser', confirmation_deadline_s=20, rounds=[audit['round']]))
    passed = (audit['pass'] and wave['client']['steady_window_s'] == seconds and
              result['issues'] == ['incomplete 20/50/100 x 3 matrix: 1/9'] and result['rounds'][0]['pass'])
    result = dict(pass_=passed, seconds=seconds, wave_gate=result)
    result['pass'] = result.pop('pass_')
    write_new(evidence / 'sustained-result.json', result)
    require(passed, 'sustained load gate failed')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--soak-seconds', type=int, choices=range(30, 601), metavar='30..600')
    modes.add_argument('--recovery', choices=('consumer', 'web1', 'nginx', 'mysql', 'kafka'))
    modes.add_argument('--legacy-f01', action='store_true')
    modes.add_argument('--browser-paging', action='store_true')
    args = parser.parse_args()
    packages = ROOT.parent / 'accounting-training-platform/.venv/Lib/site-packages'
    sys.path.insert(0, str(packages.resolve(strict=True)))
    import django
    import waitress
    import pymysql
    import confluent_kafka

    occupied = {port for _, port, _ in tcp_listeners()}
    free = [port for port in range(29000, 29100) if port not in occupied]
    if len(free) < len(PORT_ROLES):
        raise RuntimeError('insufficient isolated ports')
    namespace = 'a507r3_' + uuid4().hex[:12]
    plan = build_plan(namespace, dict(zip(PORT_ROLES, free)), uuid4().hex)
    stage = ('A5-07-SOAK' if args.soak_seconds else 'A5-06-REAL' if args.recovery else
             'A5-03-REVERIFY' if args.legacy_f01 else 'A5-05-BROWSER' if args.browser_paging else 'A5-07-R3-08-04')
    parent = ROOT.parent / 'DATA-evidence/DATA-07/A5' / stage
    parent.mkdir(exist_ok=True)
    evidence = parent / namespace
    adapter = WindowsAdapter(
        plan,
        mysqld=Path('D:/mysql-8.0.23-winx64/bin/mysqld.exe'),
        java=Path.home() / '.jdks/openjdk-17.0.2/bin/java.exe',
        kafka_libs=ROOT / '.local-state/kafka/kafka_2.13-4.1.2/libs',
        python=sys.executable,
        nginx=ROOT / '.local-state/nginx/nginx-1.26.2/nginx.exe',
        site_packages=packages,
    )
    evidence.mkdir()
    write_new(evidence / 'plan.json', plan)

    def journal(event):
        row = dict(event, timestamp=time.time())
        with (evidence / 'lifecycle.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(row) + '\n')
        print(row['step'], row['status'], flush=True)

    supervisor = Supervisor(plan, adapter, journal)
    errors = []
    result = None
    print('isolation namespace:', namespace, flush=True)

    def archive_error(stage, exc):
        errors.append(dict(stage=stage, error_type=type(exc).__name__))
        if adapter.state is not None:
            with (adapter.state / 'runner-errors.log').open('a', encoding='utf-8') as stream:
                traceback.print_exc(file=stream)
        print(stage, type(exc).__name__, flush=True)

    try:
        if args.legacy_f01:
            from tools.a5_f01_reverify import run
            result = run(adapter, supervisor, evidence)
            return 0 if result['pass'] and supervisor.state == 'stopped' else 1
        supervisor.start()
        runtime, stack = adapter.runtime_records()
        write_new(evidence / 'runtime.json', runtime)
        write_new(evidence / 'stack.json', stack)
        print('business warmup', flush=True)
        adapter.warmup(evidence / 'warmup')
        if args.soak_seconds:
            print(f'100-user sustained load: {args.soak_seconds}s', flush=True)
            result = sustained(adapter, supervisor, evidence, runtime, stack, args.soak_seconds)
        elif args.browser_paging:
            from tools.a5_browser_paging import run
            from tools.a5_r3_warmup import review
            supervisor.admit_after_warmup(lambda: review(evidence / 'warmup', adapter.audit))
            print('real browser paging', flush=True)
            result = run(adapter, evidence)
        elif args.recovery:
            from tools.a5_real_recovery import run
            from tools.a5_r3_warmup import review
            supervisor.admit_after_warmup(lambda: review(evidence / 'warmup', adapter.audit))
            print('real fault recovery:', args.recovery, flush=True)
            result = run(adapter, supervisor, evidence, args.recovery)
        else:
            print('nine-wave campaign', flush=True)
            result = adapter.campaign(supervisor, evidence / 'warmup', evidence / 'campaign')
    except BaseException as exc:
        archive_error('run', exc)
    finally:
        if supervisor.state in ('ready_for_warmup', 'ready_for_load'):
            try:
                supervisor.stop()
            except BaseException as exc:
                archive_error('shutdown', exc)
        write_new(evidence / 'outcome.json', {
            'passed': bool(result and result['pass'] and supervisor.state == 'stopped' and not errors),
            'state': supervisor.state, 'errors': errors,
            'remaining_roles': sorted(supervisor.owned),
        })
    return 0 if result and result['pass'] and not errors and supervisor.state == 'stopped' else 1


if __name__ == '__main__':
    sys.exit(main())
