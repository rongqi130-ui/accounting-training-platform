"""R3 local resource monitor. Live sampling requires separate approval.

No service startup or writes. Raw observations are required; summary is not
an acceptance verdict. All clocks use perf_counter on the same host.
"""
import ctypes
from ctypes import wintypes as wt
import time

from tools.a5_r3_gate import finite_number, integer
from tools.a5_r3_snapshot import validate_config, kafka_snapshot, require


def windows_sample(pids):
    from tools.a4_resource_probe import PROCESS_MEMORY_COUNTERS
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    p = ctypes.WinDLL('psapi', use_last_error=True)

    class Memory(ctypes.Structure):
        _fields_ = [('length', wt.DWORD), ('load', wt.DWORD)] + [(n, ctypes.c_ulonglong) for n in
            ('total', 'available', 'page_total', 'page_available', 'virtual_total', 'virtual_available', 'extended')]

    def ft(x):
        return (x.dwHighDateTime << 32) | x.dwLowDateTime

    k.GetSystemTimes.argtypes = [ctypes.POINTER(wt.FILETIME)] * 3
    k.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(Memory)]
    k.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    k.OpenProcess.restype = wt.HANDLE
    k.CloseHandle.argtypes = [wt.HANDLE]
    k.GetProcessTimes.argtypes = [wt.HANDLE] + [ctypes.POINTER(wt.FILETIME)] * 4
    p.GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wt.DWORD]
    idle, kernel, user = wt.FILETIME(), wt.FILETIME(), wt.FILETIME()
    require(k.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)), 'host CPU unavailable')
    memory = Memory()
    memory.length = ctypes.sizeof(memory)
    require(k.GlobalMemoryStatusEx(ctypes.byref(memory)), 'host memory unavailable')
    processes = {}
    for pid in pids:
        handle = k.OpenProcess(0x1000 | 0x0010, False, pid)
        require(handle, 'process unavailable')
        try:
            birth, exit_, system, application = [wt.FILETIME() for _ in range(4)]
            require(k.GetProcessTimes(handle, *map(ctypes.byref, (birth, exit_, system, application))), 'process identity unavailable')
            data = PROCESS_MEMORY_COUNTERS()
            data.cb = ctypes.sizeof(data)
            require(p.GetProcessMemoryInfo(handle, ctypes.byref(data), data.cb), 'process memory unavailable')
            processes[str(pid)] = {'birth': ft(birth), 'rss_mib': data.WorkingSetSize / 1048576}
        finally:
            k.CloseHandle(handle)
    return dict(cpu_total=ft(kernel)+ft(user), cpu_idle=ft(idle), host_mib=(memory.total-memory.available)/1048576,
                processes=processes)


def mysql_sample(config):
    import pymysql
    from tools.a5_capacity import mysql_status
    db = pymysql.connect(host='127.0.0.1', port=config['mysql_port'], database=config['namespace'],
        user=config['mysql_user'], password=config['mysql_password'], connect_timeout=3, read_timeout=4)
    try:
        with db.cursor() as cur:
            cur.execute('SELECT DATABASE(), @@server_uuid, VERSION()')
            require(cur.fetchone() == (config['namespace'], config['server_uuid'], '8.0.23'), 'wrong monitor database')
        status = mysql_status(db)
        return {name: status[key] for name, key in [('connections', 'Threads_connected'),
            ('lock_waits', 'Innodb_row_lock_waits'), ('deadlocks', 'Innodb_deadlocks')]}
    finally:
        db.close()


def sample(config, web_pids, consumer_pid):
    validate_config(config)
    pids = [*web_pids, consumer_pid]
    require(len(pids) == 3 and all(integer(p, 1) for p in pids) and len(set(pids)) == 3, 'wrong process profile')
    started = time.perf_counter()
    host = windows_sample(pids)
    db = mysql_sample(config)
    broker = kafka_snapshot(config)
    return dict(t=started, ended=time.perf_counter(), **host, **db, partitions=broker['partitions'])


