"""Windows adapter for the future separately approved R3 isolated supervisor.

No live CLI. Merely importing/constructing does not start anything. Never use
this as an alternative execution route around an outstanding approval block.
Only the existing isolated R3 plan and fresh data directories are accepted.
"""
import base64
import copy
import ctypes
from ctypes import wintypes as wt
import http.client
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import socket
import struct
import subprocess
import time
from uuid import uuid4

from tools.a5_r3_deployment import checked_plan, render
from tools.a5_r3_snapshot import require, kafka_snapshot
from tools.a5_r3_supervisor import reserve_state


ROOT = Path(__file__).resolve().parents[1]


def tcp_listeners():
    """Read IPv4 and IPv6 TCP LISTEN tables (including wildcard listeners)."""
    class Row4(ctypes.Structure):
        _fields_ = [(name, wt.DWORD) for name in ('state', 'local', 'port', 'remote', 'remote_port', 'pid')]

    class Row6(ctypes.Structure):
        _fields_ = [('local', ctypes.c_ubyte*16), ('scope', wt.DWORD), ('port', wt.DWORD),
                    ('remote', ctypes.c_ubyte*16), ('remote_scope', wt.DWORD), ('remote_port', wt.DWORD),
                    ('state', wt.DWORD), ('pid', wt.DWORD)]

    api = ctypes.WinDLL('iphlpapi', use_last_error=True).GetExtendedTcpTable
    api.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.DWORD), wt.BOOL, wt.ULONG, ctypes.c_int, wt.ULONG]
    api.restype = wt.DWORD
    result = []
    for family, row_type in ((socket.AF_INET, Row4), (socket.AF_INET6, Row6)):
        size = wt.DWORD(0)
        status = api(None, ctypes.byref(size), False, family, 3, 0)
        if status == 5:
            raise PermissionError(5, 'TCP process ownership access denied; refusing isolated startup')
        require(status in (0, 122), f'TCP owner table size unavailable: {status}')
        for _ in range(3):
            buffer = ctypes.create_string_buffer(size.value)
            status = api(buffer, ctypes.byref(size), False, family, 3, 0)
            if status == 0:
                break
            if status == 5:
                raise PermissionError(5, 'TCP process ownership access denied; refusing isolated startup')
            require(status == 122, f'TCP owner table unavailable: {status}')
        else:
            raise RuntimeError('TCP table changed repeatedly')
        count = wt.DWORD.from_buffer_copy(buffer).value
        require(4+count*ctypes.sizeof(row_type) <= len(buffer), 'invalid TCP owner table')
        for index in range(count):
            row = row_type.from_buffer_copy(buffer, 4+index*ctypes.sizeof(row_type))
            require(row.state == 2, 'non-listener in TCP table')
            address = socket.inet_ntop(family, struct.pack('<I', row.local) if family == socket.AF_INET else bytes(row.local))
            result.append((address, socket.ntohs(row.port & 0xffff), int(row.pid)))
    return result


def process_children(master_pid, binary):
    """Verify direct service children using Toolhelp and actual image path."""
    class Entry(ctypes.Structure):
        _fields_ = [('size', wt.DWORD), ('usage', wt.DWORD), ('pid', wt.DWORD), ('heap', ctypes.c_size_t),
                    ('module', wt.DWORD), ('threads', wt.DWORD), ('parent', wt.DWORD),
                    ('priority', wt.LONG), ('flags', wt.DWORD), ('name', wt.WCHAR*260)]

    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
    k.CreateToolhelp32Snapshot.restype = wt.HANDLE
    k.Process32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(Entry)]
    k.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(Entry)]
    k.CloseHandle.argtypes = [wt.HANDLE]
    k.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    k.OpenProcess.restype = wt.HANDLE
    k.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
    snap = k.CreateToolhelp32Snapshot(2, 0)
    require(snap not in (None, ctypes.c_void_p(-1).value), 'process snapshot unavailable')
    children = set()
    try:
        entry = Entry(); entry.size = ctypes.sizeof(entry)
        require(k.Process32FirstW(snap, ctypes.byref(entry)), 'process table unavailable')
        while True:
            if entry.parent == master_pid and entry.name.lower() == binary.name.lower():
                handle = k.OpenProcess(0x1000, False, entry.pid)
                require(handle, 'service child inaccessible')
                try:
                    size = wt.DWORD(32768); path = ctypes.create_unicode_buffer(size.value)
                    require(k.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)), 'service child image unavailable')
                    require(Path(path.value).resolve() == binary, 'unexpected service child executable')
                    children.add(int(entry.pid))
                finally:
                    k.CloseHandle(handle)
            if not k.Process32NextW(snap, ctypes.byref(entry)):
                require(ctypes.get_last_error() == 18, 'process table enumeration failed')
                break
    finally:
        k.CloseHandle(snap)
    return children


