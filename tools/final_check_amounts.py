"""核对隔离库中的真实账套与黄金账例预期是否一致。

只读脚本：通过正式 API 取数，与 `tests/fixtures/reports/golden/*.json`
的 expected 逐项比较，任何不一致都打印出来。

用法（集成仓库根目录，设置 REPORTS_LOCAL_STATE）：
    <python> -B tools/final_check_amounts.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "platform_config.settings_reports_local")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.test import Client  # noqa: E402

if "testserver" not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS = [*settings.ALLOWED_HOSTS, "testserver"]

GOLDEN = ROOT / "tests/fixtures/reports/golden"
BOOKS = {
    "G01": "fd281b54-6f86-412b-938d-7021590b2e25",
    "G05": "a31a2eeb-7451-4434-9f36-546511551e27",
    "G07": "49fb3b56-5fa2-4d7a-a7dc-f6e0889490d6",
    "G08": "dd0952f1-c9cd-4d40-96b4-d1fb92bb72cb",
}
ROUTES = {"balance_sheet": "balance-sheet", "income_statement": "income-statement"}


def norm(value):
    if value is None:
        return None
    text = str(value).replace(",", "").strip()
    try:
        return f"{float(text):.2f}"
    except ValueError:
        return text


def main() -> int:
    client = Client()
    assert client.login(username="final_teacher", password="final-local-only")
    problems = 0
    for key, book_id in BOOKS.items():
        fixture = json.loads((GOLDEN / f"K0-{key}.json").read_text(encoding="utf-8"))
        expected = fixture["expected"]
        for kind, route in ROUTES.items():
            response = client.get(f"/api/reports/books/{book_id}/{route}/")
            if response.status_code != 200:
                print(f"{key} {kind}: HTTP {response.status_code}")
                problems += 1
                continue
            payload = response.json()
            items = {row["id"]: row for row in payload["items"]}
            block = expected.get(kind, {})
            amounts = block.get("amounts") or {}
            status = block.get("status")
            if status == "blocked":
                non_null = [i for i, row in items.items()
                            if any(v is not None for v in row["amounts"].values())]
                if non_null:
                    print(f"{key} {kind}: 阻断表仍有金额 {non_null[:3]}")
                    problems += 1
                continue
            bad = []
            for column, values in amounts.items():
                if not isinstance(values, dict):
                    continue
                for item_id, want in values.items():
                    row = items.get(item_id)
                    if row is None:
                        continue
                    got = row["amounts"].get(column)
                    if norm(got) != norm(want):
                        bad.append((item_id, column, want, got))
            print(f"{key} {kind:16s} 项={len(items):2d} 不符={len(bad)}")
            for row in bad[:4]:
                print("     ", row)
            problems += len(bad)
    print(f"\n合计不符: {problems}")
    return 0 if problems == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
