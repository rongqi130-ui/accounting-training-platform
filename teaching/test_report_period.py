from datetime import date
from uuid import uuid4

from django.test import SimpleTestCase

from .reports.period_rules import activity_is_complete, activity_manifest, annual_column_flags


class ReportPeriodRulesTests(SimpleTestCase):
    def test_columns_are_independent_and_unavailable_sources_are_none(self):
        start, end = date(2026, 1, 1), date(2026, 1, 31)
        for opening in (True, False):
            for activity in (True, False):
                with self.subTest(opening=opening, activity=activity):
                    flags = annual_column_flags(start, end, opening_complete=opening, activity_complete=activity)
                    self.assertEqual(flags["year_opening_available"], opening)
                    self.assertEqual(flags["cumulative_available"], activity)
                    self.assertEqual(flags["year_opening_source"], "opening" if opening else None)
                    self.assertEqual(flags["cumulative_source"], "period" if activity else None)
                    self.assertEqual(flags["year_opening_reason"], None if opening else "opening_incomplete")
                    self.assertEqual(flags["cumulative_reason"], None if activity else "annual_activity_incomplete")

    def test_period_must_start_january_first_and_not_cross_year(self):
        for start, end, reason in (
            (date(2026, 1, 2), date(2026, 1, 31), "period_not_start_from_january"),
            (date(2026, 7, 1), date(2026, 7, 31), "period_not_start_from_january"),
            (date(2026, 1, 1), date(2027, 1, 31), "cross_year_period_unsupported"),
        ):
            with self.subTest(start=start, end=end):
                flags = annual_column_flags(start, end, opening_complete=True, activity_complete=True)
                self.assertEqual(flags["year_opening_reason"], reason)
                self.assertEqual(flags["cumulative_reason"], reason)

    def test_manifest_with_gaps_duplicates_invalid_ids_or_out_of_period_dates(self):
        business = str(uuid4())
        valid = {"id": business, "date": "2026-01-05"}
        start, end = date(2026, 1, 1), date(2026, 1, 31)
        for rows in ([], [valid, valid], [None], [{"id": "invalid", "date": valid["date"]}],
                     [{**valid, "date": "2025-12-31"}]):
            with self.subTest(rows=rows):
                self.assertIsNone(activity_manifest(rows, start, end))
        manifest = activity_manifest([valid], start, end)
        self.assertEqual(manifest, {business: valid["date"]})
        self.assertFalse(activity_is_complete(manifest, (), has_drafts=False, has_late_ready=False))
        self.assertFalse(activity_is_complete(manifest, ({"business_id": str(uuid4())},),
                                              has_drafts=False, has_late_ready=False))
        self.assertTrue(activity_is_complete(manifest, ({"business_id": business}, {"business_id": business}),
                                             has_drafts=False, has_late_ready=False))
