"""Local SQLite/fake-counter tests: no live service connections."""
import copy
import os
from types import SimpleNamespace
from unittest import TestCase as UnitTest, mock

from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.test import TestCase, Client
from django.urls import reverse

from practice.models import PracticeAttempt
from tools.a5_r3_fixture import validate_plan, check_django, _seed_rows
from tools.a5_r3_monitor import summarize, windows_sample
from tools.test_a5_r3_audit import config, NS, DRAFT, TASK


def plan():
    value = config()
    value.update(port=29003, marker='a'*32)
    return value


class SeedTests(TestCase):
    def test_seed_sessions_and_foreign_sentinel(self):
        manifest, audit = _seed_rows(validate_plan(plan()))
        self.assertEqual(get_user_model().objects.count(), 101)
        self.assertEqual(Session.objects.count(), 100)
        self.assertEqual(PracticeAttempt.objects.count(), 1)
        actor = manifest['actors'][0]
        self.assertEqual(actor['actor_id'], audit['fixture']['actor_ids'][0])
        self.assertFalse(get_user_model().objects.get(pk=actor['actor_id']).has_usable_password())
        browser = Client(enforce_csrf_checks=True)
        browser.cookies['sessionid'] = actor['session']
        browser.cookies['csrftoken'] = actor['csrf']
        result = browser.post(reverse('practice:start', args=[manifest['case_id']]), HTTP_X_CSRFTOKEN=actor['csrf'])
        self.assertEqual(result.status_code, 302)
        self.assertEqual(browser.get(reverse('practice:edit', args=[manifest['foreign_attempt_id']])).status_code, 404)
        with self.assertRaises(RuntimeError):
            _seed_rows(plan())
        self.assertEqual(get_user_model().objects.count(), 101)

    def test_atomic_failure(self):
        with mock.patch('practice.services.start_attempt', side_effect=RuntimeError('synthetic failure')):
            with self.assertRaises(RuntimeError):
                _seed_rows(plan())
        self.assertEqual(get_user_model().objects.count(), 0)
        self.assertEqual(Session.objects.count(), 0)


class GuardTests(UnitTest):
    def test_refuse_nonfixture_plan(self):
        for field, value in [('port', 8000), ('mysql_port', 29003), ('namespace', 'kuaiji_platform'),
                             ('host', '0.0.0.0'), ('database', 'kuaiji_demo'), ('marker', 'x')]:
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                validate_plan({**plan(), field: value})

    def test_refuse_sqlite_before_connecting(self):
        db = mock.Mock(vendor='sqlite', settings_dict={})
        with self.assertRaises(RuntimeError):
            check_django(plan(), db, SimpleNamespace())
        db.cursor.assert_not_called()


def observations():
    client = dict(namespace=NS, monotonic_origin_s=100, steady_window_s=30, requests=[
        dict(operation='submit_enqueue', status=202, start_ms=29000, elapsed_ms=100),
        dict(operation='submit_poll', status=200, start_ms=30100, elapsed_ms=100)])
    rows = []
    for i in range(34):
        high = 8 if i < 10 else 10
        committed = high if i < 10 or i >= 31 else 8
        rows.append(dict(t=99+i, ended=99+i+.1, host_mib=3000, cpu_total=10000+i*100, cpu_idle=5000+i*70,
            processes={str(p): dict(birth=p+100, rss_mib=50+p) for p in (1, 2, 3)}, connections=7,
            lock_waits=i, deadlocks=0, partitions={DRAFT: dict(low=0, high=high, committed=committed),
                                                     TASK: dict(low=0, high=1, committed=1)}))
    return rows, client


class MonitorTests(UnitTest):
    def test_valid_summary(self):
        rows, client = observations()
        result = summarize(rows, client, [1, 2], 3)
        self.assertEqual(result['host_cpu_pct_peak'], 30)
        self.assertEqual(result['web_memory_mib_peak'], 103)
        self.assertEqual(result['queue_peak_lag'], 2)
        self.assertAlmostEqual(result['drain_ms'], 1000)
        self.assertEqual(result['row_lock_waits_delta'], 33)

    def test_invalid_observations(self):
        original, client = observations()
        for name, mutate in [('gap', lambda s: s.__delitem__(slice(4, 8))),
                             ('restart', lambda s: s[5]['processes']['1'].update(birth=999)),
                             ('offset', lambda s: s[4]['partitions'][TASK].update(committed=-1001)),
                             ('missing', lambda s: s[4].pop('connections')),
                             ('reset', lambda s: s[5].update(lock_waits=0)),
                             ('unfinished', lambda s: s[-1]['partitions'][DRAFT].update(high=11)),
                             ('short', lambda s: s.__delitem__(slice(30, None))),
                             ('slow', lambda s: s[5].update(ended=s[5]['t']+4))]:
            rows = copy.deepcopy(original)
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                mutate(rows)
                summarize(rows, client, [1, 2], 3)

    def test_windows_own_process(self):
        if os.name != 'nt':
            self.skipTest('Windows API only')
        result = windows_sample([os.getpid()])
        self.assertGreater(result['host_mib'], 0)
        self.assertGreater(result['cpu_total'], 0)
        self.assertGreater(result['processes'][str(os.getpid())]['rss_mib'], 0)
