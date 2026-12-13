"""Resolve K0 mapping scopes and report structural integrity problems."""

from collections import defaultdict
from dataclasses import dataclass

from .template import RECLASS_SIDES, REPORT_ITEMS

PROFIT_LOSS_KINDS = frozenset({"income", "expense"})


@dataclass(frozen=True)
class MappingScope:
    item: str
    root: str
    accounts: tuple[str, ...]
    mode: str
    rule_index: int


@dataclass(frozen=True)
class MappingIssue:
    reason: str
    account: str
    items: tuple[str, ...] = ()
    roots: tuple[str, ...] = ()
    descendants: tuple[str, ...] = ()
    own_opening_cents: int = 0


@dataclass(frozen=True)
class MappingPlan:
    scopes: tuple[MappingScope, ...]
    covered_accounts: frozenset[str]
    issues: tuple[MappingIssue, ...]


def _hierarchy(accounts):
    descendants = defaultdict(set)
    for code in accounts:
        current = accounts[code]["parent"]
        while current is not None:
            descendants[current].add(code)
            current = accounts[current]["parent"]
    return descendants


def _rule_roots(rule, accounts, canonical, descendants):
    roots = {canonical[code.upper()] for code in rule["accounts"] if code.upper() in canonical}
    if rule.get("kind") == "profit_loss":
        profit_loss = {code for code, row in accounts.items() if row["kind"] in PROFIT_LOSS_KINDS}
        nested = set().union(*(descendants[code] for code in profit_loss))
        roots.update(profit_loss - nested)
    if detail := rule.get("descendant"):
        parent = canonical.get(detail["parent"].upper())
        roots.update(code for code in descendants[parent] if accounts[code]["name"] == detail["name"])
    return roots


def _same_reclass(first, second, rules):
    left, right = rules[first.rule_index], rules[second.rule_index]
    return (first.root == second.root and left["reclass"] is not None
            and left["reclass"] == right["reclass"]
            and {left["condition"], right["condition"]} == set(RECLASS_SIDES))


def resolve_mapping(template, report, accounts, direct, *, required_accounts=()):
    """Resolve report-wide coverage without computing any report amounts.

    Account rows are the validated B1 chart. Required accounts are the caller's
    non-zero inputs for the requested report and column. Subitems are checked
    against their parent coverage and never contribute to report totals.
    """
    items = set(REPORT_ITEMS[report])
    rules = template.mappings
    subsets = template.options["exceptions"]["income_statement_subsets"]
    descendants = _hierarchy(accounts)
    canonical = {code.upper(): code for code in accounts}
    scopes, issues = [], []
    coverage = defaultdict(list)
    subset_scopes = []

    def issue(reason, account, matched=()):
        issues.append(MappingIssue(
            reason, account, tuple(sorted({scope.item for scope in matched})),
            tuple(sorted({scope.root for scope in matched})),
            tuple(sorted(descendants[account])), direct[account]["opening_net"],
        ))

    for index, rule in enumerate(rules):
        item = rule["item"]
        if item not in items:
            continue
        if contra := rule["contra"]:
            base = canonical.get(contra["base"].upper())
            offset = canonical.get(contra["offset"].upper())
            if offset is not None and offset in descendants[base]:
                issues.append(MappingIssue("contra_is_descendant", offset, (item,), (base, offset),
                                           tuple(sorted(descendants[base])), direct[offset]["opening_net"]))
        roots = _rule_roots(rule, accounts, canonical, descendants)
        for root in sorted(roots):
            subtree = descendants[root]
            mode = "aggregate" if subtree and rule["aggregate"] else "direct"
            codes = tuple(sorted({root} | (subtree if mode == "aggregate" else set())))
            scope = MappingScope(item, root, codes, mode, index)
            scopes.append(scope)
            if rule.get("kind") and accounts[root]["kind"] in PROFIT_LOSS_KINDS:
                for code in codes:
                    if accounts[code]["kind"] not in PROFIT_LOSS_KINDS:
                        issue("mixed_account_kind_scope", code, (scope,))
            if subtree and mode == "direct":
                issue("parent_direct_omits_descendants", root, (scope,))
            if item in subsets:
                subset_scopes.append(scope)
                continue
            for code in codes:
                coverage[code].append(scope)

    for code, matched in sorted(coverage.items()):
        if len(matched) > 1 and not (len(matched) == 2 and _same_reclass(*matched, rules)):
            issue("overlapping_scopes", code, matched)
    for scope in subset_scopes:
        expected = subsets[scope.item]
        parent_scopes = tuple(coverage.get(scope.root, ()))
        if scope.mode != "direct" or not any(s.item == expected and s.root != scope.root for s in parent_scopes):
            issue("subset_outside_parent", scope.root, (scope, *parent_scopes))
    if len(subset_scopes) > 1:
        for scope in subset_scopes:
            issue("ambiguous_subset", scope.root, subset_scopes)

    for code in sorted(set(required_accounts) - coverage.keys()):
        descendant_scopes = tuple(scope for child in descendants[code] for scope in coverage.get(child, ()))
        reason = "parent_own_balance_omitted" if descendant_scopes else "account_unmapped"
        issue(reason, code, descendant_scopes)

    return MappingPlan(tuple(scopes), frozenset(coverage), tuple(issues))
