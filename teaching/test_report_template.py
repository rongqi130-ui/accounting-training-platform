import json
from copy import deepcopy

from django.test import SimpleTestCase

from .reports.mapping import resolve_mapping
from .reports.template import ReportTemplateError, TEMPLATE_PATH, load_template, parse_template


def chart(*rows):
    return {code: {"code": code, "parent": parent, "kind": kind, "name": name}
            for code, parent, kind, name in rows}


def balances(accounts, **opening):
    return {code: {"opening_net": opening.get(code, 0)} for code in accounts}


class ReportTemplateTests(SimpleTestCase):
    def setUp(self):
        self.data = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
        self.template = load_template()

    def rule(self, item):
        return next(rule for rule in self.data["mappings"] if rule["item"] == item)

    def test_canonical_template_sizes_order_and_formula_references(self):
        self.assertEqual([len(items) for items in self.template.items.values()], [28, 14])
        self.assertEqual([self.template.items[k][-1]["id"] for k in self.template.items],
                         ["BS_TOTAL_LIABILITIES_AND_EQUITY", "IS_NET_PROFIT"])
        by_report = [sum(rule["id"].startswith(f"F-{kind}") for rule in self.template.calculations)
                     for kind in ("BS", "IS")]
        self.assertEqual(by_report, [8, 3])
        is_operating_profit = self.template.calculations[8]
        self.assertEqual([(term["item"], term["sign"]) for term in is_operating_profit["terms"]], [
            ("IS_OPERATING_REVENUE", 1), ("IS_OPERATING_COST", -1),
            ("IS_TAXES_AND_SURCHARGES", -1), ("IS_SELLING_EXPENSES", -1), ("IS_ADMIN_EXPENSES", -1),
            ("IS_FINANCE_EXPENSES", -1), ("IS_ASSET_IMPAIRMENT_LOSS", 1),
        ])
        self.assertNotIn("IS_INTEREST_EXPENSE",
                         {term["item"] for formula in self.template.calculations for term in formula["terms"]})

    def test_template_is_read_only_and_digest_is_key_order_independent(self):
        self.assertEqual(parse_template(dict(reversed(list(self.data.items())))).digest, self.template.digest)
        with self.assertRaises(TypeError):
            self.template.mappings[0]["sign"] = -1
        self.data["meta"]["effective_from"] = "2026-12-14"
        self.assertNotEqual(parse_template(self.data).digest, self.template.digest)

    def test_rejects_invalid_order_totals_formula_range_and_missing_scope(self):
        variants = []
        data = deepcopy(self.data)
        data["items"]["balance_sheet"][1] = data["items"]["balance_sheet"][0]
        variants.append(data)
        data = deepcopy(self.data)
        data["mappings"][0]["item"] = "BS_TOTAL_CURRENT_ASSETS"
        variants.append(data)
        data = deepcopy(self.data)
        data["calculations"][0]["terms"][0]["item"] = "BS_TOTAL_ASSETS"
        variants.append(data)
        data = deepcopy(self.data)
        del data["mappings"][0]["aggregate"]
        variants.append(data)
        data = deepcopy(self.data)
        data["mappings"][0]["accounts"] = []
        variants.append(data)
        for variant in variants:
            with self.subTest(variant=variants.index(variant)), self.assertRaises(ReportTemplateError):
                parse_template(variant)

    def test_reclass_branch_must_cover_same_roots(self):
        self.rule("BS_ACCOUNTS_PAYABLE")["accounts"].remove("1123")
        with self.assertRaisesMessage(ReportTemplateError, "借贷范围不一致"):
            parse_template(self.data)

    def test_parent_aggregate_counts_self_and_all_descendants_once(self):
        accounts = chart(("1002", None, "asset", "银行存款"),
                         ("1002.01", "1002", "asset", "分户"),
                         ("1002.02", "1002.01", "asset", "明细"))
        plan = resolve_mapping(self.template, "balance_sheet", accounts, balances(accounts, **{"1002": 100}),
                               required_accounts=accounts)
        self.assertEqual(plan.issues, ())
        self.assertEqual(plan.covered_accounts, accounts.keys())
        self.assertEqual([(s.root, s.mode, s.accounts) for s in plan.scopes], [
            ("1002", "aggregate", ("1002", "1002.01", "1002.02")),
        ])

    def test_rejects_hierarchy_overlap_across_projects_even_without_amounts(self):
        accounts = chart(("1002", None, "asset", "银行存款"), ("1121", "1002", "asset", "应收票据"))
        plan = resolve_mapping(self.template, "balance_sheet", accounts, balances(accounts))
        self.assertEqual(len(plan.issues), 1)
        problem = plan.issues[0]
        self.assertEqual(problem.reason, "overlapping_scopes")
        self.assertEqual(problem.items, ("BS_CASH", "BS_NOTES_RECEIVABLE"))
        self.assertEqual(problem.roots, ("1002", "1121"))

    def test_rejects_hierarchy_overlap_inside_a_project(self):
        accounts = chart(("1001", None, "asset", "现金"), ("1002", "1001", "asset", "银行存款"))
        plan = resolve_mapping(self.template, "balance_sheet", accounts, balances(accounts))
        self.assertEqual(plan.issues[0].reason, "overlapping_scopes")
        self.assertEqual(plan.issues[0].items, ("BS_CASH",))

    def test_rejects_direct_only_parent_and_omitted_parent_own_balance(self):
        accounts = chart(("1002", "1099", "asset", "银行存款"),
                         ("1099", None, "asset", "流动资产"), ("1002.01", "1002", "asset", "分户"))
        self.rule("BS_CASH")["aggregate"] = False
        plan = resolve_mapping(parse_template(self.data), "balance_sheet", accounts,
                               balances(accounts, **{"1099": 45}), required_accounts=accounts)
        self.assertEqual({issue.reason for issue in plan.issues}, {
            "parent_direct_omits_descendants", "parent_own_balance_omitted", "account_unmapped",
        })
        omitted = next(issue for issue in plan.issues if issue.account == "1099")
        self.assertEqual(omitted.own_opening_cents, 45)
        self.assertEqual(omitted.descendants, ("1002", "1002.01"))

    def test_complementary_reclass_and_interest_subset_are_valid(self):
        accounts = chart(("1122", None, "asset", "应收"), ("1122.01", "1122", "asset", "客户"),
                         ("6603", None, "expense", "财务费用"),
                         ("6603.01", "6603", "expense", "利息费用"))
        bs = resolve_mapping(self.template, "balance_sheet", accounts, balances(accounts))
        self.assertEqual(bs.issues, ())
        self.assertEqual({scope.item for scope in bs.scopes if scope.root == "1122"},
                         {"BS_ACCOUNTS_RECEIVABLE", "BS_ADVANCES_FROM_CUSTOMERS"})
        self.assertEqual({s.root for s in bs.scopes if s.item == "BS_UNDISTRIBUTED_PROFIT"}, {"6603"})
        income = resolve_mapping(self.template, "income_statement", accounts, balances(accounts))
        self.assertEqual(income.issues, ())
        self.assertEqual(income.covered_accounts, {"6603", "6603.01"})

    def test_missing_profit_loss_mapping_does_not_block_independent_bs_coverage(self):
        accounts = chart(("6999", None, "income", "其他损益"))
        direct = balances(accounts)
        bs = resolve_mapping(self.template, "balance_sheet", accounts, direct, required_accounts=accounts)
        income = resolve_mapping(self.template, "income_statement", accounts, direct, required_accounts=accounts)
        self.assertEqual(bs.issues, ())
        self.assertEqual([(issue.reason, issue.account) for issue in income.issues],
                         [("account_unmapped", "6999")])

    def test_contra_must_not_be_a_descendant(self):
        accounts = chart(("1601", None, "asset", "固定资产"), ("1601.01", "1601", "asset", "原值"),
                         ("1602", "1601.01", "asset", "累计折旧"))
        plan = resolve_mapping(self.template, "balance_sheet", accounts, balances(accounts))
        self.assertIn("contra_is_descendant", {issue.reason for issue in plan.issues})

    def test_unallocated_non_profit_loss_child_is_a_scope_conflict(self):
        accounts = chart(("6001", None, "income", "主营业务收入"),
                         ("1999", "6001", "asset", "范围冲突"))
        plan = resolve_mapping(self.template, "balance_sheet", accounts, balances(accounts))
        self.assertEqual([(issue.reason, issue.account) for issue in plan.issues],
                         [("mixed_account_kind_scope", "1999")])
