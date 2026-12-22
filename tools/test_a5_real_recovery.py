"""Offline regression for the isolated backend recovery SQL qualification."""
from unittest import TestCase

from tools.a5_real_recovery import backend_probe_statements


class BackendProbeSqlTests(TestCase):
    def test_statements_qualify_the_isolated_schema(self):
        update_sql, select_sql = backend_probe_statements('a507r3_0123456789ab')
        self.assertEqual(
            update_sql,
            'UPDATE `a507r3_0123456789ab`.practice_practiceattempt '
            'SET revision=revision+100 WHERE id=%s',
        )
        self.assertEqual(
            select_sql,
            'SELECT revision FROM `a507r3_0123456789ab`.practice_practiceattempt WHERE id=%s',
        )

    def test_rejects_unexpected_namespace(self):
        for value in ('', 'teaching', 'a507r3_short', 'a507r3_0123456789ab;DROP TABLE x'):
            with self.assertRaises(RuntimeError):
                backend_probe_statements(value)
