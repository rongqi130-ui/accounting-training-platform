"""3B-2B 全账套共用读取层、直接核算与动态总分类账专项测试。

I1 覆盖：两阶段读取、科目数与深度容量、直接核算恒等式、闭合保护、SQL 数量、
输入不可变及与原明细账的同批交叉核对。
I2 覆盖：拓扑层级汇总、汇总金额契约、层级闭合、`read_general_ledger` 完整响应、
严格序列化与响应容量、手算案例独立复算、权限与凭证生命周期、真实并发读取。
不公开 `read_trial_balance`（留待 I3）。
"""
import copy
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch
from uuid import UUID, uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import OperationalError, close_old_connections, connection
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext

from .accounting_books import initialize_book
from .attachment_test_data import PDF
from . import dynamic_ledgers
from .dynamic_ledgers import (
    MAX_ACCOUNT_DEPTH, MAX_GL_ACCOUNTS, MAX_GL_RESPONSE_BYTES, MAX_LEDGER_CENTS,
    _calculate_aggregate_accounts, _calculate_direct_accounts, _chart_depth,
    _direct_book_state, _general_ledger_accounts, _read_direct_balances,
    _verify_aggregate_closure, _verify_direct_closure, fetch_validated_vouchers,
    ledger_range, load_book_context, money, read_account_ledger, read_general_ledger,
    read_trial_balance, serialize_cents, strict_response_body,
)
from .models import (
    Case, CaseAssessment, CaseContent, CaseDocumentAttachment, CaseResource,
    DynamicVoucher, DynamicVoucherLine,
)
from .scoring_rules import default_rules
from .test_accounting_books import source_case, teacher
from .test_dynamic_vouchers import new_book, payload_for
from .dynamic_vouchers import create_voucher, reopen_voucher, update_voucher

C = lambda s: int(round(float(s) * 100))  # 元字符串 → 整数分

