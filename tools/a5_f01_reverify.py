"""Re-run historical deterministic MySQL F01 tests on a fresh isolated schema."""
from hashlib import sha256
from pathlib import Path

from tools.a5_r3_runner import write_new
from tools.a5_r3_snapshot import require


ROOT = Path(__file__).resolve().parents[1]


def adapt(text):
    replacements = {
        'settings.DRAFT_KAFKA_NAMESPACE = "data05r2"':
            'settings.DRAFT_KAFKA_NAMESPACE = os.environ["ACCOUNTING_KAFKA_NAMESPACE"]',
        '        return self.messages\n\n    def commit(self, asynchronous=False):\n'
        '        self.commit_calls.append(asynchronous)\n        return []':
            '        from copy import copy\n'
            '        deliveries = []\n'
            '        for offset, original_message in enumerate(self.messages):\n'
            '            message = copy(original_message)\n'
            '            message._offset = offset\n'
            '            deliveries.append(message)\n'
            '        return deliveries\n\n'
            '    def commit(self, *, offsets, asynchronous=False):\n'
            '        self.commit_calls.append(asynchronous)\n'
            '        assert offsets and all(p.offset == len(self.messages) for p in offsets)\n'
            '        return offsets',
        '    except Exception as exc:  # noqa: BLE001\n'
        '        return f"BLOCKED {type(exc).__name__} args={exc.args}"\n'
        '    finally:\n'
        '        connection.close()\n\n\n'
        'def hook_lock_probe(context, resolved):':
            '    except Exception as exc:  # noqa: BLE001\n'
            '        cause = getattr(exc, "__cause__", None)\n'
            '        cause_text = f"{type(cause).__name__} args={cause.args}" if cause is not None else "none"\n'
            '        return f"BLOCKED {type(exc).__name__} args={exc.args} cause={cause_text}"\n'
            '    finally:\n'
            '        connection.close()\n\n\n'
            'def hook_lock_probe(context, resolved):',
        'print("[F01-10] probes:", probe_results)\n'
        'for name in ("task_update", "book_update", "book_for_update", "business_create"):\n'
        '    assert "BLOCKED" in probe_results[name] and "1205" in probe_results[name], (name, probe_results[name])':
            'print("[F01-10] probes:", probe_results)\n'
            'for name in ("task_update", "book_update", "book_for_update"):\n'
            '    assert "BLOCKED" in probe_results[name] and "1205" in probe_results[name], (name, probe_results[name])\n'
            'business_probe = probe_results["business_create"]\n'
            'assert "BLOCKED" in business_probe and "1205" in business_probe and (\n'
            '    "OperationalError" in business_probe or\n'
            '    ("voucher_busy" in business_probe and "cause=OperationalError" in business_probe)\n'
            '), business_probe',
    }
    for old, new in replacements.items():
        require(text.count(old) == 1, 'historical source changed unexpectedly')
        text = text.replace(old, new)
    return text


def run(adapter, supervisor, evidence):
    source = ROOT.parent / 'DATA-evidence/DATA-05-R2/scripts/a1_mysql_consistency.py'
    original = source.read_bytes()
    text = adapt(original.decode('utf-8').replace('\r\n', '\n'))
    adapted = evidence / 'f01-adapted.py'
    adapted.write_text(text, encoding='utf-8')
    write_new(evidence / 'source-identity.json', {
        'original_sha256': sha256(original).hexdigest(),
        'adapted_sha256': sha256(adapted.read_bytes()).hexdigest(),
        'changes': ['isolated Kafka namespace; fake message offsets and explicit commit interface',
                    'F01-10 accepts the intentional MySQL 1205 to voucher_busy mapping while requiring the original OperationalError cause'],
    })
    supervisor.state = 'booting'
    try:
        supervisor._step('reserve_fresh_paths_and_ports')
        supervisor._step('initialize_mysql')
        supervisor._start('mysql')
        supervisor._step('verify_mysql_identity')
        supervisor._step('create_isolated_schema_and_accounts')
        adapter._run([adapter.binaries['python'], adapted], 'f01-mysql', cwd=ROOT, timeout=360)
        log = adapter._file('f01-mysql.log').read_text(encoding='utf-8', errors='replace')
        (evidence / 'f01-mysql.log').write_text(log, encoding='utf-8')
        require('A1 R2 MYSQL CONSISTENCY VERIFICATION COMPLETE' in log, 'F01 completion marker missing')
        return {'pass': True, 'mode': 'F01-01..12'}
    finally:
        if adapter.state is not None:
            log = adapter._file('f01-mysql.log')
            target = evidence / 'f01-mysql.log'
            if log.is_file() and not target.exists():
                target.write_bytes(log.read_bytes())
        try:
            supervisor._rollback()
            supervisor.state = 'stopped'
        except Exception:
            supervisor.state = 'cleanup_required'
            raise
