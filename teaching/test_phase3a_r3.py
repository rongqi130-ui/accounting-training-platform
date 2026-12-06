import json
from decimal import Decimal
from urllib.parse import urlencode
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Case, CaseAssessment, CaseContent, CaseResource
from .scoring_forms import MOCK_FIELD_LIMIT, compact_payload_limit
from .services import TEACHER_GROUP
from .test_dynamic_grading import journal


def pack(rows, *, ensure_ascii=True):
    return json.dumps(rows, ensure_ascii=ensure_ascii, separators=(",", ":"))


class CompactTransportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher = get_user_model().objects.create_user("r3-owner")
        cls.teacher.groups.add(Group.objects.create(name=TEACHER_GROUP))
        cls.resource = CaseResource.objects.create(
            creator=cls.teacher, code="R3-SCORE", title="紧凑传输测试", mode=Case.Mode.INDIVIDUAL,
        )
        cls.keys = (str(uuid4()), str(uuid4()))
        cls.content = CaseContent.objects.create(draft=cls.resource, transactions=[
            {"id": key, "number": f"YW-{index}"} for index, key in enumerate(cls.keys, 1)
        ])
        cls.assessment = CaseAssessment.objects.create(content=cls.content)
        cls.url = reverse("resources:scoring_test", args=[cls.resource.pk])

    def setUp(self):
        self.client.force_login(self.teacher)

    def store_reference(self, codes, entries):
        self.content.accounts = [{"code": code, "name": code} for code in codes]
        self.content.save(update_fields=["accounts"])
        self.assessment.reference_answers = {key: journal(*entries) for key in self.keys}
        self.assessment.save(update_fields=["reference_answers"])

    def submit(self, rows, *, payload=None):
        body = urlencode({
            "revision": 0, "lines-TOTAL_FORMS": len(rows), "lines-INITIAL_FORMS": min(2, len(rows)),
            "lines-payload": pack(rows) if payload is None else payload,
        }).encode("ascii")
        return self.client.post(self.url, body, content_type="application/x-www-form-urlencoded"), len(body)

    def standard_rows(self, debit="10010000000000000000", credit="10020000000000000000"):
        self.store_reference((debit, credit), [[(debit, "2.00", None), (credit, None, "2.00")]])
        return [[key, debit, "2.00", "", ""] if side == 0 else [key, credit, "", "2.00", ""]
                for key in self.keys for side in (0, 1)]

    def test_audit_330_rows_and_191585_json_bytes_score_full(self):
        codes = [f"S{3100 + i}".ljust(20, "0") for i in range(142)]
        amounts = {code: Decimal(f"{1 + i % 19}.{i % 97:02d}") for i, code in enumerate(codes)}
        credit = "1019".ljust(20, "0")
        entries = []
        for start in range(0, len(codes), 20):
            group = codes[start:start + 20]
            entries.append([*((code, str(amounts[code]), None) for code in group),
                            (credit, None, str(sum(amounts[code] for code in group)))])
        self.store_reference([*codes, credit], entries)
        rows = []
        for key in self.keys:
            for code in codes:
                values = ("0.01", str(amounts[code] - Decimal("0.01"))) if len(rows) < 88 else (str(amounts[code]),)
                rows.extend([key, code, amount, "", ""] for amount in values)
            rows.append([key, credit, "", str(sum(amounts.values())), ""])
        padded = [[key, code, debit.rjust(128, "\t"), credit.rjust(128, "\t"), deleted]
                  for key, code, debit, credit, deleted in rows]
        self.assertEqual((len(padded), len(pack(padded))), (330, 191585))
        response, wire_bytes = self.submit(padded)
        self.assertLess(wire_bytes, settings.DATA_UPLOAD_MAX_MEMORY_SIZE)
        self.assertContains(response, "100.00 / 100.00 分")
        self.assertContains(response, "已添加 330 / 330 行")

    def test_json_escapes_and_opaque_unicode_choice_values(self):
        rows = self.standard_rows('引号"与反斜杠\\😀', "账户·𐀀")
        rows[0][2] = "\t2.00 \t"
        for ascii_only in (True, False):
            with self.subTest(ensure_ascii=ascii_only):
                response, _ = self.submit(rows, payload=pack(rows, ensure_ascii=ascii_only))
                self.assertContains(response, "100.00 / 100.00 分")
                self.assertEqual(response.context["lines"].forms[0]["account"].value(), rows[0][1])

    def test_1500_browser_format_rows_fit_request_budget_and_extra_row_is_rejected(self):
        debit, credit = "10010000000000000000", "10020000000000000000"
        self.store_reference((debit, credit), [[(debit, "2.00", None), (credit, None, "2.00")]] * 375)
        rows = []
        for key in self.keys:
            for account, debit_amount, credit_amount in [(debit, "1.00", "")] * 748 + [
                (debit, "2.00", ""), (credit, "", "750.00"),
            ]:
                rows.append([key, account, debit_amount.rjust(128, "\t"), credit_amount.rjust(128, "\t"), ""])
        response, wire_bytes = self.submit(rows)
        self.assertLess(wire_bytes, settings.DATA_UPLOAD_MAX_MEMORY_SIZE)
        self.assertContains(response, "100.00 / 100.00 分")
        self.assertContains(response, "已添加 1500 / 1500 行")
        rejected, _ = self.submit(rows + rows[:1])
        self.assertContains(rejected, "最多可提交 1500 行", status_code=400)

    def test_application_envelope_and_django_request_limit_are_both_enforced(self):
        rows = self.standard_rows()
        raw = pack(rows)
        limit = compact_payload_limit(len(rows))
        at_limit, _ = self.submit(rows, payload=raw.ljust(limit))
        self.assertContains(at_limit, "100.00 / 100.00 分")
        beyond, _ = self.submit(rows, payload=raw.ljust(limit + 1))
        self.assertContains(beyond, "测试分录数据超出大小限制", status_code=400)
        with override_settings(DATA_UPLOAD_MAX_MEMORY_SIZE=1024):
            oversized, wire_bytes = self.submit(rows, payload=raw.ljust(1024))
            self.assertGreater(wire_bytes, 1024)
            self.assertEqual(oversized.status_code, 400)
            self.assertNotIn("测试结果", oversized.content.decode())

    def test_ordinary_raw_length_error_retains_bound_rows(self):
        rows = self.standard_rows()
        rows[0][2] = "\t" * MOCK_FIELD_LIMIT + "2.00"
        response, _ = self.submit(rows)
        self.assertContains(response, "原始输入最多 128 个字符")
        self.assertContains(response, 'id="id_lines-0-debit_error"')
        self.assertContains(response, "已添加 4 / 120 行")
        self.assertEqual(response.context["lines"].forms[0]["debit"].value(), rows[0][2])
        self.assertEqual(response.context["lines"].forms[3]["business"].value(), rows[3][0])
        self.assertNotIn("result", response.context)