def nginx_children(master_pid, binary):
    return process_children(master_pid, binary)


def listeners_owned(rows, port, pids):
    selected = [(ip, pid) for ip, p, pid in rows if p == port]
    return bool(selected) and all(ip == '127.0.0.1' and pid in pids for ip, pid in selected)


def sanitized_environment():
    # Do not inherit ACCOUNTING_* values from a production console. Also strip
    # JVM launcher injection, Python path overrides and MySQL password options.
    excluded = {'DJANGO_SETTINGS_MODULE', 'PYTHONPATH', 'PYTHONHOME', 'MYSQL_PWD', 'JAVA_TOOL_OPTIONS',
                'JDK_JAVA_OPTIONS', '_JAVA_OPTIONS', 'CLASSPATH', 'MYSQL_HOME'}
    return {k: v for k, v in os.environ.items() if not k.upper().startswith(('ACCOUNTING_', 'A5_R3_')) and k.upper() not in excluded}


def private_environment(config, app_user, app_password, secret):
    env = sanitized_environment()
    env.update(config['app_env'], DJANGO_SETTINGS_MODULE='platform_config.settings_mysql',
               ACCOUNTING_MYSQL_USER=app_user, ACCOUNTING_MYSQL_PASSWORD=app_password, ACCOUNTING_SECRET_KEY=secret,
               ACCOUNTING_DEBUG='0', PYTHONUNBUFFERED='1')
    return env


