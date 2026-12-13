"""在隔离联调库中构造真实账套，用于 3B-3-FINAL 浏览器验收。

数据来源：`tests/fixtures/reports/golden/K0-G01|G05|G07|G08.json`（冻结黄金账例），
经后端真实凭证写入服务落库，随后由正式报表服务计算。**不伪造金额**。

用法（在集成仓库根目录，设置 REPORTS_LOCAL_STATE）：
    <python> -B tools/final_seed_books.py
脚本只写隔离 sqlite，不触碰正式数据库。
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "platform_config.settings_reports_local")

import django  # noqa: E402

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.contrib.auth.models import Group  # noqa: E402

from teaching.models import (  # noqa: E402
    AccountingBook, Case, CaseContent, CaseResource, DynamicVoucher,
)
from teaching.services import TEACHER_GROUP  # noqa: E402

FIXTURES = ROOT / "tests/fixtures/reports/golden"
TEACHER = "final_teacher"
OTHER_TEACHER = "final_teacher_other"
PASSWORD = "final-local-only"


def serialize_cents(value) -> str:
    return f"{Decimal(value) / 100:.2f}" if value is not None else "0.00"


def ensure_teacher(username: str):
    User = get_user_model()
    user, _ = User.objects.get_or_create(username=username)
    user.set_password(PASSWORD)
    user.is_active = True
    user.save()
    group, _ = Group.objects.get_or_create(name=TEACHER_GROUP)
    user.groups.add(group)
    return user


def import_book(owner, key: str, fixture: dict):
    period = fixture["company"]["book"]["period"]
    resource = CaseResource.objects.create(
        creator=owner, code=f"FINAL-{key}-{uuid4().hex[:8]}",
        title=fixture["title"], mode=Case.Mode.INDIVIDUAL)
    book = AccountingBook.objects.create(
        resource=resource, source_revision=resource.revision,
        created_by=owner, request_key=uuid4())

    declared = fixture["case_businesses"]
    business_ids = {row["id"]: uuid5(NAMESPACE_URL, f"k0-final/{key}/{row['id']}") for row in declared}

    CaseContent.objects.create(
        book=book,
        company={"name": fixture["company"]["name"],
                 "period_start": period["start"], "period_end": period["end"]},
        accounts=[{**row, "parent_code": row["parent"]} for row in fixture["accounts"]],
        opening_balances=[{"account": row["code"],
                           "debit": serialize_cents(row["debit_cents"]),
                           "credit": serialize_cents(row["credit_cents"])}
                          for row in fixture["opening"]],
        transactions=[{**row, "id": str(business_ids[row["id"]])} for row in declared],
    )

    # 未完成业务以草稿凭证保留，不虚构金额。
    for row in declared:
        if row["status"] == "draft":
            DynamicVoucher.objects.create(
                book=book, date=row["date"], memo=row["memo"],
                business_id=business_ids[row["id"]], request_key=uuid4(),
                creation_fingerprint="0" * 64, status=DynamicVoucher.Status.DRAFT)

    # 按备忘摘要配对声明业务后写入已校验凭证。
    by_memo = {row["memo"]: row for row in declared}
    sequence = datetime(2026, 1, 1, tzinfo=timezone.utc)
    created = 0
    for index, posting in enumerate(fixture["vouchers"]):
        memo = posting.get("memo") or ""
        declared_row = by_memo.get(memo)
        business_id = business_ids[declared_row["id"]] if declared_row else uuid4()
        status = (DynamicVoucher.Status.READY if posting.get("type") != "draft"
                  else DynamicVoucher.Status.DRAFT)
        voucher = DynamicVoucher.objects.create(
            book=book,
            number=posting.get("number") or f"记-{index + 1:03d}",
            date=posting["date"], memo=memo, business_id=business_id,
            request_key=uuid4(), creation_fingerprint=f"{index:064d}",
            status=status, created_at=sequence)
        sequence = sequence.replace(second=sequence.second + 1) if sequence.second < 59 else sequence
        for line in posting["lines"]:
            # 模型用 Decimal 金额列，且要求借贷至多一侧为正（0 必须为 None）。
            debit = int(line.get("debit_cents") or 0)
            credit = int(line.get("credit_cents") or 0)
            voucher.lines.create(
                position=line["position"], account_code=line["account_code"],
                debit=Decimal(debit) / 100 if debit else None,
                credit=Decimal(credit) / 100 if credit else None)
        created += 1
    return book, created


def import_empty_book(owner):
    """空账套：有科目与零期初，但没有业务与凭证。用于区分空态与真实零。"""
    resource = CaseResource.objects.create(
        creator=owner, code=f"FINAL-EMPTY-{uuid4().hex[:8]}",
        title="空账套（无业务、无凭证）", mode=Case.Mode.INDIVIDUAL)
    book = AccountingBook.objects.create(
        resource=resource, source_revision=resource.revision,
        created_by=owner, request_key=uuid4())
    # 账套内容快照的字段名由 dynamic_ledgers 校验：kind / normal_side / postable，
    # 期初余额用 account 键。写错会以“快照损坏”被拒绝，故在此对齐。
    accounts = [
        {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit",
         "parent": None, "postable": True},
        {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit",
         "parent": None, "postable": True},
    ]
    CaseContent.objects.create(
        book=book,
        company={"name": "空账套示例企业", "period_start": "2026-03-01", "period_end": "2026-03-31"},
        accounts=[{**row, "parent_code": None} for row in accounts],
        opening_balances=[{"account": "1002", "debit": "0.00", "credit": "0.00"},
                          {"account": "4001", "debit": "0.00", "credit": "0.00"}],
        transactions=[],
    )
    return book


def main() -> int:
    owner = ensure_teacher(TEACHER)
    other = ensure_teacher(OTHER_TEACHER)

    mapping = {"G01": "账例一：正常账套", "G05": "账例五：合法亏损",
               "G07": "账例七：仅利润表阻断", "G08": "账例八：年度列降级"}
    print(f"teacher: {TEACHER} / {PASSWORD}")
    print(f"foreign teacher: {OTHER_TEACHER}")
    for key, label in mapping.items():
        fixture = json.loads((FIXTURES / f"K0-{key}.json").read_text(encoding="utf-8"))
        book, count = import_book(owner, key, fixture)
        print(f"  {key:4s} {label:16s} book={book.pk} vouchers={count}")

    empty = import_empty_book(owner)
    print(f"  EMPTY 空账套            book={empty.pk}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
