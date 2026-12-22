"""Offline Windows adapter tests: no child services or network connections."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from tools.a5_r3_deployment import build_plan, render
from tools.a5_r3_windows import WindowsAdapter, listeners_owned, tcp_listeners, private_environment
from tools.test_a5_r3_runner import PORTS
from tools.test_a5_r3_audit import NS, config, DRAFT, TASK


def adapter(root):
    paths = {}
    for role in ('mysqld', 'java', 'python', 'nginx'):
        path = root/role/(role+'.exe'); path.parent.mkdir(); path.write_bytes(b'fake binary')
        paths[role] = path
    libs = root/'libs'; libs.mkdir(); (libs/'kafka_2.13-test.jar').write_bytes(b'fake jar')
    return WindowsAdapter(build_plan(NS, PORTS, 'a'*32), kafka_libs=libs, **paths)


class WindowsProbeTests(TestCase):
    def test_listener_ownership_never_accepts_wildcards_or_other_pid(self):
        self.assertTrue(listeners_owned([('127.0.0.1', 29001, 42)], 29001, {42}))
        for rows in ([], [('0.0.0.0', 29001, 42)], [('::', 29001, 42)], [('127.0.0.1', 29001, 43)],
                     [('127.0.0.1', 29001, 42), ('::', 29001, 43)]):
            self.assertFalse(listeners_owned(rows, 29001, {42}))

    def test_native_tcp_table_is_read_only(self):
        if os.name != 'nt': self.skipTest('Windows API only')
        try:
            rows = tcp_listeners()
        except PermissionError as exc:
            self.assertEqual(exc.errno, 5)
            self.skipTest('Windows TCP ownership access denied (5); real ownership verification NOT performed')
        self.assertIsInstance(rows, list)
        self.assertTrue(all(isinstance(ip, str) and 0 <= port <= 65535 and pid >= 0 for ip, port, pid in rows))

    def test_environment_cannot_inherit_production_credentials(self):
        p = build_plan(NS, PORTS, 'a'*32)
        with mock.patch.dict(os.environ, {'ACCOUNTING_MYSQL_DATABASE': 'kuaiji_platform', 'ACCOUNTING_SECRET_KEY': 'prod',
                                         'PYTHONPATH': 'unexpected', 'JAVA_TOOL_OPTIONS': 'unexpected', 'MYSQL_PWD': 'prod'}):
            env = private_environment(render(p), 'fixture-user', 'fixture-password', 'fixture-key')
        self.assertEqual(env['ACCOUNTING_MYSQL_DATABASE'], NS)
        self.assertEqual(env['ACCOUNTING_MYSQL_PASSWORD'], 'fixture-password')
        self.assertEqual(env['ACCOUNTING_SECRET_KEY'], 'fixture-key')
        self.assertNotIn('PYTHONPATH', env); self.assertNotIn('JAVA_TOOL_OPTIONS', env); self.assertNotIn('MYSQL_PWD', env)


class WindowsAdapterTests(TestCase):
    def test_exclusive_state_absolute_paths_and_native_command_env(self):
        with TemporaryDirectory() as d:
            root = Path(d); (root/'.local-state').mkdir()
            a = adapter(root)
            with mock.patch('tools.a5_r3_windows.ROOT', root), mock.patch('tools.a5_r3_windows.tcp_listeners', return_value=[]):
                a.step('reserve_fresh_paths_and_ports', a.plan, {})
                self.assertEqual(a.state.parent, (root/'.local-state').resolve())
                self.assertIn('log.dirs='+str(a.state/'kafka-data').replace('\\','/'), (a.state/'kafka.properties').read_text())
                self.assertIn('--datadir='+str(a.state/'mysql-data'), a._mysql_args())
                self.assertEqual(set(json.loads((a.state/'binary-identities.json').read_text())), {'mysqld','java','python','nginx'})
                with mock.patch('tools.a5_r3_windows.subprocess.run') as run:
                    run.return_value.returncode = 0
                    a.step('initialize_mysql', a.plan, {})
                    self.assertIn('--initialize-insecure', run.call_args.args[0])
                    self.assertNotIn('ACCOUNTING_MYSQL_PASSWORD', run.call_args.kwargs['env'])
                    self.assertEqual(run.call_args.kwargs['cwd'], str(a.state))
                with mock.patch('tools.a5_r3_windows.subprocess.Popen') as popen:
                    fake = mock.Mock(pid=44); popen.return_value = fake
                    self.assertIs(a.start('mysql', a.plan), fake)
                    self.assertNotIn('ACCOUNTING_SECRET_KEY', popen.call_args.kwargs['env'])
                    self.assertIn('--port=29001', popen.call_args.args[0])
                with self.assertRaises(FileExistsError): a.step('reserve_fresh_paths_and_ports', a.plan, {})

    def test_busy_port_rejects_before_reservation(self):
        with TemporaryDirectory() as d:
            root = Path(d); (root/'.local-state').mkdir(); a = adapter(root)
            with mock.patch('tools.a5_r3_windows.ROOT', root), mock.patch('tools.a5_r3_windows.tcp_listeners', return_value=[('::', 29001, 999)]):
                with self.assertRaises(RuntimeError): a.step('reserve_fresh_paths_and_ports', a.plan, {})
            self.assertFalse((root/'.local-state'/NS).exists())

    def test_denied_ownership_is_not_replaced_by_socket_probe(self):
        with TemporaryDirectory() as d:
            root = Path(d); (root/'.local-state').mkdir(); a = adapter(root)
            with mock.patch('tools.a5_r3_windows.ROOT', root), mock.patch('tools.a5_r3_windows.tcp_listeners', side_effect=PermissionError(5, 'denied')), \
                    mock.patch('tools.a5_r3_windows.subprocess.Popen') as popen:
                with self.assertRaises(PermissionError): a.step('reserve_fresh_paths_and_ports', a.plan, {})
                popen.assert_not_called()
            self.assertFalse((root/'.local-state'/NS).exists())

    def test_foreign_handle_or_listener_never_stopped(self):
        with TemporaryDirectory() as d:
            a = adapter(Path(d)); own, stranger = mock.Mock(pid=42), mock.Mock(pid=43)
            own.poll.return_value = stranger.poll.return_value = None; a.children['mysql'] = own
            with mock.patch('tools.a5_r3_windows.tcp_listeners', return_value=[('127.0.0.1', 29001, 43)]), \
                    mock.patch('tools.a5_r3_windows.process_children', return_value=set()), \
                    mock.patch('pymysql.connect') as connect:
                with self.assertRaises(RuntimeError): a.stop('mysql', stranger, a.plan)
                with self.assertRaises(RuntimeError): a.stop('mysql', own, a.plan)
                connect.assert_not_called()

    def test_mysql_listener_may_belong_to_verified_guardian_child(self):
        with TemporaryDirectory() as d:
            a = adapter(Path(d)); handle = mock.Mock(pid=42)
            handle.poll.return_value = None; a.children['mysql'] = handle
            with mock.patch('tools.a5_r3_windows.process_children', return_value={43}) as children, \
                    mock.patch('tools.a5_r3_windows.tcp_listeners', return_value=[('127.0.0.1', 29001, 43)]):
                self.assertTrue(a._owned('mysql', handle))
                children.assert_called_once_with(42, a.binaries['mysqld'])

    def test_mysql_grants_scoped_and_root_identity_checked_first(self):
        with TemporaryDirectory() as d:
            a = adapter(Path(d)); a.server_uuid = 'fixture-uuid'
            db = mock.MagicMock(); cursor = db.cursor.return_value.__enter__.return_value
            with mock.patch.object(a, '_root_db', return_value=db), mock.patch.object(a, '_identity', return_value='fixture-uuid'):
                a._create_accounts()
            statements = [c.args for c in cursor.execute.call_args_list]
            self.assertTrue(a.root_initialized)
            self.assertTrue(any(f'GRANT SELECT ON `{NS}`.*' in c[0] and a.read_user in c[0] for c in statements))
            self.assertFalse(any('GRANT ALL PRIVILEGES ON *.*' in c[0] for c in statements))
            self.assertTrue(any('GRANT PROCESS ON *.*' in c[0] for c in statements))
            self.assertNotIn(a.app_password, '\n'.join(c[0] for c in statements))

    def test_nginx_requires_matching_master_file_and_verified_child_owner(self):
        with TemporaryDirectory() as d:
            a = adapter(Path(d)); a.state = Path(d)/'state'; (a.state/'nginx/logs').mkdir(parents=True)
            master = mock.Mock(pid=42); master.poll.return_value = None; a.children['nginx'] = master
            pidfile = a.state/'nginx/logs/nginx.pid'; pidfile.write_text('42', encoding='ascii')
            with mock.patch('tools.a5_r3_windows.nginx_children', return_value={43}), \
                    mock.patch('tools.a5_r3_windows.tcp_listeners', return_value=[('127.0.0.1', 29005, 43)]):
                self.assertTrue(a._owned('nginx', master))
                pidfile.write_text('99', encoding='ascii')
                with self.assertRaises(RuntimeError): a._owned('nginx', master)

    def test_stop_file_only_for_own_application_handle(self):
        with TemporaryDirectory() as d:
            a = adapter(Path(d)); a.state = Path(d)/'state'; a.state.mkdir()
            own, stranger = mock.Mock(pid=42), mock.Mock(pid=43)
            own.poll.return_value = stranger.poll.return_value = None; own.wait.return_value = 0
            a.children['web1'] = own
            with self.assertRaises(RuntimeError): a.stop('web1', stranger, a.plan)
            self.assertFalse((a.state/'web1.stop').exists())
            self.assertTrue(a.stop('web1', own, a.plan))
            self.assertTrue((a.state/'web1.stop').is_file()); own.wait.assert_called_once_with(65)


class WorkerTests(TestCase):
    def test_prepared_command_is_published_once_even_if_retry_attempted(self):
        from tools.a5_r3_windows_worker import action
        c = config(); p = build_plan(NS, PORTS, 'a'*32)
        event = dict(kind='practice', command='fake', pk=1)
        with TemporaryDirectory() as d:
            root = Path(d); state = root/'.local-state'/NS; state.mkdir(parents=True)
            for name, value in [('deployment-plan', p), ('audit', c), ('seed-state', {'state':'ready','namespace':NS}),
                                ('warmup-events', [event, {'kind':'roles'}])]:
                (state/(name+'.json')).write_text(json.dumps(value), encoding='utf-8')
            snap = {'partitions': {DRAFT: {'high':0}, TASK: {'high':0}}}
            with mock.patch('tools.a5_r3_windows_worker.ROOT', root), mock.patch('tools.a5_r3_windows_worker.check_django'), \
                 mock.patch('tools.a5_r3_windows_worker.kafka_snapshot', return_value=snap), mock.patch('practice.draft_queue.publish') as publish:
                action(state, 'publish-practice')
                with self.assertRaises(FileExistsError): action(state, 'publish-practice')
                publish.assert_called_once_with(event, destination=DRAFT[:-2], key=b'1')
