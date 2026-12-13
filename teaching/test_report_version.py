import json

from django.test import SimpleTestCase

from .reports.state_version import build_state_digest
from .reports.template import TEMPLATE_PATH, load_template, parse_template


class ReportVersionTests(SimpleTestCase):
    def test_template_engine_and_check_versions_are_independent_digest_inputs(self):
        template = load_template()
        inputs = {
            "template": template, "book_id": "book",
            "period": {"start": "2026-01-01", "end": "2026-01-31"},
            "accounts": {}, "opening": {}, "vouchers": (), "annual_evidence": {}, "flags": {},
        }
        baseline = build_state_digest(**inputs)
        self.assertEqual(build_state_digest(**inputs), baseline)
        engine = build_state_digest(**inputs, engine_version="1.2.1")
        checks = build_state_digest(**inputs, checks_version="1.2.1")
        self.assertEqual(len({baseline, engine, checks}), 3)
        resource = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
        resource["items"]["balance_sheet"][0]["label"] = "货币资金（变更）"
        updated = parse_template(resource)
        self.assertNotEqual(build_state_digest(**{**inputs, "template": updated}), baseline)