# 3B-2H-I1 (F04): 初始化阶段会拒绝超限科目表，读取侧样本改由「合法账套 + 直改库」构造。
SAFE_ACCOUNTS = [
    {"code": "1000", "name": "资产", "kind": "asset", "normal_side": "debit"},
    {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit",
     "parent_code": "1000"},
    {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
]


def self_safe_accounts(_target):
    """初始化用的合法科目表；目标科目表在初始化后直接写入数据库。"""
    return SAFE_ACCOUNTS



def chart_case(owner, code, accounts, openings, *, period=("2026-12-01", "2026-12-31")):
    """按自定义科目表与期初构建教师账套（复用项目夹具模式）。"""
    resource = CaseResource.objects.create(creator=owner, code=code, title=code,
                                           mode=Case.Mode.INDIVIDUAL, revision=4)
    business, document, entry = (str(uuid4()) for _ in range(3))
    content = CaseContent.objects.create(
        draft=resource,
        company={"name": "模拟企业", "industry": "零售", "scope": "商品", "background": "教学案例",
                 "period_start": period[0], "period_end": period[1]},
        accounts=accounts,
        opening_balances=openings,
        transactions=[{"id": business, "number": "YW-001", "date": "2026-12-05", "kind": "receipt",
                       "description": "银行收款", "amount": "100.00"}],
        source_documents=[{"id": document, "business_id": business, "kind": "receipt",
                           "fields": {"date": "2026-12-05", "number": "RCPT-1", "payer": "模拟客户",
                                      "payee": "模拟企业", "purpose": "出资", "amount": "100.00"}}],
    )
    CaseAssessment.objects.create(content=content, reference_answers={business: {
        "explanation": "私有解析",
        "entries": [{"id": entry, "memo": "银行收款", "lines": [
            {"account": accounts[0]["code"], "debit": "100.00"},
            {"account": accounts[-1]["code"], "credit": "100.00"},
        ]}],
    }}, scoring_rules=default_rules(content))
    CaseDocumentAttachment.objects.create(content=content, document_id=UUID(document),
                                          name="document.pdf", content_type="application/pdf", data=PDF)
    return initialize_book(owner, resource.pk, uuid4(), draft_revision=resource.revision)


def make_voucher(book, number, day, lines):
    """直接按模型创建 ready 凭证（与明细账测试同模式）；lines=[(code, debit, credit)]。"""
    voucher = DynamicVoucher.objects.create(
        book=book, number=number, date=date(2026, 12, day), business_id=uuid4(),
        memo="通用核算凭证", status=DynamicVoucher.Status.READY, revision=1,
        request_key=uuid4(), creation_fingerprint="0" * 64,
    )
    DynamicVoucherLine.objects.bulk_create([
        DynamicVoucherLine(voucher=voucher, position=i, account_code=code,
                           debit=Decimal(d) if d else None,
                           credit=Decimal(c) if c else None)
        for i, (code, d, c) in enumerate(lines, 1)
    ])
    return voucher


MAIN_ACCOUNTS = [
    {"code": "1000", "name": "资产", "kind": "asset", "normal_side": "debit"},
    {"code": "1001", "name": "流动资产", "kind": "asset", "normal_side": "debit", "parent_code": "1000"},
    {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit", "parent_code": "1001"},
    {"code": "2000", "name": "负债", "kind": "liability", "normal_side": "credit"},
    {"code": "2202", "name": "应付账款", "kind": "liability", "normal_side": "credit", "parent_code": "2000"},
    {"code": "4000", "name": "所有者权益", "kind": "equity", "normal_side": "credit"},
    {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit", "parent_code": "4000"},
]
MAIN_OPENINGS = [
    {"account": "1000", "debit": "100.00"},
    {"account": "1001", "debit": "50.00"},
    {"account": "1002", "debit": "10.00"},
    {"account": "4001", "credit": "160.00"},
]


def main_book(owner, tag="MAIN"):
    return chart_case(owner, f"GL-{tag}", MAIN_ACCOUNTS, MAIN_OPENINGS)


def sum_field(result, key, only_leaves=False):
    parents = {"1000", "1001", "2000", "4000"}
    total = 0
    for code, entry in result["direct"].items():
        if only_leaves and code in parents:
            continue
        total += entry[key]
    return total


def error_of(exc):
    field = next(iter(exc.error_dict))
    inner = exc.error_dict[field][0]
    return field, inner.code, inner.params


FIVE_NETS = ("opening_net", "range_opening_net", "period_debit", "period_credit", "closing_net")


def side_of(cents):
    if cents > 0:
        return "debit"
    if cents < 0:
        return "credit"
    return "balanced"


def reference_ledger(accounts, openings, vouchers, start, end):
    """独立参考实现：整数分、按父链逐节点求和；不调用产品汇总或序列化函数。"""
    parent = {row["code"]: row.get("parent_code") for row in accounts}
    direct = {code: {"opening_debit": 0, "opening_credit": 0, "pre_start_net": 0,
                     "period_debit": 0, "period_credit": 0} for code in parent}
    for row in openings:
        entry = direct[row["account"]]
        entry["opening_debit"] += C(row["debit"]) if row.get("debit") else 0
        entry["opening_credit"] += C(row["credit"]) if row.get("credit") else 0
    for day, lines in vouchers:
        for code, debit, credit in lines:
            entry = direct[code]
            debit_cents = C(debit) if debit else 0
            credit_cents = C(credit) if credit else 0
            if day < start:
                entry["pre_start_net"] += debit_cents - credit_cents
            else:
                entry["period_debit"] += debit_cents
                entry["period_credit"] += credit_cents
    for entry in direct.values():
        entry["opening_net"] = entry["opening_debit"] - entry["opening_credit"]
        entry["range_opening_net"] = entry["opening_net"] + entry["pre_start_net"]
        entry["closing_net"] = (entry["range_opening_net"] + entry["period_debit"]
                                - entry["period_credit"])
    aggregate = {code: {field: 0 for field in FIVE_NETS} for code in parent}
    for code in parent:
        node = code
        while node is not None:
            for field in FIVE_NETS:
                aggregate[node][field] += direct[code][field]
            node = parent[node]
    return direct, aggregate


def assert_matches_reference(case, result, direct, aggregate):
    """逐科目核对响应中 direct 与 aggregate 的每一个金额字段。"""
    for row in result["accounts"]:
        code = row["code"]
        d, a = direct[code], aggregate[code]
        case.assertEqual(row["direct"]["opening"], {
            "debit": money(d["opening_debit"]), "credit": money(d["opening_credit"]),
            "net": money(d["opening_net"]), "side": side_of(d["opening_net"])})
        case.assertEqual(row["direct"]["range_opening"], {
            "net": money(d["range_opening_net"]), "side": side_of(d["range_opening_net"]),
            "amount": money(abs(d["range_opening_net"]))})
        case.assertEqual(row["direct"]["period"], {
            "debit": money(d["period_debit"]), "credit": money(d["period_credit"])})
        case.assertEqual(row["direct"]["closing"], {
            "net": money(d["closing_net"]), "side": side_of(d["closing_net"]),
            "debit": money(max(d["closing_net"], 0)),
            "credit": money(max(-d["closing_net"], 0))})
        case.assertEqual(row["aggregate"]["opening"], {
            "debit": money(max(a["opening_net"], 0)),
            "credit": money(max(-a["opening_net"], 0)),
            "net": money(a["opening_net"]), "side": side_of(a["opening_net"])})
        case.assertEqual(row["aggregate"]["range_opening"], {
            "net": money(a["range_opening_net"]), "side": side_of(a["range_opening_net"]),
            "amount": money(abs(a["range_opening_net"]))})
        case.assertEqual(row["aggregate"]["period"], {
            "debit": money(a["period_debit"]), "credit": money(a["period_credit"])})
        case.assertEqual(row["aggregate"]["closing"], {
            "net": money(a["closing_net"]), "side": side_of(a["closing_net"]),
            "debit": money(max(a["closing_net"], 0)),
            "credit": money(max(-a["closing_net"], 0))})


MAIN_VOUCHERS = [
    (date(2026, 12, 5), [("1002", "100.00", None), ("4001", None, "100.00")]),
    (date(2026, 12, 20), [("2202", "20.00", None), ("1002", None, "20.00")]),
]


def main_book_with_vouchers(owner, tag="MAIN"):
    book = main_book(owner, tag)
    for offset, (day, lines) in enumerate(MAIN_VOUCHERS, start=1):
        make_voucher(book, f"DZ-{offset:03d}", day.day, lines)
    return book


class DirectAccountingMainCaseTests(TestCase):
    """主案例及 X/Y/Z 案例的直接核算复现（设计 §10）。"""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("gl_main_teacher")

    def setUp(self):
        self.book = main_book(self.owner)
        make_voucher(self.book, "DZ-001", 5, [("1002", "100.00", None), ("4001", None, "100.00")])
        make_voucher(self.book, "DZ-002", 20, [("2202", "20.00", None), ("1002", None, "20.00")])

    def test_full_period_main_case_totals(self):
        result = _read_direct_balances(self.owner, self.book.pk)
        d = result["direct"]
        assert sum_field(result, "opening_debit") == C("160.00")
        assert sum_field(result, "opening_credit") == C("160.00")
        assert sum_field(result, "period_debit") == C("120.00")
        assert sum_field(result, "period_credit") == C("120.00")
        assert sum_field(result, "closing_debit") == C("260.00")
        assert sum_field(result, "closing_credit") == C("260.00")
        # 逐科目
        assert d["1002"]["opening_debit"] == C("10.00")
        assert d["1002"]["period_debit"] == C("100.00")
        assert d["1002"]["period_credit"] == C("20.00")
        assert d["1002"]["closing_net"] == C("90.00")
        assert d["1002"]["side"] == "debit"
        assert d["4001"]["closing_net"] == C("-260.00")
        assert d["4001"]["side"] == "credit"
        assert d["2202"]["closing_net"] == C("20.00")

    def test_partial_range_main_case_totals(self):
        result = _read_direct_balances(self.owner, self.book.pk,
                                       start_date="2026-12-10", end_date="2026-12-31")
        d = result["direct"]
        # 直接核算层保留原始期初（F05）；范围起始拆分属试算平衡层（I3，R02）。
        assert sum_field(result, "opening_debit") == C("160.00")
        assert sum_field(result, "opening_credit") == C("160.00")
        # 范围起始净额拆分（设计 §10.1 部分范围手算：借贷各 260.00）
        range_debit = sum(e["range_opening_net"] for e in d.values() if e["range_opening_net"] > 0)
        range_credit = sum(-e["range_opening_net"] for e in d.values() if e["range_opening_net"] < 0)
        assert range_debit == C("260.00") and range_credit == C("260.00")
        assert sum_field(result, "period_debit") == C("20.00")
        assert sum_field(result, "period_credit") == C("20.00")
        assert sum_field(result, "closing_debit") == C("260.00")
        assert sum_field(result, "closing_credit") == C("260.00")
        assert d["1002"]["range_opening_net"] == C("110.00")       # 10 + 100（开始日前）
        assert d["1002"]["pre_start_net"] == C("100.00")
        assert d["4001"]["range_opening_net"] == C("-260.00")

    def test_all_accounts_present_including_zeros(self):
        result = _read_direct_balances(self.owner, self.book.pk)
        assert set(result["direct"]) == {a["code"] for a in MAIN_ACCOUNTS}
        zero = result["direct"]["2000"]
        assert (zero["opening_debit"], zero["opening_credit"], zero["period_debit"],
                zero["period_credit"], zero["closing_net"]) == (0, 0, 0, 0, 0)
        assert zero["side"] == "balanced"

    def test_parent_direct_openings_preserved_and_period_zero(self):
        result = _read_direct_balances(self.owner, self.book.pk)
        d = result["direct"]
        assert d["1000"]["opening_debit"] == C("100.00")   # 父级直接期初原样保留
        assert d["1001"]["opening_debit"] == C("50.00")
        assert d["1000"]["period_debit"] == 0 and d["1000"]["period_credit"] == 0
        assert d["1001"]["closing_net"] == C("50.00")

    def test_case_x_zero_opening_nonzero_range_opening(self):
        book = chart_case(self.owner, "GL-X", [
            {"code": "XA", "name": "甲", "kind": "asset", "normal_side": "debit"},
            {"code": "XB", "name": "乙", "kind": "equity", "normal_side": "credit"},
        ], [])
        make_voucher(book, "DZ-X", 2, [("XA", "50.00", None), ("XB", None, "50.00")])
        result = _read_direct_balances(self.owner, book.pk, start_date="2026-12-10")
        d = result["direct"]
        assert d["XA"]["opening_net"] == 0
        assert d["XA"]["pre_start_net"] == C("50.00")
        assert d["XA"]["range_opening_net"] == C("50.00")
        assert d["XA"]["closing_net"] == C("50.00")

    def test_case_y_nonzero_opening_zero_in_range_amounts(self):
        book = chart_case(self.owner, "GL-Y", [
            {"code": "YC", "name": "丙", "kind": "asset", "normal_side": "debit"},
            {"code": "YD", "name": "丁", "kind": "asset", "normal_side": "debit"},
            {"code": "YE", "name": "戊", "kind": "equity", "normal_side": "credit"},
        ], [
            {"account": "YC", "debit": "80.00"},
            {"account": "YE", "credit": "80.00"},
        ])
        make_voucher(book, "DZ-Y", 5, [("YD", "80.00", None), ("YC", None, "80.00")])
        result = _read_direct_balances(self.owner, book.pk, start_date="2026-12-10")
        d = result["direct"]
        assert d["YC"]["opening_net"] == C("80.00")          # 原始期初非零
        assert d["YC"]["range_opening_net"] == 0              # 被开始日前分录抵销
        assert d["YC"]["period_debit"] == 0 and d["YC"]["period_credit"] == 0
        assert d["YC"]["closing_net"] == 0
        assert d["YD"]["range_opening_net"] == C("80.00")     # 原始期初零但范围期初非零

    def test_case_z_direct_balances_only(self):
        book = chart_case(self.owner, "GL-Z", [
            {"code": "ZA", "name": "总分类资产", "kind": "asset", "normal_side": "debit"},
            {"code": "ZL1", "name": "末级一", "kind": "asset", "normal_side": "debit", "parent_code": "ZA"},
            {"code": "ZL2", "name": "末级二", "kind": "asset", "normal_side": "debit", "parent_code": "ZA"},
            {"code": "ZR2", "name": "另一根节点", "kind": "liability", "normal_side": "credit"},
        ], [
            {"account": "ZL1", "debit": "100.00"},
            {"account": "ZL2", "credit": "40.00"},
            {"account": "ZR2", "credit": "60.00"},
        ])
        result = _read_direct_balances(self.owner, book.pk)
        assert sum_field(result, "closing_debit") == C("100.00")
        assert sum_field(result, "closing_credit") == C("100.00")
        # 根节点汇总借贷各 60.00 留待 I2，本阶段不计算汇总。
        assert not hasattr(result, "aggregate")


class DirectionAndPrecisionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("gl_dir_teacher")

    def test_actual_side_differs_from_normal_side(self):
        book = chart_case(self.owner, "GL-DIR1", [
            {"code": "1122", "name": "应收账款", "kind": "asset", "normal_side": "debit"},
            {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
        ], [{"account": "1122", "debit": "30.00"}, {"account": "4001", "credit": "30.00"}])
        make_voucher(book, "DZ-D1", 10, [("4001", "50.00", None), ("1122", None, "50.00")])
        entry = _read_direct_balances(self.owner, book.pk)["direct"]["1122"]
        assert entry["closing_net"] == C("-20.00")
        assert entry["side"] == "credit"          # 实际方向与 normal_side 不同
        assert entry["closing_credit"] == C("20.00") and entry["closing_debit"] == 0

    def test_side_crossing_and_zeroing(self):
        book = chart_case(self.owner, "GL-DIR2", [
            {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit"},
            {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
        ], [{"account": "1002", "debit": "100.00"}, {"account": "4001", "credit": "100.00"}])
        make_voucher(book, "DZ-D2", 10, [("4001", "150.00", None), ("1002", None, "150.00")])
        assert _read_direct_balances(self.owner, book.pk)["direct"]["1002"]["side"] == "credit"
        make_voucher(book, "DZ-D3", 20, [("1002", "50.00", None), ("4001", None, "50.00")])
        entry = _read_direct_balances(self.owner, book.pk)["direct"]["1002"]
        assert entry["closing_net"] == 0 and entry["side"] == "balanced"

    def test_multiple_lines_same_account_same_voucher(self):
        book = chart_case(self.owner, "GL-DIR3", [
            {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit"},
            {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
        ], [])
        make_voucher(book, "DZ-D4", 10, [("1002", "30.00", None), ("1002", "20.00", None),
                                         ("4001", None, "50.00")])
        entry = _read_direct_balances(self.owner, book.pk)["direct"]["1002"]
        assert entry["period_debit"] == C("50.00")

    def test_same_account_debit_and_credit_across_vouchers(self):
        book = chart_case(self.owner, "GL-DIR4", [
            {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit"},
            {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
        ], [])
        make_voucher(book, "DZ-D5", 10, [("1002", "50.00", None), ("4001", None, "50.00")])
        make_voucher(book, "DZ-D6", 20, [("4001", "30.00", None), ("1002", None, "30.00")])
        entry = _read_direct_balances(self.owner, book.pk)["direct"]["1002"]
        assert entry["period_debit"] == C("50.00") and entry["period_credit"] == C("30.00")
        assert entry["closing_net"] == C("20.00")

    def test_cent_precision_accumulation(self):
        book = chart_case(self.owner, "GL-DIR5", [
            {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit"},
            {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
        ], [])
        make_voucher(book, "DZ-D7", 10, [("1002", "0.01", None), ("1002", "0.02", None),
                                         ("4001", None, "0.03")])
        entry = _read_direct_balances(self.owner, book.pk)["direct"]["1002"]
        assert entry["period_debit"] == 3   # 整数分精确：0.01+0.02=0.03

    def test_large_amount_accumulation_exact(self):
        book = chart_case(self.owner, "GL-DIR6", [
            {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit"},
            {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
        ], [])
        make_voucher(book, "DZ-D8", 10, [("1002", "999999999.99", None), ("4001", None, "999999999.99")])
        make_voucher(book, "DZ-D9", 20, [("1002", "999999999.99", None), ("4001", None, "999999999.99")])
        entry = _read_direct_balances(self.owner, book.pk)["direct"]["1002"]
        assert entry["period_debit"] == 2 * C("999999999.99")
        assert entry["period_debit"] < 10 ** 19 - 1


class SixAccountTypeTests(TestCase):
    def test_six_kinds_openings_and_activity(self):
        owner = teacher("gl_six_teacher")
        book = chart_case(owner, "GL-SIX", [
            {"code": "1001", "name": "库存现金", "kind": "asset", "normal_side": "debit"},
            {"code": "2202", "name": "应付账款", "kind": "liability", "normal_side": "credit"},
            {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
            {"code": "5001", "name": "生产成本", "kind": "cost", "normal_side": "debit"},
            {"code": "6001", "name": "主营业务收入", "kind": "income", "normal_side": "credit"},
            {"code": "6602", "name": "管理费用", "kind": "expense", "normal_side": "debit"},
        ], [
            {"account": "1001", "debit": "100.00"},
            {"account": "5001", "debit": "50.00"},
            {"account": "6602", "debit": "50.00"},
            {"account": "2202", "credit": "100.00"},
            {"account": "4001", "credit": "50.00"},
            {"account": "6001", "credit": "50.00"},
        ])
        make_voucher(book, "DZ-S1", 15, [("6602", "10.00", None), ("6001", None, "10.00")])
        d = _read_direct_balances(owner, book.pk)["direct"]
        assert d["6602"]["period_debit"] == C("10.00") and d["6602"]["closing_net"] == C("60.00")
        assert d["6001"]["period_credit"] == C("10.00") and d["6001"]["closing_net"] == C("-60.00")
        assert d["5001"]["closing_net"] == C("50.00")
        assert sum_field({"direct": d}, "period_debit") == C("10.00")
        assert sum_field({"direct": d}, "period_credit") == C("10.00")


class DateRangeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("gl_date_teacher")

    def setUp(self):
        self.book = main_book(self.owner, "DATE")
        make_voucher(self.book, "DZ-T1", 5, [("1002", "100.00", None), ("4001", None, "100.00")])
        make_voucher(self.book, "DZ-T2", 20, [("2202", "20.00", None), ("1002", None, "20.00")])
        make_voucher(self.book, "DZ-T3", 31, [("1002", "7.00", None), ("4001", None, "7.00")])

    def test_default_equals_explicit_full_period(self):
        default = _read_direct_balances(self.owner, self.book.pk)
        explicit = _read_direct_balances(self.owner, self.book.pk,
                                         start_date="2026-12-01", end_date="2026-12-31")
        assert default["direct"] == explicit["direct"]
        assert default["range"]["defaulted"] is True

    def test_single_day_and_boundaries(self):
        result = _read_direct_balances(self.owner, self.book.pk,
                                       start_date="2026-12-20", end_date="2026-12-20")
        d = result["direct"]
        # 12-20 当日凭证计入本期（含开始日与结束日）
        assert d["2202"]["period_debit"] == C("20.00")
        assert d["1002"]["period_credit"] == C("20.00")
        # 12-05 与 12-20 之前的发生进入范围起始；12-31 > end 完全排除
        assert d["1002"]["pre_start_net"] == C("100.00")
        assert d["1002"]["range_opening_net"] == C("110.00")
        assert d["4001"]["period_credit"] == 0
        assert d["1002"]["closing_net"] == C("90.00")   # 110 − 20，12-31 的 7.00 不在查询内

    def test_partial_range_excludes_after_end(self):
        result = _read_direct_balances(self.owner, self.book.pk, end_date="2026-12-31")
        assert sum_field(result, "period_debit") == C("127.00")  # 100+20+7


class EmptyBookTests(TestCase):
    def test_zero_book_all_accounts_zero(self):
        owner = teacher("gl_empty_teacher")
        book = chart_case(owner, "GL-EMPTY", [
            {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit"},
            {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
        ], [])
        result = _read_direct_balances(owner, book.pk)
        assert set(result["direct"]) == {"1002", "4001"}
        for entry in result["direct"].values():
            assert all(entry[k] == 0 for k in ("opening_debit", "opening_credit",
                                               "pre_start_net", "period_debit",
                                               "period_credit", "closing_net"))
        assert result["counts"]["lines"] == 0
        assert "entries" not in result["counts"]   # 全账套路径不伪造 entries（F01-E）


class CapacityTests(TestCase):
    """F04：科目数量与深度容量（仅全账套路径）。"""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("gl_cap_teacher")

    @staticmethod
    def chain_accounts(depth):
        """根 + depth 层单链；根深度 0。"""
        accounts = [{"code": "C0000", "name": "根", "kind": "asset", "normal_side": "debit"}]
        for i in range(1, depth + 1):
            accounts.append({"code": f"C{i:04d}", "name": f"层{i}", "kind": "asset",
                             "normal_side": "debit", "parent_code": f"C{i-1:04d}"})
        return accounts

    @staticmethod
    def wide_accounts(count):
        accounts = [{"code": "W0000", "name": "根", "kind": "asset", "normal_side": "debit"}]
        for i in range(1, count):
            kind = "asset" if i % 2 else "equity"
            side = "debit" if kind == "asset" else "credit"
            accounts.append({"code": f"W{i:04d}", "name": f"科{i}", "kind": kind,
                             "normal_side": side, "parent_code": "W0000"})
        return accounts

    @staticmethod
    def book_with_accounts(owner, code, accounts):
        """构造读取侧要拒绝的超限账套。

        3B-2H-I1 (F04) 起，新账套初始化会拒绝超过 2000 科目或 64 层的科目表，
        因此无法再经由服务层造出读取侧的超限样本。这里先初始化一个合法账套，
        再把科目表直接写入数据库，等价于「历史遗留的超限账套」，用于验证读取侧
        的拒绝与异常优先级——被测行为本身未变。
        """
        book = chart_case(owner, code, self_safe_accounts(accounts), [])
        content = book.content_snapshot
        from django.db import connection as _connection

        from .models import CaseContent as _Content

        encoder = _Content._meta.get_field("accounts").encoder
        with _connection.cursor() as cursor:
            cursor.execute("UPDATE teaching_casecontent SET accounts = %s WHERE id = %s",
                           [json.dumps(accounts, cls=encoder), content.pk])
        book.refresh_from_db()
        return book

    def test_account_count_boundaries(self):
        for count, accepted in ((1999, True), (2000, True), (2001, False)):
            book = self.book_with_accounts(self.owner, f"GL-N{count}",
                                           self.wide_accounts(count))
            if accepted:
                result = _read_direct_balances(self.owner, book.pk)
                assert len(result["direct"]) == count
            else:
                with self.assertRaises(ValidationError) as caught:
                    _read_direct_balances(self.owner, book.pk)
                field, code, params = error_of(caught.exception)
                assert (field, code) == ("book", "ledger_capacity_exceeded")
                assert params["scope"] == "accounts"
                assert params["limit"] == MAX_GL_ACCOUNTS == 2000
                assert params["actual"] == count
                assert params["truncated"] is False
                assert params["label"] == "科目数量"
                assert params["end"] == "2026-12-31"   # 期间结束日（F01-B）

    def test_depth_boundaries(self):
        for depth, accepted in ((0, True), (1, True), (63, True), (64, True), (65, False)):
            book = self.book_with_accounts(self.owner, f"GL-P{depth}",
                                           self.chain_accounts(depth))
            assert _chart_depth({a["code"]: {"parent": a.get("parent_code")} for a in
                                 self.chain_accounts(depth)}) == depth
            if accepted:
                assert len(_read_direct_balances(self.owner, book.pk)["direct"]) == depth + 1
            else:
                with self.assertRaises(ValidationError) as caught:
                    _read_direct_balances(self.owner, book.pk)
                field, code, params = error_of(caught.exception)
                assert (field, code) == ("book", "ledger_capacity_exceeded")
                assert params["scope"] == "depth"
                assert params["limit"] == MAX_ACCOUNT_DEPTH == 64
                assert params["actual"] == 65
                assert params["truncated"] is False
                assert params["label"] == "科目层级"

    def test_multi_root_tree_ok(self):
        book = chart_case(self.owner, "GL-MR", [
            {"code": "R1", "name": "根一", "kind": "asset", "normal_side": "debit"},
            {"code": "R2", "name": "根二", "kind": "liability", "normal_side": "credit"},
            {"code": "L1", "name": "叶一", "kind": "asset", "normal_side": "debit", "parent_code": "R1"},
        ], [{"account": "R1", "debit": "10.00"}, {"account": "R2", "credit": "10.00"}])
        result = _read_direct_balances(self.owner, book.pk)
        assert result["direct"]["R1"]["opening_debit"] == C("10.00")
        assert result["direct"]["R2"]["opening_credit"] == C("10.00")

    def test_structural_damages(self):
        """结构损坏经快照注入（initialize_book 本身会拒绝非法结构）。"""
        cases = {
            "未知父级": [{"code": "U1", "name": "孤", "kind": "asset", "normal_side": "debit",
                         "parent_code": "NOPE"}],
            "自引用": [{"code": "S1", "name": "自", "kind": "asset", "normal_side": "debit",
                       "parent_code": "S1"}],
            "循环引用": [{"code": "X1", "name": "环一", "kind": "asset", "normal_side": "debit",
                        "parent_code": "X2"},
                        {"code": "X2", "name": "环二", "kind": "asset", "normal_side": "debit",
                        "parent_code": "X1"}],
        }
        valid = [{"code": "V1", "name": "合法", "kind": "asset", "normal_side": "debit"}]
        for name, accounts in cases.items():
            book = chart_case(self.owner, f"GL-BAD-{name}", valid, [])
            snapshot = book.content_snapshot
            snapshot.accounts = accounts
            snapshot.save()
            with self.assertRaises(ValidationError) as caught:
                _read_direct_balances(self.owner, book.pk)
            field, code, params = error_of(caught.exception)
            assert code == "ledger_snapshot_damaged", name

    def test_non_list_container(self):
        book = main_book(self.owner, "NONLIST")
        snapshot = book.content_snapshot
        snapshot.accounts = {"not": "a list"}
        snapshot.save()
        with self.assertRaises(ValidationError) as caught:
            _read_direct_balances(self.owner, book.pk)
        field, code, params = error_of(caught.exception)
        assert code == "ledger_snapshot_damaged"
        assert "科目表不是列表" in str(caught.exception.message_dict)

    def test_period_damage_beats_account_capacity(self):
        """期间损坏（快照结构）先于科目数量检查（F01-A 顺序）。"""
        book = self.book_with_accounts(self.owner, "GL-PRIO1", self.wide_accounts(2001))
        snapshot = book.content_snapshot
        snapshot.company = {"name": "坏期间"}   # 期间缺失
        snapshot.save()
        with self.assertRaises(ValidationError) as caught:
            _read_direct_balances(self.owner, book.pk)
        _, code, _ = error_of(caught.exception)
        assert code == "ledger_snapshot_damaged"

    def test_account_capacity_beats_tree_damage(self):
        """科目数量检查先于科目树深层校验（F01-A 顺序）。"""
        accounts = self.wide_accounts(2001)
        accounts[5]["parent_code"] = "MISSING"
        book = self.book_with_accounts(self.owner, "GL-PRIO2", self.wide_accounts(2001))
        snapshot = book.content_snapshot
        snapshot.accounts = accounts
        snapshot.save()
        with self.assertRaises(ValidationError) as caught:
            _read_direct_balances(self.owner, book.pk)
        _, code, params = error_of(caught.exception)
        assert code == "ledger_capacity_exceeded" and params["scope"] == "accounts"

    def test_depth_capacity_beats_opening_damage(self):
        """深度检查（序 5）先于期初校验（序 6）。"""
        book = self.book_with_accounts(self.owner, "GL-PRIO3", self.chain_accounts(65))
        snapshot = book.content_snapshot
        snapshot.opening_balances = [{"account": "C0000", "debit": "10.00"}]  # 不平衡期初
        snapshot.save()
        with self.assertRaises(ValidationError) as caught:
            _read_direct_balances(self.owner, book.pk)
        _, code, params = error_of(caught.exception)
        assert code == "ledger_capacity_exceeded" and params["scope"] == "depth"

    def test_new_caps_do_not_affect_account_ledger(self):
        """同一超限账套：全账套拒绝，明细账仍按原契约处理。"""
        book = self.book_with_accounts(self.owner, "GL-CAPS", self.wide_accounts(2001))
        with self.assertRaises(ValidationError):
            _read_direct_balances(self.owner, book.pk)
        # 明细账不传容量参数：2001 科目的账套仍可读取末级科目
        result = read_account_ledger(self.owner, book.pk, "W0001")
        assert result["account"]["code"] == "W0001"
        # 深度超限账套同理
        deep = self.book_with_accounts(self.owner, "GL-CAPS2", self.chain_accounts(65))
        with self.assertRaises(ValidationError):
            _read_direct_balances(self.owner, deep.pk)
        assert read_account_ledger(self.owner, deep.pk, "C0065")["account"]["code"] == "C0065"


class SqlAndIsolationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("gl_sql_teacher")

    def test_whole_book_success_path_four_selects(self):
        book = main_book(self.owner, "SQL")
        make_voucher(book, "DZ-SQL", 10, [("1002", "10.00", None), ("4001", None, "10.00")])
        with CaptureQueriesContext(connection) as ctx:
            _read_direct_balances(self.owner, book.pk)
        selects = [q for q in ctx.captured_queries if q["sql"].strip().upper().startswith("SELECT")]
        assert len(selects) == 4, [q["sql"][:80] for q in selects]

    def test_calculation_and_closure_issue_no_sql(self):
        book = main_book(self.owner, "SQL2")
        make_voucher(book, "DZ-SQL2", 10, [("1002", "10.00", None), ("4001", None, "10.00")])
        context = load_book_context(self.owner, book.pk,
                                    account_cap=MAX_GL_ACCOUNTS, depth_cap=MAX_ACCOUNT_DEPTH)
        resolved = ledger_range(context.period, None, None)
        rows, counts, vouchers = fetch_validated_vouchers(context, resolved)
        with CaptureQueriesContext(connection) as ctx:
            direct, consumed = _calculate_direct_accounts(context, resolved, vouchers)
            _verify_direct_closure(context, resolved, vouchers, direct, consumed)
        assert len(ctx.captured_queries) == 0

    def test_inputs_not_mutated(self):
        book = main_book(self.owner, "IMM")
        make_voucher(book, "DZ-IMM", 10, [("1002", "10.00", None), ("4001", None, "10.00")])
        context = load_book_context(self.owner, book.pk,
                                    account_cap=MAX_GL_ACCOUNTS, depth_cap=MAX_ACCOUNT_DEPTH)
        resolved = ledger_range(context.period, None, None)
        rows, counts, vouchers = fetch_validated_vouchers(context, resolved)
        openings_before = copy.deepcopy(context.openings)
        vouchers_before = copy.deepcopy(vouchers)
        direct, consumed = _calculate_direct_accounts(context, resolved, vouchers)
        _verify_direct_closure(context, resolved, vouchers, direct, consumed)
        assert context.openings == openings_before
        assert vouchers == vouchers_before


class ClosureGuardTests(TestCase):
    """F06：内部闭合保护异常路径（注入验证，纯计算无数据库写入）。"""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("gl_close_teacher")

    def setUp(self):
        self.book = main_book(self.owner, "CLOSE")
        make_voucher(self.book, "DZ-C1", 10, [("1002", "10.00", None), ("4001", None, "10.00")])
        self.context = load_book_context(self.owner, self.book.pk,
                                         account_cap=MAX_GL_ACCOUNTS, depth_cap=MAX_ACCOUNT_DEPTH)
        self.resolved = ledger_range(self.context.period, None, None)
        self.rows, self.counts, self.vouchers = fetch_validated_vouchers(self.context, self.resolved)
        self.direct, self.consumed = _calculate_direct_accounts(self.context, self.resolved,
                                                                self.vouchers)

    def assert_inconsistent(self, direct, consumed, expected_check=None):
        with self.assertRaises(ValidationError) as caught:
            _verify_direct_closure(self.context, self.resolved, self.vouchers, direct, consumed)
        field, code, params = error_of(caught.exception)
        assert (field, code) == ("book", "ledger_internal_inconsistency")
        assert params["scope"] == "direct_accounting"
        assert params["check"]
        assert isinstance(params["failed_checks"], list) and params["failed_checks"]
        if expected_check:
            assert expected_check in params["failed_checks"]
        return params

    def test_tampered_closing_net(self):
        direct = copy.deepcopy(self.direct)
        direct["1002"]["closing_net"] += 1
        params = self.assert_inconsistent(direct, self.consumed, "closing_identity")
        assert params.get("account") == "1002"

    def test_tampered_consumption(self):
        self.assert_inconsistent(self.direct, self.consumed - 1, "consumption")

    def test_tampered_period_breaks_balance(self):
        # 一致式篡改（发生额与期末同步偏移）：逐科目恒等式仍成立，
        # 仅全体聚合平衡被破坏，验证聚合层检查独立生效。
        direct = copy.deepcopy(self.direct)
        direct["4001"]["period_credit"] -= 1
        direct["4001"]["closing_net"] += 1        # 恒等式 3 保持：范围起始+借−贷=期末
        direct["4001"]["closing_credit"] -= 1     # 拆分保持一致（−25999 → 贷 25999）
        params = self.assert_inconsistent(direct, self.consumed, "period_balance")
        assert "difference" in params

    def test_missing_account_coverage(self):
        direct = copy.deepcopy(self.direct)
        del direct["2202"]
        self.assert_inconsistent(direct, self.consumed, "account_coverage")

    def test_valid_data_passes(self):
        _verify_direct_closure(self.context, self.resolved, self.vouchers,
                               self.direct, self.consumed)   # 不抛异常


class DirectSourceGuardTests(TestCase):
    """F01-A 反证：独立二次汇总须识别等额互换、整张凭证漏计/重复与错科目归集。"""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("gl_src_guard_teacher")

    def setUp(self):
        self.book = main_book_with_vouchers(self.owner, "GLSRC")
        (self.context, self.resolved, self.counts, self.direct,
         self.consumed) = _direct_book_state(self.owner, self.book.pk)
        _rows, _counts, self.vouchers = fetch_validated_vouchers(self.context, self.resolved)

    def assert_source_failure(self, *, direct=None, vouchers=None, consumed=None,
                              counts=None, expected):
        with self.assertRaises(ValidationError) as caught:
            _verify_direct_closure(
                self.context, self.resolved,
                self.vouchers if vouchers is None else vouchers,
                self.direct if direct is None else direct,
                self.consumed if consumed is None else consumed,
                self.counts if counts is None else counts)
        field, code, params = error_of(caught.exception)
        assert (field, code) == ("book", "ledger_internal_inconsistency")
        assert params["scope"] == "direct_accounting"
        assert expected in params["failed_checks"], params["failed_checks"]
        return params

    def test_swapped_equal_openings_detected(self):
        """两个科目期初等额互换：总额与借贷平衡不变，只有原始快照能识破。"""
        book = chart_case(self.owner, "GL-SWAP", [
            {"code": "A", "name": "甲", "kind": "asset", "normal_side": "debit"},
            {"code": "B", "name": "乙", "kind": "liability", "normal_side": "credit"},
        ], [{"account": "A", "debit": "30.00"}, {"account": "B", "credit": "30.00"}])
        real = dynamic_ledgers.ledger_openings

        def swapped(snapshot, accounts):
            values, debit, credit = real(snapshot, accounts)
            values = dict(values)
            values["A"], values["B"] = values["B"], values["A"]
            return values, debit, credit

        with patch("teaching.dynamic_ledgers.ledger_openings", side_effect=swapped):
            with self.assertRaises(ValidationError) as caught:
                _read_direct_balances(self.owner, book.pk)
        _, code, params = error_of(caught.exception)
        assert code == "ledger_internal_inconsistency"
        assert "opening_source" in params["failed_checks"]

    def test_whole_voucher_duplicated_detected(self):
        """整张平衡凭证被重复累计：逐科目恒等式与总额自洽，仍须拒绝。"""
        params = self.assert_source_failure(
            vouchers=self.vouchers * 2, consumed=self.consumed * 2,
            counts=self.counts, expected="voucher_count")
        assert params["expected"] == self.counts["vouchers"]
        assert params["actual"] == len(self.vouchers) * 2

    def test_whole_voucher_omitted_detected(self):
        """漏计一张完整平衡凭证：总借=总贷仍成立，须由凭证计数对账识破。"""
        kept = self.vouchers[:-1]
        params = self.assert_source_failure(
            vouchers=kept, consumed=sum(len(v["lines"]) for v in kept),
            counts=self.counts, expected="voucher_count")
        assert params["difference"] == len(kept) - self.counts["vouchers"]

    def test_same_amount_line_booked_to_other_account_detected(self):
        """错科目归集：总额与平衡不变，逐科目发生额必须暴露。"""
        book = chart_case(self.owner, "GL-MISBOOK", [
            {"code": "A", "name": "甲", "kind": "asset", "normal_side": "debit"},
            {"code": "B", "name": "乙", "kind": "asset", "normal_side": "debit"},
            {"code": "C", "name": "丙", "kind": "equity", "normal_side": "credit"},
        ], [])
        make_voucher(book, "DZ-MB", 10, [("A", "50.00", None), ("B", "30.00", None),
                                         ("C", None, "80.00")])
        context = load_book_context(self.owner, book.pk, account_cap=MAX_GL_ACCOUNTS,
                                    depth_cap=MAX_ACCOUNT_DEPTH)
        resolved = ledger_range(context.period, None, None)
        _rows, _counts, vouchers = fetch_validated_vouchers(context, resolved)
        direct, _consumed = _calculate_direct_accounts(context, resolved, vouchers)
        direct["A"]["period_debit"], direct["B"]["period_debit"] = (
            direct["B"]["period_debit"], direct["A"]["period_debit"])
        for code in ("A", "B"):
            direct[code]["closing_net"] = direct[code]["range_opening_net"] + \
                direct[code]["period_debit"]
            direct[code]["closing_debit"] = max(direct[code]["closing_net"], 0)
            direct[code]["closing_credit"] = max(-direct[code]["closing_net"], 0)
            direct[code]["side"] = side_of(direct[code]["closing_net"])
        with self.assertRaises(ValidationError) as caught:
            _verify_direct_closure(context, resolved, vouchers, direct, _consumed, _counts)
        _, code, params = error_of(caught.exception)
        assert code == "ledger_internal_inconsistency"
        assert "source_identity" in params["failed_checks"], params["failed_checks"]
        assert params["account"] in {"A", "B"}

    def test_missed_pre_start_entry_detected(self):
        """漏计开始日前分录：恒等式被同步篡改后仍须由逐科目二次汇总识破。"""
        direct = copy.deepcopy(self.direct)
        direct["1002"]["pre_start_net"] += C("50.00")
        direct["1002"]["range_opening_net"] += C("50.00")
        direct["1002"]["closing_net"] += C("50.00")
        direct["1002"]["closing_debit"] += C("50.00")
        self.assert_source_failure(direct=direct, expected="source_identity")


class CrossCheckWithAccountLedgerTests(TestCase):
    """F08：同批数据下直接核算与原明细账交叉核对（不变量 1–4）。"""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("gl_cross_teacher")

    def setUp(self):
        self.book = main_book(self.owner, "CROSS")
        make_voucher(self.book, "DZ-X1", 5, [("1002", "100.00", None), ("4001", None, "100.00")])
        make_voucher(self.book, "DZ-X2", 20, [("2202", "20.00", None), ("1002", None, "20.00")])

    def _cents_of(self, text):
        return C(text)

    def test_invariants_for_leaf_account(self):
        for start, end in ((None, None), ("2026-12-10", "2026-12-31"), ("2026-12-20", "2026-12-20")):
            ledger = read_account_ledger(self.owner, self.book.pk, "1002",
                                         start_date=start, end_date=end)
            whole = _read_direct_balances(self.owner, self.book.pk,
                                          start_date=start, end_date=end)
            entry = whole["direct"]["1002"]
            # 1. 原始期初
            assert self._cents_of(ledger["opening_balance"]["debit"]) == entry["opening_debit"]
            assert self._cents_of(ledger["opening_balance"]["credit"]) == entry["opening_credit"]
            # 2. 范围起始净额
            assert self._cents_of(ledger["range_opening_balance"]["net"]) == entry["range_opening_net"]
            # 3. 本期发生额
            assert self._cents_of(ledger["totals"]["debit"]) == entry["period_debit"]
            assert self._cents_of(ledger["totals"]["credit"]) == entry["period_credit"]
            # 4. 期末净额
            assert self._cents_of(ledger["closing_balance"]["net"]) == entry["closing_net"]

    def test_create_voucher_path_integration(self):
        """真实服务写入路径（create_voucher）与直接核算联动。"""
        resource, source = source_case(self.owner, "GL-CVI")
        book = new_book(self.owner, resource)
        create_voucher(self.owner, book.pk, uuid4(), payload_for(source), ready=True)
        whole = _read_direct_balances(self.owner, book.pk)
        assert sum_field(whole, "period_debit") == C("0.30")   # payload_for 借方合计 0.10+0.20
        assert sum_field(whole, "period_credit") == C("0.30")


class ChartDepthUnitTests(TestCase):
    def test_depth_semantics(self):
        accounts = {"R": {"parent": None}, "A": {"parent": "R"}, "B": {"parent": "A"}}
        assert _chart_depth(accounts) == 2
        assert _chart_depth({}) == 0


class GeneralLedgerMainCaseTests(TestCase):
    """F09 手算案例：主案例全期间、部分范围、单日与空账套，独立参考算法逐字段核对。"""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("gl_gl_teacher")

    def setUp(self):
        self.book = main_book_with_vouchers(self.owner, "GLMAIN")

    def test_full_period_matches_independent_reference(self):
        result = read_general_ledger(self.owner, self.book.pk)
        direct, aggregate = reference_ledger(MAIN_ACCOUNTS, MAIN_OPENINGS, MAIN_VOUCHERS,
                                             date(2026, 12, 1), date(2026, 12, 31))
        assert_matches_reference(self, result, direct, aggregate)
        assert list(result) == ["book", "range", "accounts", "warnings", "closure", "counts"]
        assert result["counts"] == {"accounts": 7, "vouchers": 2, "lines": 4, "rows": 4}
        assert result["warnings"] == []
        assert result["closure"] == {
            "opening_balanced": True, "period_balanced": True, "closing_balanced": True,
            "leaf_plus_parent_openings_net": "0.00", "root_aggregate_net_sum": "0.00"}
        rows = {row["code"]: row for row in result["accounts"]}
        assert rows["1000"]["aggregate"]["closing"] == {
            "net": "240.00", "side": "debit", "debit": "240.00", "credit": "0.00"}
        assert rows["1001"]["aggregate"]["closing"]["debit"] == "140.00"
        assert rows["2000"]["aggregate"]["closing"]["debit"] == "20.00"
        assert rows["4000"]["aggregate"]["closing"]["credit"] == "260.00"

    def test_partial_range_matches_independent_reference(self):
        result = read_general_ledger(self.owner, self.book.pk, start_date="2026-12-10")
        direct, aggregate = reference_ledger(MAIN_ACCOUNTS, MAIN_OPENINGS, MAIN_VOUCHERS,
                                             date(2026, 12, 10), date(2026, 12, 31))
        assert_matches_reference(self, result, direct, aggregate)
        rows = {row["code"]: row for row in result["accounts"]}
        # 原始期初保留在 direct.opening；range_opening 吸收开始日前分录（R02）。
        assert rows["1002"]["direct"]["opening"]["net"] == "10.00"
        assert rows["1002"]["direct"]["range_opening"]["net"] == "110.00"
        assert rows["1002"]["direct"]["closing"]["net"] == "90.00"
        assert rows["1000"]["aggregate"]["range_opening"] == {
            "net": "260.00", "side": "debit", "amount": "260.00"}
        assert result["range"]["defaulted"] is True

    def test_single_day_range_matches_independent_reference(self):
        result = read_general_ledger(self.owner, self.book.pk,
                                     start_date="2026-12-20", end_date="2026-12-20")
        direct, aggregate = reference_ledger(MAIN_ACCOUNTS, MAIN_OPENINGS, MAIN_VOUCHERS,
                                             date(2026, 12, 20), date(2026, 12, 20))
        assert_matches_reference(self, result, direct, aggregate)
        assert result["range"]["defaulted"] is False

    def test_empty_book_full_contract(self):
        book = chart_case(self.owner, "GL-EMPTY-GL", [
            {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit"},
            {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
        ], [])
        result = read_general_ledger(self.owner, book.pk)
        assert [row["code"] for row in result["accounts"]] == ["1002", "4001"]
        for row in result["accounts"]:
            assert row["parent_code"] is None and row["depth"] == 0 and row["postable"] is True
            for block in (row["direct"], row["aggregate"]):
                assert block["opening"] == {"debit": "0.00", "credit": "0.00",
                                            "net": "0.00", "side": "balanced"}
                assert block["range_opening"] == {"net": "0.00", "side": "balanced",
                                                  "amount": "0.00"}
                assert block["period"] == {"debit": "0.00", "credit": "0.00"}
                assert block["closing"] == {"net": "0.00", "side": "balanced",
                                            "debit": "0.00", "credit": "0.00"}
        assert result["counts"] == {"accounts": 2, "vouchers": 0, "lines": 0, "rows": 0}
        assert result["closure"]["root_aggregate_net_sum"] == "0.00"


class HierarchyStructureTests(TestCase):
    """A 组：单根、多根、平级、三级树、父级直接期初、深度与结构防御。"""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("gl_tree_teacher")

    def test_single_root_three_levels_and_siblings(self):
        book = chart_case(self.owner, "GL-TREE", [
            {"code": "1000", "name": "资产", "kind": "asset", "normal_side": "debit"},
            {"code": "1001", "name": "流动资产", "kind": "asset", "normal_side": "debit",
             "parent_code": "1000"},
            {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit",
             "parent_code": "1001"},
            {"code": "1003", "name": "库存现金", "kind": "asset", "normal_side": "debit",
             "parent_code": "1001"},
        ], [{"account": "1000", "debit": "10.00"}, {"account": "1001", "credit": "10.00"}])
        rows = {row["code"]: row for row in read_general_ledger(self.owner, book.pk)["accounts"]}
        assert [rows[code]["depth"] for code in ("1000", "1001", "1002", "1003")] == [0, 1, 2, 2]
        assert rows["1000"]["parent_code"] is None
        assert rows["1002"]["parent_code"] == rows["1003"]["parent_code"] == "1001"
        assert [rows[code]["postable"] for code in ("1000", "1001", "1002", "1003")] == [
            False, False, True, True]

    def test_multi_root_and_parent_aggregate_zero(self):
        book = chart_case(self.owner, "GL-MR2", [
            {"code": "RA", "name": "根A", "kind": "asset", "normal_side": "debit"},
            {"code": "LA1", "name": "叶一", "kind": "asset", "normal_side": "debit",
             "parent_code": "RA"},
            {"code": "LA2", "name": "叶二", "kind": "asset", "normal_side": "debit",
             "parent_code": "RA"},
            {"code": "RB", "name": "根B", "kind": "equity", "normal_side": "credit"},
        ], [{"account": "LA1", "debit": "100.00"}, {"account": "LA2", "credit": "100.00"}])
        result = read_general_ledger(self.owner, book.pk)
        rows = {row["code"]: row for row in result["accounts"]}
        assert rows["RA"]["aggregate"]["opening"]["net"] == "0.00"
        assert rows["RA"]["aggregate"]["closing"]["net"] == "0.00"
        assert rows["LA1"]["aggregate"]["closing"]["debit"] == "100.00"
        assert rows["LA2"]["aggregate"]["closing"]["credit"] == "100.00"
        assert result["closure"]["root_aggregate_net_sum"] == "0.00"

    def test_parent_direct_opening_enters_own_aggregate_not_children(self):
        book = chart_case(self.owner, "GL-POPEN", [
            {"code": "A", "name": "根", "kind": "asset", "normal_side": "debit"},
            {"code": "P", "name": "中间", "kind": "asset", "normal_side": "debit",
             "parent_code": "A"},
            {"code": "L", "name": "末级", "kind": "asset", "normal_side": "debit",
             "parent_code": "P"},
            {"code": "R2", "name": "另一根", "kind": "equity", "normal_side": "credit"},
        ], [{"account": "P", "debit": "30.00"}, {"account": "L", "credit": "10.00"},
            {"account": "R2", "credit": "20.00"}])
        rows = {row["code"]: row for row in read_general_ledger(self.owner, book.pk)["accounts"]}
        assert rows["P"]["direct"]["opening"]["debit"] == "30.00"
        assert rows["L"]["direct"]["opening"]["debit"] == "0.00"      # 未分摊
        assert rows["L"]["aggregate"]["opening"]["net"] == "-10.00"
        assert rows["P"]["aggregate"]["opening"]["net"] == "20.00"    # 30 − 10
        assert rows["A"]["aggregate"]["opening"]["net"] == "20.00"
        assert rows["R2"]["aggregate"]["opening"]["net"] == "-20.00"

    def test_depth_64_accepted_and_65_rejected(self):
        accepted = CapacityTests.book_with_accounts(
            self.owner, "GL-D64", CapacityTests.chain_accounts(64))
        result = read_general_ledger(self.owner, accepted.pk)
        assert result["counts"]["accounts"] == 65
        assert max(row["depth"] for row in result["accounts"]) == 64
        rejected = CapacityTests.book_with_accounts(
            self.owner, "GL-D65", CapacityTests.chain_accounts(65))
        with self.assertRaises(ValidationError) as caught:
            read_general_ledger(self.owner, rejected.pk)
        _, code, params = error_of(caught.exception)
        assert code == "ledger_capacity_exceeded"
        assert params["scope"] == "depth" and params["actual"] == 65

    def test_unknown_parent_and_cycle_rejected_by_service(self):
        for name, accounts in {
            "未知父级": [{"code": "U1", "name": "孤", "kind": "asset", "normal_side": "debit",
                         "parent_code": "NOPE"}],
            "循环引用": [{"code": "X1", "name": "环一", "kind": "asset", "normal_side": "debit",
                        "parent_code": "X2"},
                        {"code": "X2", "name": "环二", "kind": "asset", "normal_side": "debit",
                         "parent_code": "X1"}],
        }.items():
            book = chart_case(self.owner, f"GL-BAD-{name}", [
                {"code": "V1", "name": "合法", "kind": "asset", "normal_side": "debit"}], [])
            snapshot = book.content_snapshot
            snapshot.accounts = accounts
            snapshot.save()
            with self.assertRaises(ValidationError) as caught:
                read_general_ledger(self.owner, book.pk)
            _, code, _ = error_of(caught.exception)
            assert code == "ledger_snapshot_damaged", name


class AmountContractTests(TestCase):
    """B 组：净额拆分、借贷分别累计、反向余额、分精度与大额。"""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("gl_amount_teacher")

    def test_child_balances_opposite_split_from_net(self):
        book = chart_case(self.owner, "GL-Z2", [
            {"code": "A", "name": "总分类资产", "kind": "asset", "normal_side": "debit"},
            {"code": "L1", "name": "末级一", "kind": "asset", "normal_side": "debit",
             "parent_code": "A"},
            {"code": "L2", "name": "末级二", "kind": "asset", "normal_side": "debit",
             "parent_code": "A"},
            {"code": "R2", "name": "另一根", "kind": "liability", "normal_side": "credit"},
        ], [{"account": "L1", "debit": "100.00"}, {"account": "L2", "credit": "40.00"},
            {"account": "R2", "credit": "60.00"}])
        result = read_general_ledger(self.owner, book.pk)
        rows = {row["code"]: row for row in result["accounts"]}
        # 汇总期初由净额 60.00 拆分，不得直接累加子级借贷拆分（100/40）。
        assert rows["A"]["aggregate"]["opening"] == {
            "debit": "60.00", "credit": "0.00", "net": "60.00", "side": "debit"}
        assert rows["A"]["aggregate"]["closing"]["debit"] == "60.00"
        assert rows["R2"]["aggregate"]["opening"]["credit"] == "60.00"
        assert result["closure"]["root_aggregate_net_sum"] == "0.00"

    def test_cent_and_large_amounts_exact(self):
        book = chart_case(self.owner, "GL-BIG", [
            {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit"},
            {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
        ], [])
        make_voucher(book, "DZ-B1", 10, [("1002", "0.01", None), ("1002", "0.02", None),
                                         ("4001", None, "0.03")])
        make_voucher(book, "DZ-B2", 20, [("1002", "999999999.99", None),
                                         ("4001", None, "999999999.99")])
        make_voucher(book, "DZ-B3", 21, [("1002", "999999999.99", None),
                                         ("4001", None, "999999999.99")])
        rows = {row["code"]: row for row in read_general_ledger(self.owner, book.pk)["accounts"]}
        assert rows["1002"]["direct"]["period"]["debit"] == "2000000000.01"
        assert rows["4001"]["direct"]["period"]["credit"] == "2000000000.01"
        assert rows["1002"]["aggregate"]["closing"]["debit"] == "2000000000.01"

    def test_every_node_identity_holds(self):
        book = main_book_with_vouchers(self.owner, "GL-ID")
        result = read_general_ledger(self.owner, book.pk, start_date="2026-12-10")
        for row in result["accounts"]:
            for block in (row["direct"], row["aggregate"]):
                assert (C(block["range_opening"]["net"]) + C(block["period"]["debit"])
                        - C(block["period"]["credit"]) == C(block["closing"]["net"])), row["code"]


class NoDoubleCountingTests(TestCase):
    """C 组：单次消费、仅祖先链变化、父级期初不分摊。"""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("gl_nodup_teacher")

    def test_leaf_change_only_affects_its_ancestors(self):
        book = main_book_with_vouchers(self.owner, "GL-NODUP")
        before = {row["code"]: row for row in read_general_ledger(self.owner, book.pk)["accounts"]}
        DynamicVoucherLine.objects.filter(voucher__book=book, voucher__number="DZ-001",
                                          account_code="1002").update(debit=Decimal("150.00"))
        DynamicVoucherLine.objects.filter(voucher__book=book, voucher__number="DZ-001",
                                          account_code="4001").update(credit=Decimal("150.00"))
        after = {row["code"]: row for row in read_general_ledger(self.owner, book.pk)["accounts"]}
        changed = {code for code in before if before[code] != after[code]}
        assert changed == {"1002", "1001", "1000", "4001", "4000"}
        assert before["2000"] == after["2000"] and before["2202"] == after["2202"]
        assert after["1000"]["aggregate"]["closing"]["debit"] == "290.00"

    def test_parent_opening_not_allocated_to_children(self):
        book = chart_case(self.owner, "GL-ALLOC", [
            {"code": "A", "name": "根", "kind": "asset", "normal_side": "debit"},
            {"code": "P", "name": "中间", "kind": "asset", "normal_side": "debit",
             "parent_code": "A"},
            {"code": "L", "name": "末级", "kind": "asset", "normal_side": "debit",
             "parent_code": "P"},
            {"code": "R2", "name": "另一根", "kind": "equity", "normal_side": "credit"},
        ], [{"account": "P", "debit": "30.00"}, {"account": "L", "credit": "10.00"},
            {"account": "R2", "credit": "20.00"}])
        rows = {row["code"]: row for row in read_general_ledger(self.owner, book.pk)["accounts"]}
        assert rows["L"]["aggregate"] == rows["L"]["direct"]

    def test_single_consumption_counts(self):
        book = main_book_with_vouchers(self.owner, "GL-COUNT")
        context, _resolved, _counts, direct, _consumed = _direct_book_state(
            self.owner, book.pk)
        aggregate, processed, depths, contributions = _calculate_aggregate_accounts(
            context, direct)
        assert processed == len(context.chart[0]) == 7
        assert contributions == {"1000": 1, "1001": 1, "2000": 1, "4000": 1}
        assert sum(contributions.values()) == 4
        assert set(aggregate) == set(context.chart[0]) and len(depths) == 7


class GeneralLedgerContractTests(TestCase):
    """D 组：字段/类型/排序/全零保留/严格序列化/SQL 与只读。"""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("gl_contract_teacher")

    def setUp(self):
        self.book = main_book_with_vouchers(self.owner, "GLC")

    def test_full_contract_types_and_deterministic_order(self):
        result = read_general_ledger(self.owner, self.book.pk)
        assert list(result["book"]) == ["id", "period"]
        assert list(result["book"]["period"]) == ["start", "end"]
        assert list(result["range"]) == ["start", "end", "defaulted"]
        expected_account_keys = ["code", "name", "kind", "kind_label", "normal_side",
                                 "normal_side_label", "parent_code", "depth", "postable",
                                 "direct", "aggregate"]
        blocks = ["opening", "range_opening", "period", "closing"]
        for row in result["accounts"]:
            assert list(row) == expected_account_keys
            assert row["kind_label"] and row["normal_side_label"]
            assert list(row["direct"]) == blocks and list(row["aggregate"]) == blocks
            assert list(row["direct"]["opening"]) == ["debit", "credit", "net", "side"]
            assert list(row["direct"]["range_opening"]) == ["net", "side", "amount"]
            assert list(row["direct"]["period"]) == ["debit", "credit"]
            assert list(row["direct"]["closing"]) == ["net", "side", "debit", "credit"]
            assert isinstance(row["depth"], int) and isinstance(row["postable"], bool)
        codes = [row["code"] for row in result["accounts"]]
        assert codes == sorted(codes)
        assert result["book"]["id"] == str(self.book.pk)
        assert result["range"]["start"] == "2026-12-01"

    def test_zero_account_rows_are_retained(self):
        book = chart_case(self.owner, "GL-ZERO", [
            {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit"},
            {"code": "6602", "name": "管理费用", "kind": "expense", "normal_side": "debit"},
            {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
        ], [{"account": "1002", "debit": "10.00"}, {"account": "4001", "credit": "10.00"}])
        rows = {row["code"]: row for row in read_general_ledger(self.owner, book.pk)["accounts"]}
        zero = rows["6602"]
        assert zero["direct"]["closing"]["net"] == "0.00"
        assert zero["aggregate"]["period"] == {"debit": "0.00", "credit": "0.00"}
        assert zero["postable"] is True

    def test_strict_serialization_rejects_non_native_types(self):
        result = read_general_ledger(self.owner, self.book.pk)
        text = strict_response_body(result).decode("utf-8")
        assert json.loads(text) == result
        with self.assertRaises(TypeError):
            strict_response_body({"value": date(2026, 12, 1)})
        with self.assertRaises(TypeError):
            strict_response_body({"value": Decimal("1.00")})

    def test_repeated_reads_are_identical(self):
        first = read_general_ledger(self.owner, self.book.pk)
        second = read_general_ledger(self.owner, self.book.pk)
        assert first == second

    def test_four_selects_and_no_writes(self):
        with CaptureQueriesContext(connection) as ctx:
            read_general_ledger(self.owner, self.book.pk)
        statements = [query["sql"].strip().upper() for query in ctx.captured_queries]
        selects = [sql for sql in statements if sql.startswith("SELECT")]
        writes = [sql for sql in statements if sql.split()[0] in ("INSERT", "UPDATE", "DELETE")]
        assert len(selects) == 4, [sql[:80] for sql in selects]
        assert writes == []


class HierarchyClosureGuardTests(TestCase):
    """E 组：层级闭合注入、单次消费、金额溢出及响应容量。"""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("gl_agg_guard_teacher")

    def setUp(self):
        self.book = main_book_with_vouchers(self.owner, "GLAG")
        self.context, self.resolved, self.counts, self.direct, _consumed = _direct_book_state(
            self.owner, self.book.pk)
        (self.aggregate, self.processed, self.depths,
         self.contributions) = _calculate_aggregate_accounts(self.context, self.direct)

    def assert_inconsistent(self, aggregate=None, processed=None, contributions=None,
                            expected=None):
        with self.assertRaises(ValidationError) as caught:
            _verify_aggregate_closure(
                self.context, self.direct,
                self.aggregate if aggregate is None else aggregate,
                self.processed if processed is None else processed,
                self.contributions if contributions is None else contributions,
                self.depths)
        field, code, params = error_of(caught.exception)
        assert (field, code) == ("book", "ledger_internal_inconsistency")
        assert params["scope"] == "aggregation"
        assert params["check"] in params["failed_checks"]
        if expected:
            assert expected in params["failed_checks"]
        return params

    def test_tampered_node_aggregate(self):
        aggregate = copy.deepcopy(self.aggregate)
        aggregate["1002"]["closing_net"] += 1
        params = self.assert_inconsistent(aggregate, expected="node_aggregate")
        assert params.get("account") == "1002"

    def test_tampered_root_period(self):
        aggregate = copy.deepcopy(self.aggregate)
        aggregate["1000"]["period_debit"] += 1
        self.assert_inconsistent(aggregate, expected="root_period_debit")

    def test_tampered_root_opening(self):
        aggregate = copy.deepcopy(self.aggregate)
        aggregate["2000"]["opening_net"] += 1
        self.assert_inconsistent(aggregate, expected="root_opening_balance")

    def test_incomplete_processing(self):
        self.assert_inconsistent(processed=self.processed - 1, expected="node_processing")

    def test_contribution_miscount(self):
        contributions = dict(self.contributions)
        contributions["1000"] = 2
        self.assert_inconsistent(contributions=contributions, expected="single_contribution")

    def test_overflow_rejected_not_truncated(self):
        direct = copy.deepcopy(self.direct)
        direct["1002"]["closing_net"] = MAX_LEDGER_CENTS + 1
        with self.assertRaises(ValidationError) as caught:
            _general_ledger_accounts(self.context, direct, self.aggregate, self.depths)
        field, code, params = error_of(caught.exception)
        assert (field, code) == ("book", "ledger_overflow")
        assert params["limit"] == MAX_LEDGER_CENTS
        assert params["actual"] == MAX_LEDGER_CENTS + 1
        assert serialize_cents(MAX_LEDGER_CENTS) == money(MAX_LEDGER_CENTS)

    def test_response_capacity_equal_accepted_and_one_byte_over_rejected(self):
        result = read_general_ledger(self.owner, self.book.pk)
        actual = len(strict_response_body(result))
        assert actual == len(strict_response_body(result))
        with patch("teaching.dynamic_ledgers.MAX_GL_RESPONSE_BYTES", actual):
            assert read_general_ledger(self.owner, self.book.pk) == result
        with patch("teaching.dynamic_ledgers.MAX_GL_RESPONSE_BYTES", actual - 1):
            with self.assertRaises(ValidationError) as caught:
                read_general_ledger(self.owner, self.book.pk)
        _, code, params = error_of(caught.exception)
        assert code == "ledger_capacity_exceeded"
        assert params["scope"] == "response"
        assert params["limit"] == actual - 1 and params["actual"] == actual
        assert params["end"] == "2026-12-31" and params["truncated"] is False
        assert params["label"] == "响应体"
        assert MAX_GL_RESPONSE_BYTES == 8 * 1024 * 1024

    def test_multibyte_names_and_json_escaping(self):
        book = chart_case(self.owner, "GL-UTF8", [
            {"code": "1002", "name": "银行\"存款\"\\测试", "kind": "asset",
             "normal_side": "debit"},
            {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
        ], [{"account": "1002", "debit": "1.00"}, {"account": "4001", "credit": "1.00"}])
        result = read_general_ledger(self.owner, book.pk)
        body = strict_response_body(result)
        text = body.decode("utf-8")
        assert "银行" in text and "\\u94f6" not in text
        assert json.loads(text) == result
        assert len(body) == len(text.encode("utf-8"))


class PermissionAndLifecycleTests(TestCase):
    """F 组：权限隔离、ready 修改、退回、重提与账套隔离。"""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("gl_life_teacher")
        cls.other = teacher("gl_life_other")
        cls.student = get_user_model().objects.create_user("gl_life_student", is_staff=True)

    def setUp(self):
        self.resource, self.source = source_case(self.owner, "GL-LIFE")
        self.book = new_book(self.owner, self.resource)
        self.debit = self.source.accounts[0]["code"]
        self.credit = self.source.accounts[1]["code"]

    def _rows(self, result):
        return {row["code"]: row for row in result["accounts"]}

    def test_permissions_cover_student_other_teacher_and_anonymous(self):
        for actor in (self.other, self.student, AnonymousUser()):
            with self.assertRaises(PermissionDenied):
                read_general_ledger(actor, self.book.pk)
        with self.assertRaises(PermissionDenied):
            read_general_ledger(self.owner, uuid4())

    def test_ready_update_reopen_and_resubmit(self):
        created = create_voucher(self.owner, self.book.pk, uuid4(),
                                 payload_for(self.source), ready=True)
        rows = self._rows(read_general_ledger(self.owner, self.book.pk))
        assert rows[self.debit]["direct"]["period"]["debit"] == "0.30"
        assert rows[self.credit]["direct"]["period"]["credit"] == "0.30"
        changed = payload_for(self.source, memo="修改后", lines=[
            {"account": self.debit, "debit": "1.00"},
            {"account": self.credit, "credit": "1.00"}])
        updated = update_voucher(self.owner, self.book.pk, created["id"],
                                 created["revision"], changed, ready=True)
        result = read_general_ledger(self.owner, self.book.pk)
        assert self._rows(result)[self.debit]["direct"]["period"]["debit"] == "1.00"
        assert result["counts"]["vouchers"] == 1
        reopened = reopen_voucher(self.owner, self.book.pk, created["id"],
                                  updated["revision"])
        result = read_general_ledger(self.owner, self.book.pk)
        assert self._rows(result)[self.debit]["direct"]["period"]["debit"] == "0.00"
        assert result["counts"]["vouchers"] == 0
        update_voucher(self.owner, self.book.pk, created["id"], reopened["revision"],
                       changed, ready=True)
        result = read_general_ledger(self.owner, self.book.pk)
        assert self._rows(result)[self.debit]["direct"]["period"]["debit"] == "1.00"
        assert result["counts"]["vouchers"] == 1

    def test_same_account_codes_are_isolated_per_book(self):
        second = new_book(self.owner, self.resource)
        create_voucher(self.owner, self.book.pk, uuid4(), payload_for(self.source), ready=True)
        first_rows = self._rows(read_general_ledger(self.owner, self.book.pk))
        second_rows = self._rows(read_general_ledger(self.owner, second.pk))
        assert first_rows[self.debit]["direct"]["period"]["debit"] == "0.30"
        assert second_rows[self.debit]["direct"]["period"]["debit"] == "0.00"


class GeneralLedgerConcurrencyTests(TransactionTestCase):
    """J 组最小并发验证：真实凭证修改与总账读取并发时不得跨版本混用。"""

    def test_concurrent_update_never_mixes_versions(self):
        owner = teacher("gl_conc_teacher")
        book = main_book_with_vouchers(owner, "GLCONC")
        voucher = DynamicVoucher.objects.get(book=book, number="DZ-001")
        snapshot = book.content_snapshot
        payload = {
            "number": "DZ-001", "date": "2026-12-05",
            "business_id": snapshot.transactions[0]["id"], "memo": "并发修改",
            "document_ids": [snapshot.source_documents[0]["id"]],
            "lines": [{"account": "1002", "debit": "150.00"},
                      {"account": "4001", "credit": "150.00"}],
        }
        barrier = Barrier(2)

        def writer():
            close_old_connections()
            try:
                actor = get_user_model().objects.get(pk=owner.pk)
                barrier.wait(timeout=10)
                update_voucher(actor, book.pk, voucher.pk, 1, payload, ready=True)
            finally:
                connection.close()

        def reader():
            close_old_connections()
            try:
                actor = get_user_model().objects.get(pk=owner.pk)
                barrier.wait(timeout=10)
                seen = []
                attempts = 0
                # 共享缓存 SQLite 在写事务期间会锁表；读取本身不重试，
                # 这里只重试“观察”动作，避免把锁等待误判为版本混用。
                while len(seen) < 20 and attempts < 500:
                    attempts += 1
                    try:
                        result = read_general_ledger(actor, book.pk)
                    except OperationalError:
                        continue
                    rows = {row["code"]: row for row in result["accounts"]}
                    debit = C(rows["1002"]["direct"]["period"]["debit"])
                    seen.append(debit)
                    assert rows["1002"]["aggregate"]["period"]["debit"] == \
                        rows["1002"]["direct"]["period"]["debit"]
                    assert result["closure"] == {
                        "opening_balanced": True, "period_balanced": True,
                        "closing_balanced": True,
                        "leaf_plus_parent_openings_net": "0.00",
                        "root_aggregate_net_sum": "0.00"}
                return seen
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            writing = pool.submit(writer)
            reading = pool.submit(reader)
            writing.result()
            seen = reading.result()
        assert seen, "并发读取未产生结果"
        assert set(seen) <= {C("100.00"), C("150.00")}, seen


class TrialBalanceMainCaseTests(TestCase):
    """F08 手算：主案例全期间/部分范围、案例 X/Y/Z、空账套。"""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("tb_main_teacher")

    def setUp(self):
        self.book = main_book_with_vouchers(self.owner, "TBMAIN")

    def test_full_period_hand_calculation(self):
        result = read_trial_balance(self.owner, self.book.pk)
        assert [row["code"] for row in result["rows"]] == [
            "1000", "1001", "1002", "2202", "4001"]
        assert result["totals"] == {
            "opening_debit": "160.00", "opening_credit": "160.00",
            "period_debit": "120.00", "period_credit": "120.00",
            "closing_debit": "260.00", "closing_credit": "260.00"}
        assert result["counts"] == {
            "total_accounts": 7, "listed_accounts": 5, "omitted_empty_accounts": 2,
            "vouchers": 2, "lines": 4}
        assert result["balance"] == {
            "opening": {"balanced": True, "difference": "0.00"},
            "period": {"balanced": True, "difference": "0.00"},
            "closing": {"balanced": True, "difference": "0.00"}}
        rows = {row["code"]: row for row in result["rows"]}
        assert rows["1002"] == {
            "code": "1002", "name": "银行存款",
            "opening_debit": "10.00", "opening_credit": "0.00",
            "period_debit": "100.00", "period_credit": "20.00",
            "closing_debit": "90.00", "closing_credit": "0.00"}
        assert rows["4001"]["closing_credit"] == "260.00"

    def test_partial_range_uses_range_opening(self):
        result = read_trial_balance(self.owner, self.book.pk, start_date="2026-12-10")
        assert result["totals"]["opening_debit"] == "260.00"
        assert result["totals"]["opening_credit"] == "260.00"
        assert result["totals"]["period_debit"] == "20.00"
        assert result["totals"]["period_credit"] == "20.00"
        rows = {row["code"]: row for row in result["rows"]}
        # 原始期初 10.00 仍在总账 direct.opening；试算平衡列是范围期初 110.00。
        assert rows["1002"]["opening_debit"] == "110.00"
        whole = read_general_ledger(self.owner, self.book.pk, start_date="2026-12-10")
        assert {row["code"]: row for row in whole["accounts"]}["1002"][
            "direct"]["opening"]["net"] == "10.00"

    def test_case_x_zero_opening_nonzero_range_opening(self):
        book = chart_case(self.owner, "TB-X", [
            {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit"},
            {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
        ], [])
        make_voucher(book, "DZ-X", 5, [("1002", "30.00", None), ("4001", None, "30.00")])
        result = read_trial_balance(self.owner, book.pk, start_date="2026-12-10")
        assert result["totals"]["opening_debit"] == "30.00"
        assert result["totals"]["period_debit"] == "0.00"
        assert result["counts"]["listed_accounts"] == 2

    def test_case_y_opening_fully_offset_before_range_is_omitted(self):
        book = chart_case(self.owner, "TB-Y", [
            {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit"},
            {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
        ], [{"account": "1002", "debit": "10.00"}, {"account": "4001", "credit": "10.00"}])
        make_voucher(book, "DZ-Y", 5, [("4001", "10.00", None), ("1002", None, "10.00")])
        result = read_trial_balance(self.owner, book.pk, start_date="2026-12-10")
        assert result["rows"] == []
        assert result["totals"] == {column: "0.00" for column in (
            "opening_debit", "opening_credit", "period_debit", "period_credit",
            "closing_debit", "closing_credit")}
        assert result["counts"]["omitted_empty_accounts"] == 2

    def test_case_z_uses_direct_balances_not_root_aggregate(self):
        book = chart_case(self.owner, "TB-Z", [
            {"code": "A", "name": "总分类资产", "kind": "asset", "normal_side": "debit"},
            {"code": "L1", "name": "末级一", "kind": "asset", "normal_side": "debit",
             "parent_code": "A"},
            {"code": "L2", "name": "末级二", "kind": "asset", "normal_side": "debit",
             "parent_code": "A"},
            {"code": "R2", "name": "另一根", "kind": "liability", "normal_side": "credit"},
        ], [{"account": "L1", "debit": "100.00"}, {"account": "L2", "credit": "40.00"},
            {"account": "R2", "credit": "60.00"}])
        result = read_trial_balance(self.owner, book.pk)
        # 直接口径借贷各 100.00；根汇总 60.00 不进试算平衡。
        assert result["totals"]["opening_debit"] == "100.00"
        assert result["totals"]["opening_credit"] == "100.00"
        assert [row["code"] for row in result["rows"]] == ["L1", "L2", "R2"]
        whole = read_general_ledger(self.owner, book.pk)
        roots = {row["code"]: row for row in whole["accounts"]}
        assert roots["A"]["aggregate"]["opening"]["debit"] == "60.00"

    def test_empty_book(self):
        book = chart_case(self.owner, "TB-EMPTY", [
            {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit"},
            {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
        ], [])
        result = read_trial_balance(self.owner, book.pk)
        assert result["rows"] == []
        assert result["totals"]["closing_debit"] == "0.00"
        assert result["counts"] == {"total_accounts": 2, "listed_accounts": 0,
                                    "omitted_empty_accounts": 2, "vouchers": 0, "lines": 0}
        assert all(block["balanced"] for block in result["balance"].values())


class TrialBalanceOmissionTests(TestCase):
    """F04 省略规则五种情形与合计不变量。"""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("tb_omit_teacher")

    def test_period_only_row_is_kept(self):
        book = chart_case(self.owner, "TB-O1", [
            {"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit"},
            {"code": "4001", "name": "实收资本", "kind": "equity", "normal_side": "credit"},
        ], [])
        make_voucher(book, "DZ-O1", 10, [("1002", "5.00", None), ("4001", None, "5.00")])
        make_voucher(book, "DZ-O2", 20, [("4001", "5.00", None), ("1002", None, "5.00")])
        result = read_trial_balance(self.owner, book.pk)
        # 期初期末均为零，但本期借贷各 5.00，必须保留。
        rows = {row["code"]: row for row in result["rows"]}
        assert set(rows) == {"1002", "4001"}
        assert rows["1002"]["opening_debit"] == rows["1002"]["closing_debit"] == "0.00"
        assert rows["1002"]["period_debit"] == rows["1002"]["period_credit"] == "5.00"

    def test_zero_parent_with_nonzero_child_is_omitted(self):
        book = chart_case(self.owner, "TB-O2", [
            {"code": "P", "name": "父级", "kind": "asset", "normal_side": "debit"},
            {"code": "L", "name": "末级", "kind": "asset", "normal_side": "debit",
             "parent_code": "P"},
            {"code": "R", "name": "另一根", "kind": "equity", "normal_side": "credit"},
        ], [{"account": "L", "debit": "80.00"}, {"account": "R", "credit": "80.00"}])
        result = read_trial_balance(self.owner, book.pk)
        # 父级按自身直接值判断，不因后代汇总非零而保留。
        assert [row["code"] for row in result["rows"]] == ["L", "R"]
        assert result["counts"] == {"total_accounts": 3, "listed_accounts": 2,
                                    "omitted_empty_accounts": 1, "vouchers": 0, "lines": 0}

    def test_parent_with_direct_opening_is_listed(self):
        book = chart_case(self.owner, "TB-O3", [
            {"code": "P", "name": "父级", "kind": "asset", "normal_side": "debit"},
            {"code": "L", "name": "末级", "kind": "asset", "normal_side": "debit",
             "parent_code": "P"},
            {"code": "R", "name": "另一根", "kind": "equity", "normal_side": "credit"},
        ], [{"account": "P", "debit": "30.00"}, {"account": "R", "credit": "30.00"}])
        result = read_trial_balance(self.owner, book.pk)
        rows = {row["code"]: row for row in result["rows"]}
        assert rows["P"]["opening_debit"] == "30.00"
        assert "L" not in rows

    def test_totals_ignore_omitted_rows(self):
        book = main_book_with_vouchers(self.owner, "TB-O4")
        result = read_trial_balance(self.owner, book.pk)
        whole = read_general_ledger(self.owner, book.pk)
        opening_debit = sum(max(row["direct"]["range_opening"]["net"] and C(
            row["direct"]["range_opening"]["net"]), 0) for row in whole["accounts"])
        assert C(result["totals"]["opening_debit"]) == opening_debit
        assert result["counts"]["listed_accounts"] + \
            result["counts"]["omitted_empty_accounts"] == result["counts"]["total_accounts"]


class TrialBalanceContractTests(TestCase):
    """F05 响应契约、排序、严格序列化、SQL 与只读。"""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("tb_contract_teacher")

    def setUp(self):
        self.book = main_book_with_vouchers(self.owner, "TBC")

    def test_top_level_and_row_contract(self):
        result = read_trial_balance(self.owner, self.book.pk)
        assert list(result) == ["book", "range", "rows", "warnings", "totals",
                                "balance", "counts"]
        assert list(result["book"]) == ["id", "period"]
        assert list(result["range"]) == ["start", "end", "defaulted"]
        assert list(result["balance"]) == ["opening", "period", "closing"]
        for block in result["balance"].values():
            assert list(block) == ["balanced", "difference"]
            assert isinstance(block["balanced"], bool)
        assert list(result["counts"]) == ["total_accounts", "listed_accounts",
                                          "omitted_empty_accounts", "vouchers", "lines"]
        assert list(result["totals"]) == ["opening_debit", "opening_credit",
                                          "period_debit", "period_credit",
                                          "closing_debit", "closing_credit"]
        expected_row = ["code", "name", "opening_debit", "opening_credit",
                        "period_debit", "period_credit", "closing_debit", "closing_credit"]
        for row in result["rows"]:
            assert list(row) == expected_row
            for column in expected_row[2:]:
                assert isinstance(row[column], str) and row[column].count(".") == 1
        codes = [row["code"] for row in result["rows"]]
        assert codes == sorted(codes)
        assert result["warnings"] == []
        assert isinstance(result["book"]["id"], str)
        assert result["range"]["start"] == "2026-12-01"

    def test_strict_serialization_and_repeatability(self):
        first = read_trial_balance(self.owner, self.book.pk)
        second = read_trial_balance(self.owner, self.book.pk)
        assert first == second
        text = strict_response_body(first).decode("utf-8")
        assert json.loads(text) == first
        with self.assertRaises(TypeError):
            strict_response_body({"value": date(2026, 12, 1)})

    def test_four_selects_and_no_writes(self):
        with CaptureQueriesContext(connection) as ctx:
            read_trial_balance(self.owner, self.book.pk)
        statements = [query["sql"].strip().upper() for query in ctx.captured_queries]
        selects = [sql for sql in statements if sql.startswith("SELECT")]
        writes = [sql for sql in statements if sql.split()[0] in ("INSERT", "UPDATE", "DELETE")]
        assert len(selects) == 4, [sql[:80] for sql in selects]
        assert writes == []

    def test_general_ledger_capacity_does_not_reject_trial_balance(self):
        whole = read_general_ledger(self.owner, self.book.pk)
        limit = len(strict_response_body(whole)) - 1
        with patch("teaching.dynamic_ledgers.MAX_GL_RESPONSE_BYTES", limit):
            with self.assertRaises(ValidationError):
                read_general_ledger(self.owner, self.book.pk)
            result = read_trial_balance(self.owner, self.book.pk)
        assert result["rows"]


class TrialBalanceBalanceTests(TestCase):
    """F06 三项平衡、逐科目恒等式与整次拒绝。"""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("tb_balance_teacher")

    def setUp(self):
        self.book = main_book_with_vouchers(self.owner, "TBB")

    def test_three_balances_and_row_identity(self):
        result = read_trial_balance(self.owner, self.book.pk, start_date="2026-12-10")
        for row in result["rows"]:
            assert (C(row["opening_debit"]) - C(row["opening_credit"])
                    + C(row["period_debit"]) - C(row["period_credit"])
                    == C(row["closing_debit"]) - C(row["closing_credit"]))
        for block in result["balance"].values():
            assert block["balanced"] is True and block["difference"] == "0.00"

    def test_tampered_per_account_breaks_whole_request(self):
        real = dynamic_ledgers._calculate_direct_accounts

        def tampered(context, resolved, vouchers):
            direct, consumed = real(context, resolved, vouchers)
            direct = copy.deepcopy(direct)
            # 等额互换两个科目的本期借方：全账套总额不变，逐科目错误。
            direct["1002"]["period_debit"], direct["2202"]["period_debit"] = (
                direct["2202"]["period_debit"], direct["1002"]["period_debit"])
            for code in ("1002", "2202"):
                direct[code]["closing_net"] = (direct[code]["range_opening_net"]
                                               + direct[code]["period_debit"]
                                               - direct[code]["period_credit"])
            return direct, consumed

        with patch("teaching.dynamic_ledgers._calculate_direct_accounts", side_effect=tampered):
            with self.assertRaises(ValidationError) as caught:
                read_trial_balance(self.owner, self.book.pk)
        _, code, params = error_of(caught.exception)
        assert code == "ledger_internal_inconsistency"
        assert params["scope"] == "direct_accounting"
        assert "source_identity" in params["failed_checks"]

    def test_total_overflow_rejected_even_when_rows_fit(self):
        book = chart_case(self.owner, "TB-OVF", [
            {"code": "A", "name": "甲", "kind": "asset", "normal_side": "debit"},
            {"code": "B", "name": "乙", "kind": "asset", "normal_side": "debit"},
            {"code": "C", "name": "丙", "kind": "equity", "normal_side": "credit"},
            {"code": "D", "name": "丁", "kind": "equity", "normal_side": "credit"},
        ], [{"account": "A", "debit": "150.00"}, {"account": "B", "debit": "150.00"},
            {"account": "C", "credit": "150.00"}, {"account": "D", "credit": "150.00"}])
        with patch("teaching.dynamic_ledgers.MAX_LEDGER_CENTS", 20000):
            with self.assertRaises(ValidationError) as caught:
                read_trial_balance(self.owner, book.pk)
        _, code, params = error_of(caught.exception)
        assert code == "ledger_overflow"
        assert params["actual"] == 30000

    def test_response_capacity_equal_and_one_byte_over(self):
        result = read_trial_balance(self.owner, self.book.pk)
        actual = len(strict_response_body(result))
        with patch("teaching.dynamic_ledgers.MAX_GL_RESPONSE_BYTES", actual):
            assert read_trial_balance(self.owner, self.book.pk) == result
        with patch("teaching.dynamic_ledgers.MAX_GL_RESPONSE_BYTES", actual - 1):
            with self.assertRaises(ValidationError) as caught:
                read_trial_balance(self.owner, self.book.pk)
        _, code, params = error_of(caught.exception)
        assert code == "ledger_capacity_exceeded"
        assert params["scope"] == "response" and params["limit"] == actual - 1
        assert params["actual"] == actual and params["truncated"] is False


class TrialBalancePermissionTests(TestCase):
    """F13 权限与生命周期最小验证。"""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("tb_perm_teacher")
        cls.other = teacher("tb_perm_other")

    def setUp(self):
        self.resource, self.source = source_case(self.owner, "TB-PERM")
        self.book = new_book(self.owner, self.resource)

    def test_permissions(self):
        for actor in (self.other, AnonymousUser()):
            with self.assertRaises(PermissionDenied):
                read_trial_balance(actor, self.book.pk)
        with self.assertRaises(PermissionDenied):
            read_trial_balance(self.owner, uuid4())

    def test_ready_reopen_resubmit_and_discard(self):
        debit = self.source.accounts[0]["code"]
        credit = self.source.accounts[1]["code"]
        created = create_voucher(self.owner, self.book.pk, uuid4(),
                                 payload_for(self.source), ready=True)
        result = read_trial_balance(self.owner, self.book.pk)
        rows = {row["code"]: row for row in result["rows"]}
        assert rows[debit]["period_debit"] == "0.30"
        reopened = reopen_voucher(self.owner, self.book.pk, created["id"],
                                  created["revision"])
        result = read_trial_balance(self.owner, self.book.pk)
        assert result["counts"]["vouchers"] == 0
        assert {row["code"]: row for row in result["rows"]}.get(
            debit, {}).get("period_debit", "0.00") == "0.00"
        update_voucher(self.owner, self.book.pk, created["id"], reopened["revision"],
                       payload_for(self.source), ready=True)
        result = read_trial_balance(self.owner, self.book.pk)
        rows = {row["code"]: row for row in result["rows"]}
        assert rows[credit]["period_credit"] == "0.30"


class SourceIdentityGuardTests(TestCase):
    """F01-C 反证：等数量、等金额下的凭证/分录身份替换必须被发现。"""

    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("tb_identity_teacher")

    def setUp(self):
        self.book = main_book_with_vouchers(self.owner, "TBID")
        self.context = load_book_context(self.owner, self.book.pk,
                                         account_cap=MAX_GL_ACCOUNTS,
                                         depth_cap=MAX_ACCOUNT_DEPTH)
        self.resolved = ledger_range(self.context.period, None, None)
        self.rows, self.counts, self.vouchers = fetch_validated_vouchers(
            self.context, self.resolved)
        self.direct, self.consumed = _calculate_direct_accounts(
            self.context, self.resolved, self.vouchers)

    def assert_identity_failure(self, vouchers, expected):
        with self.assertRaises(ValidationError) as caught:
            _verify_direct_closure(self.context, self.resolved, vouchers,
                                   self.direct, self.consumed, self.counts, self.rows)
        _, code, params = error_of(caught.exception)
        assert code == "ledger_internal_inconsistency"
        assert expected in params["failed_checks"], params["failed_checks"]

    def test_voucher_replaced_by_another_valid_voucher(self):
        vouchers = copy.deepcopy(self.vouchers)
        vouchers[0]["number"] = "DZ-REPLACED"
        self.assert_identity_failure(vouchers, "voucher_source_identity")

    def test_line_identity_replaced_with_same_count(self):
        vouchers = copy.deepcopy(self.vouchers)
        vouchers[0]["lines"][0]["id"] = uuid4()
        self.assert_identity_failure(vouchers, "line_source_identity")

    def test_same_amount_lines_swap_accounts(self):
        book = chart_case(self.owner, "TB-SWAP", [
            {"code": "A", "name": "甲", "kind": "asset", "normal_side": "debit"},
            {"code": "B", "name": "乙", "kind": "asset", "normal_side": "debit"},
            {"code": "C", "name": "丙", "kind": "equity", "normal_side": "credit"},
        ], [])
        make_voucher(book, "DZ-SW", 10, [("A", "50.00", None), ("B", "50.00", None),
                                         ("C", None, "100.00")])
        context = load_book_context(self.owner, book.pk, account_cap=MAX_GL_ACCOUNTS,
                                    depth_cap=MAX_ACCOUNT_DEPTH)
        resolved = ledger_range(context.period, None, None)
        rows, counts, vouchers = fetch_validated_vouchers(context, resolved)
        direct, consumed = _calculate_direct_accounts(context, resolved, vouchers)
        tampered = copy.deepcopy(vouchers)
        lines = tampered[0]["lines"]
        lines[0]["account_code"], lines[1]["account_code"] = (
            lines[1]["account_code"], lines[0]["account_code"])
        with self.assertRaises(ValidationError) as caught:
            _verify_direct_closure(context, resolved, tampered, direct, consumed,
                                   counts, rows)
        _, code, params = error_of(caught.exception)
        assert code == "ledger_internal_inconsistency"
        assert "line_source_identity" in params["failed_checks"]
