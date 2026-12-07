from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch
from uuid import uuid4
import json
import os
import sqlite3
import subprocess
import sys
from threading import Event

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TransactionTestCase

from .dynamic_vouchers import create_voucher, read_voucher, update_voucher
from .models import DynamicVoucherLine
from .test_accounting_books import source_case, teacher
from .test_dynamic_vouchers import new_book, payload_for
from .test_voucher_snapshot_reads import is_line_select


BOOTSTRAP = """
import django
import json
import sys
from django.conf import settings
settings.DATABASES["default"]["NAME"] = sys.argv[1]
django.setup()
from teaching.test_voucher_snapshot_processes import worker
worker(json.loads(sys.argv[2]))
"""


def wait_for_file(path, *, process=None):
    deadline = monotonic() + 15
    interval = Event()
    while not path.exists():
        if process is not None and process.poll() is not None:
            out, err = process.communicate()
            raise AssertionError(f"SQL worker ended before {path.name}: {out}\n{err}")
        if monotonic() >= deadline:
            raise TimeoutError(path.name)
        interval.wait(0.025)


def worker(task):
    gate = Path(task["gate"])

    def pause():
        gate.with_suffix(".ready").touch()
        wait_for_file(gate.with_suffix(".resume"))

    held = []

    def before_statement(execute, sql, params, many, context):
        # Hold the reader after its header statement but before its detail
        # statement. An assembler that needs two statements resumes on the new
        # revision while still holding the old header, which is the reported P1.
        if is_line_select(sql) and not held:
            held.append(True)
            pause()
        return execute(sql, params, many, context)

    actor = get_user_model().objects.get(pk=task["owner"])
    args = actor, task["book"], task["voucher"]
    mode = task["mode"]
    if mode == "read":
        result = read_voucher(*args)
    elif mode == "hold_read":
        with connection.execute_wrapper(before_statement):
            result = read_voucher(*args)
    elif mode == "rollback":
        class InjectedRollback(Exception):
            pass

        bulk_create = DynamicVoucherLine.objects.bulk_create

        def partial_write(rows):
            bulk_create(rows[:1])
            pause()
            raise InjectedRollback

        with patch.object(DynamicVoucherLine.objects, "bulk_create", side_effect=partial_write):
            try:
                update_voucher(*args, 0, task["payload"], ready=False)
            except InjectedRollback:
                result = {"rolled_back": True}
            else:
                raise AssertionError("Partial write was not rolled back")
    else:
        result = update_voucher(*args, 0, task["payload"], ready=task["ready"])
    print(json.dumps(result, default=str), flush=True)


class VoucherSnapshotProcessTests(TransactionTestCase):
    def setUp(self):
        if connection.vendor != "sqlite":
            self.skipTest("This two-process proof uses SQLite WAL")
        self.owner = teacher("snapshot_process_owner")
        resource, self.source = source_case(self.owner)
        self.book = new_book(self.owner, resource)
        self.original = create_voucher(self.owner, self.book.pk, uuid4(), payload_for(self.source), ready=True)
        temporary = TemporaryDirectory(prefix="voucher-wal-")
        self.addCleanup(temporary.cleanup)
        self.state = Path(temporary.name)
        self.db = self.state / "db.sqlite3"
        connection.ensure_connection()
        with closing(sqlite3.connect(self.db)) as cloned:
            connection.connection.backup(cloned)
            self.assertEqual(cloned.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
        self.original_json = json.loads(json.dumps(self.original, default=str))
        self.edit = payload_for(self.source, memo="单借方新草稿", lines=[{"account": "1002", "debit": "9.01"}])
        self.ready_edit = payload_for(
            self.source, number="DZ-R1", date="2026-12-31", memo="年末调整", document_ids=[],
            lines=[{"account": "4001", "credit": "12.34"}, {"account": "1002", "debit": "12.34"}],
        )

    @contextmanager
    def process(self, mode, payload=None, *, ready=False):
        body = {"mode": mode, "owner": self.owner.pk, "book": str(self.book.pk),
                "voucher": str(self.original["id"]), "gate": str(self.state / mode),
                "payload": payload or self.edit, "ready": ready}
        env = {**os.environ, "DJANGO_SETTINGS_MODULE": "platform_config.settings",
               "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        child = subprocess.Popen(
            [sys.executable, "-c", BOOTSTRAP, str(self.db), json.dumps(body)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", env=env,
        )
        try:
            yield child
        finally:
            if child.poll() is None:
                child.kill()
            child.communicate(timeout=15)

    def result(self, child):
        out, err = child.communicate(timeout=20)
        self.assertEqual(child.returncode, 0, err + out)
        return json.loads(out)

    def operation(self, mode, payload=None, *, ready=False):
        with self.process(mode, payload, ready=ready) as child:
            return self.result(child)

    def interleave(self, payload, *, ready):
        """Commit a new revision while an independent reader holds the old header."""
        with self.process("hold_read", payload, ready=ready) as reader:
            wait_for_file(self.state / "hold_read.ready", process=reader)
            latest = self.operation("write", payload, ready=ready)
            (self.state / "hold_read.resume").touch()
            observed = self.result(reader)
        # The reader resumed after the commit, so one consistent snapshot is the
        # whole new revision. Never the old header with the new lines.
        self.assertEqual(observed, latest)
        self.assertEqual(self.operation("read"), latest)
        return observed

    def test_reader_returns_one_complete_revision_while_independent_process_commits(self):
        observed = self.interleave(self.edit, ready=False)
        self.assertEqual((observed["status"], observed["revision"], observed["memo"]), ("draft", 1, "单借方新草稿"))
        self.assertEqual(observed["number"], "DZ-001")
        self.assertEqual(observed["lines"], [{"account": "1002", "debit": "9.01", "credit": None}])

    def test_ready_to_ready_revision_is_observed_whole_across_processes(self):
        observed = self.interleave(self.ready_edit, ready=True)
        self.assertEqual((observed["number"], observed["status"], observed["revision"], observed["memo"]),
                         ("DZ-R1", "ready", 1, "年末调整"))
        self.assertEqual(observed["document_ids"], [])
        self.assertEqual([line["credit"] or line["debit"] for line in observed["lines"]], ["12.34", "12.34"])

    def test_partial_write_is_invisible_to_an_independent_reader_and_rolls_back(self):
        with self.process("rollback") as writer:
            wait_for_file(self.state / "rollback.ready", process=writer)
            self.assertEqual(self.operation("read"), self.original_json)
            (self.state / "rollback.resume").touch()
            self.assertEqual(self.result(writer), {"rolled_back": True})
        self.assertEqual(self.operation("read"), self.original_json)
