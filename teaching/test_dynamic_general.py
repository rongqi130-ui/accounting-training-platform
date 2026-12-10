"""3B-2B-I1 全账套共用读取层与全科目直接核算专项测试。

覆盖 D1-R1 设计与 F04/F05/F06/F08 要求：两阶段读取、科目数与深度容量、
直接核算恒等式、闭合保护、SQL 数量、输入不可变及与原明细账的同批交叉核对。
不公开 read_general_ledger / read_trial_balance（留待 I2/I3）。
"""
import copy
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from .accounting_books import initialize_book
from .attachment_test_data import PDF
from .dynamic_ledgers import (
    MAX_ACCOUNT_DEPTH, MAX_GL_ACCOUNTS, _calculate_direct_accounts,
    _chart_depth, _read_direct_balances, _verify_direct_closure,
    fetch_validated_vouchers, ledger_range, load_book_context, money,
    read_account_ledger,
)
from .models import (
    Case, CaseAssessment, CaseContent, CaseDocumentAttachment, CaseResource,
    DynamicVoucher, DynamicVoucherLine,
)
from .scoring_rules import default_rules
from .test_accounting_books import source_case, teacher
from .test_dynamic_vouchers import new_book, payload_for
from .dynamic_vouchers import create_voucher

C = lambda s: int(round(float(s) * 100))  # 元字符串 → 整数分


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

    def test_account_count_boundaries(self):
        for count, accepted in ((1999, True), (2000, True), (2001, False)):
            book = chart_case(self.owner, f"GL-N{count}", self.wide_accounts(count), [])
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
            book = chart_case(self.owner, f"GL-P{depth}", self.chain_accounts(depth), [])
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
        book = chart_case(self.owner, "GL-PRIO1", self.wide_accounts(2001), [])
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
        book = chart_case(self.owner, "GL-PRIO2", self.wide_accounts(2001), [])
        snapshot = book.content_snapshot
        snapshot.accounts = accounts
        snapshot.save()
        with self.assertRaises(ValidationError) as caught:
            _read_direct_balances(self.owner, book.pk)
        _, code, params = error_of(caught.exception)
        assert code == "ledger_capacity_exceeded" and params["scope"] == "accounts"

    def test_depth_capacity_beats_opening_damage(self):
        """深度检查（序 5）先于期初校验（序 6）。"""
        book = chart_case(self.owner, "GL-PRIO3", self.chain_accounts(65), [])
        snapshot = book.content_snapshot
        snapshot.opening_balances = [{"account": "C0000", "debit": "10.00"}]  # 不平衡期初
        snapshot.save()
        with self.assertRaises(ValidationError) as caught:
            _read_direct_balances(self.owner, book.pk)
        _, code, params = error_of(caught.exception)
        assert code == "ledger_capacity_exceeded" and params["scope"] == "depth"

    def test_new_caps_do_not_affect_account_ledger(self):
        """同一超限账套：全账套拒绝，明细账仍按原契约处理。"""
        book = chart_case(self.owner, "GL-CAPS", self.wide_accounts(2001), [])
        with self.assertRaises(ValidationError):
            _read_direct_balances(self.owner, book.pk)
        # 明细账不传容量参数：2001 科目的账套仍可读取末级科目
        result = read_account_ledger(self.owner, book.pk, "W0001")
        assert result["account"]["code"] == "W0001"
        # 深度超限账套同理
        deep = chart_case(self.owner, "GL-CAPS2", self.chain_accounts(65), [])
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