class WindowsAdapter:
    def __init__(self, plan, *, mysqld, java, kafka_libs, python, nginx, site_packages=None):
        self.plan = copy.deepcopy(checked_plan(plan))
        self.config = render(self.plan)
        self.binaries = {name: Path(path).resolve(strict=True) for name, path in
                         dict(mysqld=mysqld, java=java, python=python, nginx=nginx).items()}
        for name, path in self.binaries.items():
            require(path.name.lower() == name+'.exe' and path.is_file(), 'unexpected executable: '+name)
        self.libs = Path(kafka_libs).resolve(strict=True)
        require(self.libs.is_dir() and any(self.libs.glob('kafka_2.13-*.jar')), 'Kafka libs missing')
        self.state = None
        self.children = {}
        self.server_uuid = None
        self.cluster_id = base64.urlsafe_b64encode(uuid4().bytes).decode().rstrip('=')
        suffix = plan['namespace'][-8:]
        self.app_user, self.read_user = 'a5_r3_app_'+suffix, 'a5_r3_read_'+suffix
        self.app_password, self.read_password, self.secret, self.root_password = [secrets.token_urlsafe(32) for _ in range(4)]
        self.root_initialized = False
        self.native_env = sanitized_environment()
        self.env = private_environment(self.config, self.app_user, self.app_password, self.secret)
        if site_packages is not None:
            packages = Path(site_packages).resolve(strict=True)
            require(packages.is_dir() and packages.name == 'site-packages', 'invalid Python dependency directory')
            self.env['PYTHONPATH'] = str(packages)
        self.manifest = self.audit = None
        self.admission_closed = False

    def _file(self, name):
        require(self.state is not None, 'state not reserved')
        path = self.state/name
        require(path.resolve().is_relative_to(self.state), 'path leaves isolated state')
        return path

    def _write(self, name, text):
        with self._file(name).open('x', encoding='utf-8') as file:
            file.write(text)

    def _check(self, plan):
        require(plan == self.plan, 'adapter plan changed')
        require(os.name == 'nt', 'Windows adapter only')

    def _free(self, ports):
        require(not any(port in ports for _, port, _ in tcp_listeners()), 'reserved TCP port already occupied')

    def _handle(self, role, handle):
        require(self.children.get(role) is handle, 'foreign process handle')

    def _owned(self, role, handle):
        self._handle(role, handle)
        require(handle.poll() is None, 'owned process exited: '+role)
        pids = {handle.pid}
        if role == 'mysql':
            # Windows MySQL 8.0 starts a same-image child under its guardian.
            pids |= process_children(handle.pid, self.binaries['mysqld'])
        if role == 'nginx':
            pidfile = self._file('nginx/logs/nginx.pid')
            require(pidfile.is_file() and pidfile.read_text(encoding='ascii').strip() == str(handle.pid), 'nginx master PID mismatch')
            pids |= nginx_children(handle.pid, self.binaries['nginx'])
        ports = self.plan['ports']
        roles = ('kafka', 'controller') if role == 'kafka' else (role,)
        rows = tcp_listeners()
        for key in roles:
            require(not any(port == ports[key] and (ip != '127.0.0.1' or pid not in pids) for ip, port, pid in rows),
                    'reserved listener owned by another process')
        return all(listeners_owned(rows, ports[key], pids) for key in roles)

    def _run(self, args, name, *, cwd=None, timeout=120):
        env = self.env if Path(args[0]) == self.binaries['python'] else self.native_env
        with self._file(name+'.log').open('xb') as log:
            result = subprocess.run([str(x) for x in args], cwd=str(cwd or self.state), env=env,
                                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                    timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW)
        require(result.returncode == 0, 'isolated command failed: '+name)

    def _spawn(self, role, args, *, cwd=None, pipe=False):
        require(role not in self.children, 'process role already started')
        env = self.env if Path(args[0]) == self.binaries['python'] else self.native_env
        with self._file(role+'.log').open('xb') as log:
            handle = subprocess.Popen([str(x) for x in args], cwd=str(cwd or self.state), env=env,
                stdin=subprocess.PIPE if pipe else subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
        self.children[role] = handle
        return handle

    def _mysql_args(self):
        options = [x for x in self.config['mysql_options'] if not x.startswith('--datadir=')]
        return [self.binaries['mysqld'], *options, '--basedir='+str(self.binaries['mysqld'].parent.parent),
                '--datadir='+str(self._file('mysql-data'))]

    def _nginx_args(self):
        return [self.binaries['nginx'], '-p', str(self._file('nginx'))+os.sep, '-c', 'nginx.conf']

    def _java_args(self):
        return [self.binaries['java'], '-Xms256m', '-Xmx768m', '-Dlog4j2.configurationFile='+str(ROOT/'tools/kafka-supervised-log4j2.properties'),
                '-cp', str(self.libs/'*')]

    def _manage(self):
        return [self.binaries['python'], ROOT/'manage.py']

    def _root_db(self):
        import pymysql
        handle = self.children.get('mysql')
        require(handle is not None and self._owned('mysql', handle), 'MySQL port not owned')
        return pymysql.connect(host='127.0.0.1', port=self.plan['ports']['mysql'], user='root',
            password=self.root_password if self.root_initialized else '', connect_timeout=3, read_timeout=4, write_timeout=4, autocommit=True)

    def _checked_mysql_snapshot(self):
        from tools.a5_r3_snapshot import mysql_snapshot
        require(self._owned('mysql', self.children['mysql']), 'MySQL port not owned')
        return mysql_snapshot(self.audit)

    def _checked_kafka_snapshot(self):
        require(self._owned('kafka', self.children['kafka']), 'Kafka ports not owned')
        return kafka_snapshot(self.audit)

    def _identity(self, db):
        with db.cursor() as cur:
            cur.execute('SELECT @@server_uuid, VERSION(), @@datadir')
            server_uuid, version, directory = cur.fetchone()
        require(version == '8.0.23' and Path(directory).resolve() == self._file('mysql-data').resolve(), 'wrong MySQL version or data directory')
        require(self.server_uuid is None or server_uuid == self.server_uuid, 'MySQL UUID changed')
        return server_uuid

    def _create_accounts(self):
        db = self._root_db()
        try:
            require(self._identity(db) == self.server_uuid, 'MySQL identity not established')
            ns = self.plan['namespace']
            with db.cursor() as cur:
                cur.execute("ALTER USER 'root'@'localhost' IDENTIFIED WITH mysql_native_password BY %s", (self.root_password,))
                self.root_initialized = True
                cur.execute(f'CREATE DATABASE `{ns}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin')
                # Identifiers derive solely from checked namespace. Values are parameterized.
                for user, password, grants in [(self.app_user, self.app_password, 'ALL PRIVILEGES'),
                                               (self.read_user, self.read_password, 'SELECT')]:
                    cur.execute(f"CREATE USER '{user}'@'127.0.0.1' IDENTIFIED WITH mysql_native_password BY %s", (password,))
                    cur.execute(f"GRANT {grants} ON `{ns}`.* TO '{user}'@'127.0.0.1'")
                cur.execute(f"GRANT PROCESS ON *.* TO '{self.read_user}'@'127.0.0.1'")
        finally:
            db.close()

    def _prepare_fixture(self):
        p = dict(namespace=self.plan['namespace'], database=self.plan['namespace'], host='127.0.0.1',
                 mysql_port=self.plan['ports']['mysql'], kafka_port=self.plan['ports']['kafka'], port=self.plan['ports']['nginx'],
                 marker=self.plan['marker'], server_uuid=self.server_uuid, cluster_id=self.cluster_id,
                 mysql_user=self.read_user, mysql_password=self.read_password)
        self._write('seed-plan.json', json.dumps(p))
        # Fixed source; credential-bearing input remains in ignored local state.
        env = self.env
        env['A5_R3_SEED_PLAN'] = str(self._file('seed-plan.json'))
        try:
            self._run([*self._manage(), 'shell', '-c', 'import json,os; from pathlib import Path; from tools.a5_r3_fixture import provision; provision(json.loads(Path(os.environ["A5_R3_SEED_PLAN"]).read_text(encoding="utf-8")))'],
                      'seed', cwd=ROOT)
        finally:
            env.pop('A5_R3_SEED_PLAN', None)
        from tools.a5_r3_http import validate_manifest
        from tools.a5_r3_snapshot import validate_config
        self.manifest = validate_manifest(json.loads(self._file('fixture.json').read_text(encoding='utf-8')))
        self.audit = validate_config(json.loads(self._file('audit.json').read_text(encoding='utf-8')))
        require(json.loads(self._file('seed-state.json').read_text(encoding='utf-8')) ==
                {'state': 'ready', 'namespace': self.plan['namespace']}, 'fixture incomplete')

    def _kafka_admin(self):
        from confluent_kafka.admin import AdminClient
        require(self._owned('kafka', self.children['kafka']), 'Kafka ports not owned')
        return AdminClient({'bootstrap.servers': f"127.0.0.1:{self.plan['ports']['kafka']}", 'socket.timeout.ms': 3000})

    def _topics(self):
        from confluent_kafka.admin import NewTopic
        admin = self._kafka_admin()
        meta = admin.list_topics(timeout=4)
        require(meta.cluster_id == self.cluster_id and all(name not in meta.topics for name in self.plan['topics']), 'wrong or reused Kafka cluster')
        futures = admin.create_topics([NewTopic(name, num_partitions=1, replication_factor=1) for name in self.plan['topics']], request_timeout=10)
        for name in self.plan['topics']:
            futures[name].result(timeout=12)
        deadline = time.monotonic()+15
        while time.monotonic() < deadline:
            meta = admin.list_topics(timeout=4)
            require(meta.cluster_id == self.cluster_id, 'Kafka identity changed')
            if all(name in meta.topics and not meta.topics[name].error and set(meta.topics[name].partitions) == {0} and
                   not meta.topics[name].partitions[0].error and meta.topics[name].partitions[0].leader >= 0 for name in self.plan['topics']):
                return
            time.sleep(.25)
        raise RuntimeError('Kafka topics not ready')

    def _http(self, port):
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
        try:
            conn.request('GET', '/login/')
            r = conn.getresponse(); r.read(2*1024*1024+1)
            return r.status == 200
        finally:
            conn.close()

    def start(self, role, plan):
        self._check(plan)
        ports = plan['ports']
        if role == 'mysql':
            self._free({ports['mysql']}); return self._spawn(role, self._mysql_args())
        if role == 'kafka':
            self._free({ports['kafka'], ports['controller']})
            return self._spawn(role, [*self._java_args(), ROOT/'tools/ManagedKafka.java', self._file('kafka.properties')], pipe=True)
        if role == 'consumer':
            return self._spawn(role, [*self._manage(), 'kafka_consumer', '--stop-file', self._file('consumer.stop'),
                                       '--ready-file', self._file('consumer.ready')], cwd=ROOT)
        if role in ('web1', 'web2'):
            self._free({ports[role]})
            return self._spawn(role, [self.binaries['python'], '-m', 'platform_config.serve_campus', '--threads', '4',
                    '--bind-address', f'127.0.0.1:{ports[role]}', '--stop-file', self._file(role+'.stop')], cwd=ROOT)
        if role == 'nginx':
            self._free({ports['nginx']})
            return self._spawn(role, self._nginx_args())
        raise RuntimeError('unknown service role')

    def ready(self, role, handle, plan):
        self._check(plan); self._handle(role, handle)
        deadline = time.monotonic()+120
        while time.monotonic() < deadline:
            require(handle.poll() is None, 'process stopped during readiness')
            if role == 'consumer':
                if self._file('consumer.ready').is_file(): return True
            elif role == 'nginx' and not self._file('nginx/logs/nginx.pid').is_file():
                pass
            elif self._owned(role, handle):
                try:
                    if role == 'mysql':
                        db = self._root_db()
                        try: self.server_uuid = self._identity(db)
                        finally: db.close()
                        return True
                    if role == 'kafka':
                        require(self._kafka_admin().list_topics(timeout=4).cluster_id == self.cluster_id, 'wrong Kafka cluster')
                        return True
                    if self._http(plan['ports'][role]): return True
                except (OSError, http.client.HTTPException):
                    pass
                except Exception as exc:
                    # Only transient connection / metadata errors are retried.
                    # Identity, auth and configuration failures propagate.
                    if role == 'mysql':
                        from pymysql.err import OperationalError
                        if not isinstance(exc, OperationalError) or not exc.args or exc.args[0] not in (2003, 2006, 2013): raise
                    elif role == 'kafka':
                        from confluent_kafka import KafkaException, KafkaError
                        if not isinstance(exc, KafkaException) or not exc.args or exc.args[0].code() not in (
                                KafkaError._TRANSPORT, KafkaError._ALL_BROKERS_DOWN, KafkaError._TIMED_OUT, KafkaError.REQUEST_TIMED_OUT): raise
                    else: raise
            time.sleep(.25)
        return False

    def _stop_nginx(self, handle):
        require(self._owned('nginx', handle), 'nginx master/listener ownership not verified')
        self._run([*self._nginx_args(), '-s', 'quit'], 'nginx-quit', timeout=15)
        return handle.wait(65) == 0 and not any(p == self.plan['ports']['nginx'] for _, p, _ in tcp_listeners())

    def stop(self, role, handle, plan):
        self._check(plan); self._handle(role, handle)
        if handle.poll() is not None: return handle.poll() == 0
        if role == 'nginx': return self._stop_nginx(handle)
        if role in ('consumer', 'web1', 'web2'):
            self._file(role+'.stop').touch(exist_ok=False)
            stopped = handle.wait(65) == 0
            if stopped and role == 'consumer' and self.admission_closed:
                from tools.a5_r3_runner import drained
                return drained(self._checked_kafka_snapshot()['partitions'])
            return stopped
        if role == 'kafka':
            require(self._owned(role, handle), 'Kafka ownership lost')
            handle.stdin.write(b'\n'); handle.stdin.flush()
            return handle.wait(90) == 0
        if role == 'mysql':
            db = self._root_db()
            try:
                self._identity(db)
                with db.cursor() as cur: cur.execute('SHUTDOWN')
            finally: db.close()
            return handle.wait(90) == 0
        return False

    def step(self, name, plan, handles):
        self._check(plan)
        if name == 'reserve_fresh_paths_and_ports':
            self._free(set(plan['ports'].values()))
            self.state = reserve_state(ROOT, plan)
            for name in ('mysql-data', 'kafka-data', 'nginx/logs', 'nginx/client_body_temp', 'nginx/proxy_temp',
                         'nginx/fastcgi_temp', 'nginx/uwsgi_temp', 'nginx/scgi_temp'):
                self._file(name).mkdir(parents=True, exist_ok=False)
            self._write('nginx/nginx.conf', self.config['nginx_config'])
            self._write('deployment-plan.json', json.dumps(plan))
            self._write('kafka.properties', self.config['kafka_properties'].replace('log.dirs=kafka-data', 'log.dirs='+self._file('kafka-data').as_posix()))
            self._write('private-runtime.json', json.dumps(dict(root_password=self.root_password, app_user=self.app_user,
                        app_password=self.app_password, read_user=self.read_user, read_password=self.read_password, secret=self.secret)))
            identities = {}
            for role, binary in self.binaries.items():
                with binary.open('rb') as file:
                    h = sha256()
                    for chunk in iter(lambda: file.read(1024*1024), b''): h.update(chunk)
                identities[role] = dict(path=str(binary), sha256=h.hexdigest())
            self._write('binary-identities.json', json.dumps(identities, indent=2))
        elif name == 'initialize_mysql':
            require(not any(self._file('mysql-data').iterdir()), 'MySQL data directory not empty')
            self._run([self.binaries['mysqld'], '--no-defaults', '--initialize-insecure',
                       '--basedir='+str(self.binaries['mysqld'].parent.parent), '--datadir='+str(self._file('mysql-data')), '--console'], 'mysql-init', timeout=120)
        elif name == 'verify_mysql_identity':
            db = self._root_db()
            try: require(self._identity(db) == self.server_uuid, 'MySQL identity mismatch')
            finally: db.close()
        elif name == 'create_isolated_schema_and_accounts': self._create_accounts()
        elif name == 'migrate': self._run([*self._manage(), 'migrate', '--noinput'], 'migrate', cwd=ROOT)
        elif name == 'seed_fixture': self._prepare_fixture()
        elif name == 'format_fresh_kafka':
            require(not any(self._file('kafka-data').iterdir()), 'Kafka data directory not empty')
            self._run([*self._java_args(), 'kafka.tools.StorageTool', 'format', '--standalone', '--cluster-id', self.cluster_id,
                       '--config', self._file('kafka.properties')], 'kafka-format')
        elif name == 'verify_kafka_identity_and_topics': self._topics()
        elif name == 'verify_marker_and_session':
            from tools.a5_r3_http import HttpSession
            require(self._owned('nginx', handles['nginx']), 'nginx ownership lost')
            session = HttpSession(self.manifest, self.manifest['actors'][0])
            try:
                session.verify(); status, _, _ = session.request('/')
                require(status == 200, 'synthetic session not authenticated')
            finally: session.close()
        elif name == 'verify_drained_baseline':
            snap = self._checked_kafka_snapshot()
            require(all(p == dict(low=0, high=1, committed=1) for p in snap['partitions'].values()), 'warmup baseline not drained')
        elif name == 'stop_load_admission':
            # R3 coordinator is synchronous: no new waves after shutdown starts.
            require(self._stop_nginx(handles['nginx']), 'nginx graceful admission close failed')
            self.admission_closed = True
        elif name == 'drain_http':
            require(self.admission_closed and handles['nginx'].poll() == 0, 'nginx did not drain')
        elif name == 'verify_queue_drained':
            from tools.a5_r3_runner import drained
            deadline = time.monotonic()+30
            consecutive = 0
            while time.monotonic() < deadline:
                require(handles['consumer'].poll() is None, 'consumer exited before drain')
                consecutive = consecutive + 1 if drained(self._checked_kafka_snapshot()['partitions']) else 0
                if consecutive >= 2: return True
                time.sleep(.5)
            return False
        elif name.startswith('verify_exited:'):
            role = name.split(':', 1)[1]
            require(role in handles and handles[role].poll() is not None, 'service still running')
            port_roles = ('kafka', 'controller') if role == 'kafka' else (role,)
            self._free({plan['ports'][key] for key in port_roles if key in plan['ports']})
        elif name == 'verify_no_owned_listeners': self._free(set(plan['ports'].values()))
        else: raise RuntimeError('unknown lifecycle step')
        return True

    def _warmup_worker(self, name):
        require(name in ('prepare', 'publish-practice', 'publish-task', 'domain'), 'invalid warmup worker action')
        require(self._owned('mysql', self.children['mysql']) and self._owned('kafka', self.children['kafka']) and
                self.children['consumer'].poll() is None, 'warmup services not owned')
        self.env.update(A5_R3_STATE=str(self.state), A5_R3_ACTION=name)
        try:
            self._run([*self._manage(), 'shell', '-c', 'import os; from tools.a5_r3_windows_worker import action; action(os.environ["A5_R3_STATE"],os.environ["A5_R3_ACTION"])'],
                      'warmup-'+name, cwd=ROOT, timeout=60)
        finally:
            self.env.pop('A5_R3_STATE', None); self.env.pop('A5_R3_ACTION', None)

    def runtime_records(self):
        from tools.a5_r3_deployment import PROCESS_ROLES, validate_bindings
        require(set(self.children) == set(PROCESS_ROLES) and all(h.poll() is None for h in self.children.values()), 'not all owned processes running')
        require(all(self._owned(role, h) for role, h in self.children.items() if role != 'consumer') and
                self._file('consumer.ready').is_file(), 'runtime ownership/readiness unavailable')
        db = self._root_db()
        try: require(self._identity(db) == self.server_uuid, 'MySQL identity mismatch')
        finally: db.close()
        require(self._kafka_admin().list_topics(timeout=4).cluster_id == self.cluster_id, 'Kafka identity mismatch')
        require(json.loads(self._file('seed-state.json').read_text(encoding='utf-8')) ==
                {'state': 'ready', 'namespace': self.plan['namespace']}, 'seed fixture not ready')
        self._checked_mysql_snapshot()  # independently verifies the synthetic user set
        pids = {r: h.pid for r, h in self.children.items()}
        runtime = dict(namespace=self.plan['namespace'], pids=pids, ports=self.plan['ports'],
                       server_uuid=self.server_uuid, cluster_id=self.cluster_id)
        validate_bindings(self.plan, self.manifest, self.audit, runtime)
        stack = dict(namespace=self.plan['namespace'], database=self.plan['namespace'], database_engine='mysql', mysql_version='8.0.23',
                     transport='http-nginx-waitress', queue='kafka-real', bind_host='127.0.0.1', fresh_synthetic_data=True,
                     web_processes=2, threads_per_process=4, consumer_processes=1, ports=list(self.plan['ports'].values()),
                     process_ids=list(pids.values()), consumer_group=self.plan['group'])
        return runtime, stack

    def warmup(self, output):
        """Explicit future warmup entry; actual service approval still required."""
        from tools.a5_r3_warmup import capture
        from tools.a5_r3_snapshot import kafka_ledger
        self.runtime_records()
        def prepare_events():
            self._warmup_worker('prepare')
            return json.loads(self._file('warmup-events.json').read_text(encoding='utf-8'))
        def publish(event, *, destination, key):
            events = json.loads(self._file('warmup-events.json').read_text(encoding='utf-8'))
            require(destination in self.plan['topics'], 'unexpected warmup destination')
            index = self.plan['topics'].index(destination)
            require(event == events[index] and key == str(event['pk']).encode(), 'warmup message mismatch')
            self._warmup_worker(('publish-practice', 'publish-task')[index])
        def domain(task_id):
            self._warmup_worker('domain')
            value = json.loads(self._file('warmup-domain.json').read_text(encoding='utf-8'))
            require(value['task_id'] == task_id, 'wrong warmup domain')
            return value
        return capture(output, self.audit, read_mysql=self._checked_mysql_snapshot, read_kafka=self._checked_kafka_snapshot,
                       prepare_events=prepare_events, publish=publish, read_ledger=lambda a,b: kafka_ledger(self.audit,a,b), domain_reader=domain)

    def campaign(self, supervisor, warmup_archive, output):
        """Future live adapter wiring; no implied approval or automatic startup."""
        from tools.a5_r3_supervisor import capture_ready_campaign
        from tools.a5_r3_http import collect
        from tools.a5_r3_monitor import sample
        from tools.a5_r3_snapshot import kafka_ledger
        require(supervisor.adapter is self, 'wrong supervisor')
        runtime, stack = self.runtime_records()
        web = [runtime['pids']['web1'], runtime['pids']['web2']]
        return capture_ready_campaign(supervisor, warmup_archive, output, self.manifest, self.audit, runtime, stack,
            read_mysql=self._checked_mysql_snapshot, read_kafka=self._checked_kafka_snapshot,
            read_ledger=lambda a,b: kafka_ledger(self.audit,a,b), load=lambda n,r: collect(self.manifest,n,r),
            probe=lambda: sample(self.audit,web,runtime['pids']['consumer']))
