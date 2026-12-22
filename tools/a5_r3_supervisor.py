"""Ownership-aware lifecycle core for the isolated R3 stack.

No live process launcher/default adapter. The caller must implement approved
OS-specific start/ready/stop operations; this core never kills by bare PID.
Only handles returned by this invocation can be stopped.
"""
from pathlib import Path

from tools.a5_r3_deployment import checked_plan, PROCESS_ROLES
from tools.a5_r3_snapshot import require


BOOT = ('reserve_fresh_paths_and_ports', 'initialize_mysql', 'start:mysql', 'verify_mysql_identity',
        'create_isolated_schema_and_accounts', 'migrate', 'seed_fixture', 'format_fresh_kafka', 'start:kafka',
        'verify_kafka_identity_and_topics', 'start:consumer', 'start:web1', 'start:web2', 'start:nginx',
        'verify_marker_and_session')


def reserve_state(root, plan):
    """Exclusively reserve a new namespace; never delete existing state."""
    checked_plan(plan)
    root = Path(root).resolve(strict=True)
    parent = root/'.local-state'
    require(parent.is_dir() and parent.resolve() == parent, 'invalid local state parent')
    state = parent/plan['namespace']
    state.mkdir(exist_ok=False)
    require(state.resolve().parent == parent, 'unexpected state path')
    return state


class Supervisor:
    def __init__(self, plan, adapter, journal):
        self.plan = checked_plan(plan)
        self.adapter, self.journal = adapter, journal
        self.owned = {}
        self.state = 'new'

    def _record(self, step, status):
        self.journal({'step': step, 'status': status})

    def _step(self, name):
        self._record(name, 'started')
        # A step must only return after its actual predicate was checked.
        require(self.adapter.step(name, self.plan, dict(self.owned)) is True, 'lifecycle step failed: '+name)
        self._record(name, 'verified')

    def _start(self, role):
        require(role in PROCESS_ROLES and role not in self.owned, 'unexpected process role')
        self._record('start:'+role, 'started')
        handle = self.adapter.start(role, self.plan)
        # Register immediately so a later readiness failure cannot orphan it.
        require(handle not in self.owned.values(), 'duplicate process handle')
        self.owned[role] = handle
        require(type(handle.pid) is int and handle.pid > 0 and handle.poll() is None and
                len({h.pid for h in self.owned.values()}) == len(self.owned), 'invalid or duplicate process identity')
        require(self.adapter.ready(role, handle, self.plan) is True and handle.poll() is None,
                'process readiness failed: '+role)
        self._record('start:'+role, 'verified')

    def _stop(self, role):
        handle = self.owned[role]
        self._record('stop:'+role, 'started')
        if handle.poll() is None:
            require(self.adapter.stop(role, handle, self.plan) is True, 'graceful stop failed: '+role)
        require(handle.poll() == 0, 'owned process did not exit cleanly: '+role)
        del self.owned[role]
        self._record('stop:'+role, 'verified')

    def _rollback(self):
        # No measured load has been admitted during boot. Stop dependents
        # before dependencies; stop rollback if a dependent cannot stop.
        for role in reversed(list(self.owned)):
            handle = self.owned[role]
            if handle.poll() not in (None, 0):
                self._step('verify_exited:'+role)
                del self.owned[role]
                self._record('stop:'+role, 'exited_nonzero')
                continue
            self._stop(role)
        self._step('verify_no_owned_listeners')

    def start(self):
        require(self.state == 'new', 'supervisor instance cannot be reused')
        self.state = 'booting'
        try:
            for name in BOOT:
                if name.startswith('start:'):
                    self._start(name.split(':', 1)[1])
                else:
                    self._step(name)
            self.state = 'ready_for_warmup'
        except Exception:
            self.state = 'boot_failed'
            # Do not let an unsuccessful rollback assert cleanup; preserve
            # the remaining owned handles for the operator.
            try:
                if self.owned:
                    self._rollback()
            except Exception:
                self.state = 'cleanup_required'
            raise

    def admit_after_warmup(self, verify_archive):
        require(self.state == 'ready_for_warmup', 'not ready for warmup proof')
        require(all(h.poll() is None for h in self.owned.values()), 'owned process exited')
        self._record('review_business_warmup', 'started')
        baseline = verify_archive()
        require(isinstance(baseline, dict) and 'mysql_after' in baseline and 'kafka_after' in baseline,
                'no independently reviewed warmup baseline')
        ns = self.plan['namespace']
        require(baseline['mysql_after'].get('namespace') == ns and baseline['kafka_after'].get('namespace') == ns and
                set(baseline['kafka_after'].get('partitions', {})) == {t+':0' for t in self.plan['topics']} and
                all(p == dict(low=0, high=1, committed=1) for p in baseline['kafka_after']['partitions'].values()),
                'warmup baseline identity or offsets invalid')
        self._record('review_business_warmup', 'verified')
        self._step('verify_drained_baseline')
        self.state = 'ready_for_load'
        return baseline

    def stop(self):
        require(self.state in ('ready_for_warmup', 'ready_for_load'), 'not in stoppable ready state')
        self.state = 'stopping'
        try:
            self._step('stop_load_admission')
            self._step('drain_http')
            for role in ('nginx', 'web2', 'web1'):
                self._stop(role)
            # A failed drain is a blocker, not permission to stop the
            # consumer or databases and potentially lose pending work.
            self._step('verify_queue_drained')
            for role in ('consumer', 'kafka', 'mysql'):
                self._stop(role)
            self._step('verify_no_owned_listeners')
            self.state = 'stopped'
        except Exception:
            self.state = 'cleanup_required'
            raise


def capture_ready_campaign(supervisor, warmup_archive, output, manifest, audit_config, runtime, stack, **adapters):
    """R3-08 integration boundary: proof and handle identity before load.

    No live adapter is created here. Call only when the earlier approval
    blocker is separately resolved. Caller owns shutdown and diagnostic review.
    """
    from tools.a5_r3_warmup import review
    from tools.a5_r3_runner import capture_campaign
    from tools.a5_r3_deployment import validate_bindings
    pids = validate_bindings(supervisor.plan, manifest, audit_config, runtime)
    require(pids == {role: handle.pid for role, handle in supervisor.owned.items()}, 'runtime does not own those PIDs')
    baseline = supervisor.admit_after_warmup(lambda: review(warmup_archive, audit_config))
    def checked(fn):
        def guarded(*args, **kwargs):
            require(set(supervisor.owned) == set(PROCESS_ROLES) and all(h.poll() is None for h in supervisor.owned.values()),
                    'owned service exited during campaign')
            result = fn(*args, **kwargs)
            require(all(h.poll() is None for h in supervisor.owned.values()), 'owned service exited during campaign')
            return result
        return guarded
    adapters = {name: checked(fn) for name, fn in adapters.items()}
    return capture_campaign(output, supervisor.plan, manifest, audit_config, runtime, stack, initial_baseline=baseline, **adapters)