def summarize(samples, client, web_pids, consumer_pid):
    """Strictly validate raw observations and produce gate-compatible peaks.

    Drain is a sampled upper bound from the final successful enqueue response
    to the first later observation with no subsequent positive queue lag.
    """
    require(len(web_pids) == 2 and len(set([*web_pids, consumer_pid])) == 3, 'wrong process profile')
    ids = {str(p) for p in [*web_pids, consumer_pid]}
    origin = client.get('monotonic_origin_s')
    window = client.get('steady_window_s')
    require(finite_number(origin) and finite_number(window, 30) and len(samples) >= 2, 'missing observation window')
    requests = client.get('requests', [])
    require(requests and all(finite_number(r.get('start_ms')) and finite_number(r.get('elapsed_ms')) for r in requests), 'missing request timings')
    ends = [origin+(r['start_ms']+r['elapsed_ms'])/1000 for r in requests if r.get('operation') in
            ('autosave_enqueue', 'submit_enqueue') and r.get('status') == 202]
    require(ends, 'missing successful enqueue marker')
    last_enqueue = max(ends)
    last_request = max(origin+(r['start_ms']+r['elapsed_ms'])/1000 for r in requests)
    ns = client['namespace']
    topics = {f'accounting.{ns}.practice.draft.v1:0', f'accounting.{ns}.teaching.task.v1:0'}
    lags, cpu, previous = [], [], None
    for row in samples:
        require(all(finite_number(row.get(key)) for key in ('t', 'ended', 'host_mib')) and row['host_mib'] >= 1
                and 0 <= row['ended']-row['t'] <= 3, 'missing or slow resource observation')
        require(all(integer(row.get(k)) for k in ('cpu_total', 'cpu_idle', 'connections', 'lock_waits', 'deadlocks'))
                and row['connections'] >= 1 and row['cpu_idle'] <= row['cpu_total'], 'missing database/CPU counter')
        require(set(row['processes']) == ids and all(integer(v.get('birth'), 1) and finite_number(v.get('rss_mib'), 1)
                for v in row['processes'].values()), 'missing process observation')
        require(set(row['partitions']) == topics, 'missing Kafka partition')
        lag = 0
        for part in row['partitions'].values():
            require(all(integer(part.get(k)) for k in ('low', 'high', 'committed')) and part['low'] <= part['committed'] <= part['high'],
                    'invalid or uninitialized Kafka position')
            lag += part['high']-part['committed']
        lags.append(lag)
        if previous is not None:
            require(previous['ended'] <= row['t'] and 0 < row['t']-previous['t'] <= 3, 'monitoring gap')
            total = row['cpu_total']-previous['cpu_total']
            idle = row['cpu_idle']-previous['cpu_idle']
            require(0 <= idle <= total and total > 0, 'CPU counter reset')
            cpu.append(100*(total-idle)/total)
            require(all(row[k] >= previous[k] for k in ('lock_waits', 'deadlocks')), 'database counter reset')
            require(all(row['processes'][p]['birth'] == previous['processes'][p]['birth'] for p in ids), 'process restarted')
            require(all(row['partitions'][p][k] >= previous['partitions'][p][k] for p in topics
                        for k in ('low', 'high', 'committed')), 'broker counter regressed')
        previous = row
    require(samples[0]['ended'] <= origin and origin-samples[0]['ended'] <= 3 and
            samples[-1]['t'] >= max(origin+window, last_request) and lags[-1] == 0, 'incomplete workload/drain coverage')
    require(lags[0] == 0, 'nonempty baseline queue')
    drain = next((r['ended']-last_enqueue for i, r in enumerate(samples) if r['t'] >= last_enqueue and not any(lags[i:])), None)
    require(drain is not None, 'queue drain not observed')
    return dict(host_cpu_pct_peak=max(cpu), host_memory_mib_peak=max(r['host_mib'] for r in samples),
        web_memory_mib_peak=max(sum(r['processes'][str(p)]['rss_mib'] for p in web_pids) for r in samples),
        consumer_memory_mib_peak=max(r['processes'][str(consumer_pid)]['rss_mib'] for r in samples),
        mysql_connections_peak=max(r['connections'] for r in samples), row_lock_waits_delta=samples[-1]['lock_waits']-samples[0]['lock_waits'],
        deadlocks_delta=samples[-1]['deadlocks']-samples[0]['deadlocks'], queue_peak_lag=max(lags), drain_ms=drain*1000,
        sample_count=len(samples), sample_span_s=samples[-1]['t']-samples[0]['t'])
