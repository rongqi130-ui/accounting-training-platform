"""3B-3-FINAL-R1 · 会计期间读取与显示的最小回归测试。

覆盖本轮修复的核心约束：
* 期间取自内容快照的扁平字段 `period_start` / `period_end`；
* 取不到时返回 None，显示为“期间不可用”；
* **绝不**用账套创建时间或当前日期兜底。
"""

from datetime import datetime, timezone
from unittest.mock import patch
from uuid import uuid4

from django.test import SimpleTestCase, TestCase

from .models import AccountingBook, Case, CaseContent, CaseResource
from .report_pages import PERIOD_UNAVAILABLE, _period_display, _read_period


class PeriodDisplayTests(SimpleTestCase):
    def test_complete_period_renders_start_and_end(self):
        self.assertEqual(_period_display({"start": "2026-01-01", "end": "2026-01-31"}),
                         "2026-01-01 至 2026-01-31")

    def test_missing_period_is_stated_not_invented(self):
        self.assertEqual(_period_display(None), PERIOD_UNAVAILABLE)
        self.assertNotIn("-", PERIOD_UNAVAILABLE.replace("期间不可用", ""))


class ReadPeriodTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model

        self.owner = get_user_model().objects.create_user(f"period_{uuid4().hex[:8]}")
        resource = CaseResource.objects.create(
            creator=self.owner, code=f"PERIOD-{uuid4().hex[:8]}",
            title="期间测试账套", mode=Case.Mode.INDIVIDUAL)
        self.book = AccountingBook.objects.create(
            resource=resource, source_revision=resource.revision,
            created_by=self.owner, request_key=uuid4())

    def _content(self, company):
        CaseContent.objects.create(book=self.book, company=company)

    def test_flat_snapshot_fields_are_used(self):
        # 快照把期间存为扁平字段，而非嵌套的 period 字典。
        self._content({"name": "示例", "period_start": "2026-01-01", "period_end": "2026-01-31"})
        self.assertEqual(_read_period(self.book),
                         {"start": "2026-01-01", "end": "2026-01-31"})

    def test_missing_fields_yield_none(self):
        self._content({"name": "示例"})
        self.assertIsNone(_read_period(self.book))

    def test_blank_fields_yield_none(self):
        self._content({"name": "示例", "period_start": "", "period_end": ""})
        self.assertIsNone(_read_period(self.book))

    def test_no_snapshot_yields_none(self):
        self.assertIsNone(_read_period(self.book))

    def test_creation_time_is_never_used_as_fallback(self):
        # 账套创建于 12 月，但期间缺失；结果不得出现创建月/当日。
        AccountingBook.objects.filter(pk=self.book.pk).update(
            created_at=datetime(2026, 12, 13, tzinfo=timezone.utc))
        self.book.refresh_from_db()
        self._content({"name": "示例"})
        with patch("django.utils.timezone.now",
                   return_value=datetime(2026, 12, 14, tzinfo=timezone.utc)):
            self.assertIsNone(_read_period(self.book))
        self.assertEqual(_period_display(_read_period(self.book)), PERIOD_UNAVAILABLE)
