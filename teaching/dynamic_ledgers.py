"""Bounded, consistency-checked reads and the dynamic ledger service (3B-2A-I1–I3, 3B-2B-I1/I2).

`read_ledger_source` validates the book snapshot, resolves the account and date
range, then returns every ready voucher up to the query end date from one
LEFT JOIN statement. `_calculate_account_ledger` derives opening/range-opening
balances, entries, totals and closing balance from that structure in memory,
without touching the database or mutating the source. `read_account_ledger` is
the finished service-layer entry: it adds structured warnings and the
response-size guard without a second database read. No HTTP view or route is
part of this module.

3B-2B-I1 adds the shared two-phase whole-book read (`load_book_context` phase
A, `fetch_validated_vouchers` phase B) and the pure whole-book direct
accounting (`_calculate_direct_accounts` plus the closure guard
`_verify_direct_closure`). 3B-2B-I2 adds the topological hierarchy aggregation
(`_calculate_aggregate_accounts` plus `_verify_aggregate_closure`) and the
public whole-book general ledger `read_general_ledger`, which uses the strict
serialization contract. The account-ledger public contract is unchanged; the
trial balance (`read_trial_balance`) remains I3.
"""

import collections
import dataclasses
import json
import re
from datetime import date
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import F

from .case_design import (
    ACCOUNT_CODE_PATTERN, ACCOUNT_TYPES, DIRECTIONS, MAX_ENTRY_ROWS, decimal_value, read_date,
)
from .dynamic_vouchers import ready_books
from .models import CaseContent, DynamicVoucher

# Provisional I1 limits; I3 confirms them against response size and latency.
MAX_LEDGER_VOUCHERS = 2_000
MAX_LEDGER_LINES = 20_000
MAX_LEDGER_ENTRIES = 5_000
MAX_LEDGER_RESPONSE_BYTES = 8 * 1024 * 1024
# Joined rows are one per (voucher, line) pair plus one placeholder per
# zero-line voucher, so the join can never exceed both dimensions at once.
MAX_JOIN_ROWS = MAX_LEDGER_LINES + MAX_LEDGER_VOUCHERS
# Serialization ceiling from D1-R2 §4.2: 19 integer digits of cents.
MAX_LEDGER_CENTS = 10 ** 19 - 1
# Provisional whole-book limits (3B-2B-I1, D1-R1 §14); final values are
# confirmed at the I3 performance review. They apply only to the whole-book
# path and never to the published account ledger.
MAX_GL_ACCOUNTS = 2_000
MAX_ACCOUNT_DEPTH = 64
# Provisional strict-serialization ceiling for the whole-book general ledger
# (3B-2B-I2, D1-R1 §14); I3 confirms it against real response sizes.
MAX_GL_RESPONSE_BYTES = 8 * 1024 * 1024

VOUCHER_FIELDS = ("id", "number", "date", "revision", "created_at", "memo", "business_id")
_DAY_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_CAPACITY_LABELS = {"lines": "分录行", "vouchers": "凭证", "entries": "明细行"}


def error(field, message, code, params=None):
    """Build a field-scoped ValidationError that keeps its code and params.

    A dict message alone does not carry `code`/`params` on the outer instance,
    so the inner error must be a ValidationError instance.
    """
    return ValidationError({field: ValidationError(message, code=code, params=params)})


def load_book(actor, book_id):
    """Authorize and return the teacher-owned ready book.

    `ready_books` already runs the teacher check through `owned_books`, so the
    ledger must not call `is_teacher` again: doing so would add a duplicate
    group query to every request.
    """
    book = ready_books(actor, book_id).first()
    if book is None:
        raise PermissionDenied("无法访问该动态账套。")
    return book


def load_snapshot(book):
    try:
        return book.content_snapshot
    except CaseContent.DoesNotExist as missing:
        raise error("book", "该账套缺少录入所需的内容快照。", "book_snapshot_missing") from missing


def ledger_period(snapshot):
    company = snapshot.company
    if not isinstance(company, dict):
        raise _damaged("企业资料不是对象。")
    start = read_date(company.get("period_start"))
    end = read_date(company.get("period_end"))
    if start is None or end is None or start > end:
        raise _damaged("会计期间无效或缺失。")
    return start, end


def ledger_chart(snapshot):
    """Return `(accounts_by_code, parent_codes)` after structural validation."""
    rows = snapshot.accounts
    if not isinstance(rows, list):
        raise _damaged("科目表不是列表。")
    accounts, canonical = {}, {}
    for row in rows:
        if not isinstance(row, dict):
            raise _damaged("科目行不是对象。")
        code = row.get("code")
        if not isinstance(code, str) or not re.fullmatch(ACCOUNT_CODE_PATTERN, code):
            raise _damaged(f"科目编码无效：{code!r}。")
        if code.upper() in canonical:
            raise _damaged(f"科目编码重复：{code}。")
        name, kind, side = row.get("name"), row.get("kind"), row.get("normal_side")
        if not isinstance(name, str) or not name.strip():
            raise _damaged(f"科目 {code} 缺少名称。")
        if kind not in ACCOUNT_TYPES:
            raise _damaged(f"科目 {code} 的类型无效。")
        if side not in DIRECTIONS:
            raise _damaged(f"科目 {code} 的余额方向无效。")
        canonical[code.upper()] = code
        accounts[code] = {"code": code, "name": name, "kind": kind, "normal_side": side, "parent": None}

    parents = set()
    for row in rows:
        code, parent = row["code"], row.get("parent_code")
        if parent in (None, ""):
            continue
        if not isinstance(parent, str) or not re.fullmatch(ACCOUNT_CODE_PATTERN, parent):
            raise _damaged(f"科目 {code} 的父级编码无效。")
        target = canonical.get(parent.upper())
        if target is None:
            raise _damaged(f"科目 {code} 的父级科目 {parent} 不存在。")
        if target == code:
            raise _damaged(f"科目 {code} 不能引用自身作为父级。")
        accounts[code]["parent"] = target
        parents.add(target)

    for code in accounts:
        path = []
        current = code
        while current is not None and current not in path:
            path.append(current)
            current = accounts[current]["parent"]
        if current is not None:
            raise _damaged(f"科目 {code} 的父级链形成循环。")
    return accounts, parents


def ledger_openings(snapshot, accounts):
    """Validate every opening row and return `({account: (debit, credit)}, debit_total, credit_total)`."""
    rows = snapshot.opening_balances
    if not isinstance(rows, list):
        raise _damaged("期初余额表不是列表。")
    values, seen = {}, set()
    debit_total = credit_total = 0
    for row in rows:
        if not isinstance(row, dict):
            raise _damaged("期初余额行不是对象。")
        code = row.get("account")
        if not isinstance(code, str) or code not in accounts:
            raise _damaged(f"期初余额引用了不存在的科目 {code or '（空）'}。")
        if code.upper() in seen:
            raise _damaged(f"期初余额科目重复：{code}。")
        seen.add(code.upper())
        debit = _opening_cents(row.get("debit"), code)
        credit = _opening_cents(row.get("credit"), code)
        if debit and credit:
            raise _damaged(f"科目 {code} 的期初余额须只填一方。")
        values[code] = (debit, credit)
        debit_total += debit
        credit_total += credit
    if debit_total != credit_total:
        raise _damaged("期初余额不平衡。")
    return values, debit_total, credit_total


def ledger_range(period, start_date=None, end_date=None):
    """Resolve the inclusive date range; `defaulted` means at least one side used the period."""
    period_start, period_end = period
    start = _option_date(start_date, "start_date")
    end = _option_date(end_date, "end_date")
    resolved_start = period_start if start is None else start
    resolved_end = period_end if end is None else end
    if resolved_start < period_start:
        raise error("start_date", "查询开始日期不能早于账套会计期间。", "date_out_of_period",
                    {"start_date": resolved_start.isoformat(), "period_start": period_start.isoformat()})
    if resolved_end > period_end:
        raise error("end_date", "查询结束日期不能晚于账套会计期间。", "date_out_of_period",
                    {"end_date": resolved_end.isoformat(), "period_end": period_end.isoformat()})
    if resolved_start > resolved_end:
        raise error("end_date", "查询开始日期不能晚于结束日期。", "date_range_invalid",
                    {"start_date": resolved_start.isoformat(), "end_date": resolved_end.isoformat()})
    return {"start": resolved_start, "end": resolved_end, "defaulted": start is None or end is None}


def ledger_account(chart, account_code):
    accounts, parents = chart
    if not isinstance(account_code, str) or not account_code:
        raise error("account_code", "请提供账套内的科目编码。", "account_code_invalid")
    account = accounts.get(account_code)
    if account is None:
        raise error("account_code", "该账套内不存在此科目编码。", "account_not_found")
    if account_code in parents:
        raise error("account_code", "父级科目的汇总核算将在 3B-2B 提供，请选择末级科目。",
                    "account_not_postable")
    return account


def fetch_ledger_rows(book, end_date):
    """Read header and lines in one bounded LEFT OUTER JOIN statement.

    The extra row is a sentinel: more joined rows than `MAX_JOIN_ROWS` means
    the read hit the cap and must be rejected instead of computing on a
    possibly partial voucher. Joined rows include one placeholder per
    zero-line voucher, so they are not the same as real entry lines.
    """
    rows = (
        book.vouchers
        .filter(status=DynamicVoucher.Status.READY, date__lte=end_date)
        .order_by("date", "id", "lines__position")
        .values(
            *VOUCHER_FIELDS,
            line_id=F("lines__id"),
            position=F("lines__position"),
            account_code=F("lines__account_code"),
            debit=F("lines__debit"),
            credit=F("lines__credit"),
        )[: MAX_JOIN_ROWS + 1]
    )
    return list(rows)


def check_ledger_capacity(rows, resolved_range, account_code=None):
    """Reject the whole query when any observed volume exceeds its limit.

    Counts are kept separate: joined rows include placeholder rows for
    zero-line vouchers, while `lines` only counts real `line_id` rows.
    `account_code=None` marks the whole-book path (3B-2B-I1): the per-account
    entry count and its limit do not apply and are not fabricated, so the
    `entries` key is omitted from `counts` (F01-E). The account-ledger path
    keeps its historical `counts` structure and semantics byte for byte.
    """
    lines = sum(1 for row in rows if row["line_id"] is not None)
    vouchers = len({row["id"] for row in rows})
    counts = {"rows": len(rows), "vouchers": vouchers, "lines": lines}
    entries = None
    if account_code is not None:
        entries = sum(
            1 for row in rows
            if row["line_id"] is not None and row["account_code"] == account_code
            and resolved_range["start"] <= row["date"] <= resolved_range["end"]
        )
        counts["entries"] = entries

    if len(rows) > MAX_JOIN_ROWS:
        # A truncated join cannot be used. Because MAX_JOIN_ROWS is the sum of
        # both dimensions, hitting the cap proves at least one of them is over
        # its limit: if real lines are still within their limit, the extra
        # rows must be placeholders, which only exist one per voucher.
        if lines > MAX_LEDGER_LINES:
            raise _capacity("lines", MAX_LEDGER_LINES, lines, resolved_range["end"], truncated=True)
        raise _capacity("vouchers", MAX_LEDGER_VOUCHERS, vouchers, resolved_range["end"], truncated=True)
    if lines > MAX_LEDGER_LINES:
        raise _capacity("lines", MAX_LEDGER_LINES, lines, resolved_range["end"])
    if vouchers > MAX_LEDGER_VOUCHERS:
        raise _capacity("vouchers", MAX_LEDGER_VOUCHERS, vouchers, resolved_range["end"])
    if entries is not None and entries > MAX_LEDGER_ENTRIES:
        raise _capacity("entries", MAX_LEDGER_ENTRIES, entries, resolved_range["end"])
    return counts


def group_vouchers(rows):
    """Group joined rows by voucher, keeping zero-line vouchers visible."""
    vouchers, index = [], {}
    for row in rows:
        voucher = index.get(row["id"])
        if voucher is None:
            voucher = {field: row[field] for field in VOUCHER_FIELDS}
            voucher["lines"] = []
            index[row["id"]] = voucher
            vouchers.append(voucher)
        if row["line_id"] is not None:
            voucher["lines"].append({
                "id": row["line_id"],
                "position": row["position"],
                "account_code": row["account_code"],
                "debit": row["debit"],
                "credit": row["credit"],
            })
    return vouchers


def check_vouchers(vouchers, chart, period_start):
    """Validate every included voucher end to end; convert amounts to integer cents."""
    accounts, parents = chart
    for voucher in vouchers:
        check_voucher(voucher, accounts, parents, period_start)
    return vouchers


def check_voucher(voucher, accounts, parents, period_start):
    label = voucher["number"] or "（无编号）"
    if voucher["date"] is None:
        raise _damaged_voucher(voucher, "缺少凭证日期。")
    if voucher["date"] < period_start:
        raise _damaged_voucher(voucher, "凭证日期早于账套会计期间。")
    if not voucher["number"] or not voucher["memo"] or voucher["business_id"] is None:
        raise _damaged_voucher(voucher, "表头缺少编号、摘要或经济业务。")
    lines = sorted(voucher["lines"], key=lambda row: row["position"])
    if len(lines) < 2:
        raise _damaged_voucher(voucher, "有效凭证至少需要两行分录。")
    if len(lines) > MAX_ENTRY_ROWS:
        raise _damaged_voucher(voucher, f"分录行数超过 {MAX_ENTRY_ROWS} 行上限。",
                               {"limit": MAX_ENTRY_ROWS, "actual": len(lines)})
    positions = [line["position"] for line in lines]
    if len(set(positions)) != len(positions) or min(positions) < 1:
        raise _damaged_voucher(voucher, "分录位置重复或无效。")

    debit_total = credit_total = 0
    for line in lines:
        code = line["account_code"]
        if not code or code not in accounts:
            raise _damaged_voucher(voucher, f"分录引用了未知科目 {code or '（空）'}。",
                                   {"position": line["position"]})
        if code in parents:
            raise _damaged_voucher(voucher, f"分录记入了父级科目 {code}。", {"position": line["position"]})
        debit = _line_cents(line["debit"], voucher, line)
        credit = _line_cents(line["credit"], voucher, line)
        if (debit is None) == (credit is None):
            raise _damaged_voucher(voucher, "每行必须且只能在借方或贷方填一笔正金额。",
                                   {"position": line["position"]})
        line["debit_cents"], line["credit_cents"] = debit or 0, credit or 0
        debit_total += line["debit_cents"]
        credit_total += line["credit_cents"]
    if debit_total != credit_total:
        difference = debit_total - credit_total
        raise error(
            "book",
            f"凭证 {label}（{voucher['id']}）借贷不平衡：借方 {money(debit_total)}，"
            f"贷方 {money(credit_total)}，差额 {money(difference)}。",
            "ledger_unbalanced_voucher",
            {"voucher": str(voucher["id"]), "debit": money(debit_total),
             "credit": money(credit_total), "difference": money(difference)},
        )
    voucher["lines"] = lines


def money(cents):
    sign = "-" if cents < 0 else ""
    units, remainder = divmod(abs(cents), 100)
    return f"{sign}{units}.{remainder:02d}"


@dataclasses.dataclass(frozen=True)
class BookContext:
    """One authorized whole-book read (3B-2B-I1, D1-R1 §3.3).

    Frozen only prevents rebinding the fields; the inner dicts and model
    instances stay mutable, so the accounting helpers must remain read-only
    (F01-E). This is not a database-enforced immutable snapshot.
    """

    book: object
    snapshot: object
    period: tuple
    chart: tuple
    openings: dict
    opening_totals: tuple


def _chart_depths(accounts):
    """Iterative per-account depth (root = 0); never recurses (F01-D).

    `ledger_chart` has already rejected cycles and unknown parents, so the
    parent walk terminates at a root or a memoized node. The bounded walk is
    a defensive backstop only. One pass over the chart, O(A).
    """
    depth = {}
    for code in accounts:
        path = []
        current = code
        while current is not None and current not in depth and len(path) <= len(accounts):
            path.append(current)
            current = accounts[current]["parent"]
        if current is not None and current not in depth:
            raise _damaged(f"科目 {code} 的父级链形成循环。")
        # Root depth is 0: the virtual parent of a root sits at depth −1.
        base = -1 if current is None else depth[current]
        for offset, node in enumerate(reversed(path), start=1):
            depth[node] = base + offset
    return depth


def _chart_depth(accounts):
    """Maximum iterative chart depth (root = 0); see `_chart_depths`."""
    depths = _chart_depths(accounts)
    return max(depths.values()) if depths else 0


def load_book_context(actor, book_id, *, account_cap=None, depth_cap=None):
    """Phase A of the shared whole-book read (3B-2B-I1, D1-R1 §3.1 + F01-A).

    Fixed order: authorize → snapshot → company/period → account container
    type → account count → chart validation → depth → openings. The container
    type check precedes any `len` on the raw JSON list. `account_cap` and
    `depth_cap` apply only to the whole-book services; the account-ledger
    path passes neither and keeps its historical behavior and priorities.
    Capacity errors raised here happen before user date parsing and use the
    book period end in `params.end` (F01-B).
    """
    book = load_book(actor, book_id)
    snapshot = load_snapshot(book)
    return build_context(
        book, snapshot,
        account_cap=account_cap,
        depth_cap=depth_cap,
        capacity_end=ledger_period(snapshot)[1],
    )


def build_context(book, snapshot, *, account_cap=None, depth_cap=None, capacity_end=None):
    """Build the `BookContext` from an already authorized book and snapshot.

    3B-2H-I1 (F06) extracts the body of `load_book_context` so the HTTP safety
    path can supply a snapshot it read under a storage guard instead of letting
    `load_snapshot` query the row again. The order and the raised errors are
    identical to `load_book_context`: container type → account count → chart →
    depth → openings. `capacity_end` is the date used in capacity error params;
    callers that did not need the period pass the book period end.
    """
    period = ledger_period(snapshot)
    rows = snapshot.accounts
    if not isinstance(rows, list):
        raise _damaged("科目表不是列表。")
    end = capacity_end if capacity_end is not None else period[1]
    if account_cap is not None and len(rows) > account_cap:
        raise _capacity_count("accounts", account_cap, len(rows), end, noun="科目数量")
    chart = ledger_chart(snapshot)
    if depth_cap is not None:
        depth = _chart_depth(chart[0])
        if depth > depth_cap:
            raise _capacity_count("depth", depth_cap, depth, end, noun="科目层级")
    openings, opening_debit_total, opening_credit_total = ledger_openings(snapshot, chart[0])
    return BookContext(book=book, snapshot=snapshot, period=period, chart=chart,
                       openings=openings,
                       opening_totals=(opening_debit_total, opening_credit_total))


def fetch_validated_vouchers(context, resolved_range, *, entries_account=None):
    """Phase B of the shared whole-book read (3B-2B-I1, D1-R1 §3.1).

    One bounded LEFT OUTER JOIN read (`LIMIT MAX_JOIN_ROWS + 1` sentinel)
    feeds grouping and whole-set validation. `entries_account=None` marks
    the whole-book path: the per-account entry count does not apply and is
    omitted from `counts` rather than fabricated (F01-E). No voucher is ever
    re-read per account (no N+1).
    """
    rows = fetch_ledger_rows(context.book, resolved_range["end"])
    counts = check_ledger_capacity(rows, resolved_range, entries_account)
    vouchers = check_vouchers(group_vouchers(rows), context.chart, context.period[0])
    return rows, counts, vouchers


def read_ledger_source(actor, book_id, account_code, *, start_date=None, end_date=None,
                       context=None):
    """Return the validated, bounded ledger source for one postable account.

    I1 only; the returned mapping has no balances, totals, closing amounts or
    warnings. I2 derives those from this structure without new queries.

    3B-2B-I1 refactor: phase A → date range → target account validation →
    phase B → target-account selection. The public contract (fields, types,
    amounts, ordering, date semantics, parent-opening warning, exception
    fields, codes, params, messages, capacity semantics, query count and
    read-only behavior) is unchanged.

    3B-2H-I1: `context` is an internal keyword used only by the HTTP safety
    path, which passes a `BookContext` it already built from a storage-guarded
    snapshot so the snapshot is not queried twice. When it is omitted, the
    signature, query order and every raised error are unchanged.
    """
    if context is None:
        context = load_book_context(actor, book_id)
    period_start, period_end = context.period
    resolved = ledger_range(context.period, start_date, end_date)
    account = ledger_account(context.chart, account_code)
    rows, counts, vouchers = fetch_validated_vouchers(context, resolved,
                                                      entries_account=account_code)
    openings = context.openings
    chart = context.chart
    book = context.book

    debit, credit = openings.get(account_code, (0, 0))
    parent_openings = sorted(
        (
            {"code": code, "debit_cents": values[0], "credit_cents": values[1]}
            for code, values in openings.items()
            if code in chart[1] and (values[0] or values[1])
        ),
        key=lambda row: row["code"],
    )
    return {
        "book": {"id": str(book.pk), "period": {"start": period_start, "end": period_end}},
        "account": {**{key: account[key] for key in ("code", "name", "kind", "normal_side")},
                    "postable": True},
        "range": resolved,
        "opening": {"debit_cents": debit, "credit_cents": credit},
        "parent_openings": parent_openings,
        "vouchers": [
            {
                "id": str(voucher["id"]),
                "number": voucher["number"],
                "date": voucher["date"],
                "revision": voucher["revision"],
                "created_at": voucher["created_at"],
                "memo": voucher["memo"],
                "business_id": str(voucher["business_id"]),
                "lines": [
                    {
                        "id": str(line["id"]),
                        "position": line["position"],
                        "account_code": line["account_code"],
                        "debit_cents": line["debit_cents"],
                        "credit_cents": line["credit_cents"],
                    }
                    for line in voucher["lines"]
                ],
            }
            for voucher in vouchers
        ],
        "counts": counts,
    }


def ledger_direction(cents):
    """Actual balance side: debit for positive, credit for negative, balanced for zero."""
    if cents > 0:
        return "debit"
    if cents < 0:
        return "credit"
    return "balanced"


def serialize_cents(cents):
    """Signed two-decimal text, rejecting anything above the serialization ceiling.

    The limit is defensive: capacity bounds keep first-release totals below it,
    but silently truncating a future overflow would be worse than rejecting.
    """
    if abs(cents) > MAX_LEDGER_CENTS:
        raise error(
            "book",
            f"金额 {money(cents)} 分超出序列化上限 {MAX_LEDGER_CENTS} 分。",
            "ledger_overflow",
            {"limit": MAX_LEDGER_CENTS, "actual": cents},
        )
    return money(cents)


def ledger_balance(cents):
    """Serialize integer cents into the signed/absolute balance contract."""
    return {"net": serialize_cents(cents), "side": ledger_direction(cents),
            "amount": serialize_cents(abs(cents))}


def opening_balance(debit, credit):
    """Original snapshot opening: both sides, net, actual side and absolute amount."""
    return {"debit": serialize_cents(debit), "credit": serialize_cents(credit),
            **ledger_balance(debit - credit)}


def _ledger_rows(source, account_code):
    """Target-account lines in the contract order `(date, number, created_at, id, position)`.

    The SQL order is only a truncation-stable read order; the printable order is
    decided here in Python so it does not depend on database collation.
    """
    rows = [
        (voucher, line)
        for voucher in source["vouchers"]
        for line in voucher["lines"]
        if line["account_code"] == account_code
    ]
    rows.sort(key=lambda row: (
        row[0]["date"], row[0]["number"], row[0]["created_at"], row[0]["id"], row[1]["position"],
    ))
    return rows


def _calculate_account_ledger(source):
    """Derive the I2 ledger body from a validated source, without queries or mutation.

    `range_opening_balance` adds the ready net amounts dated before the range
    start; entries keep only the target account inside the inclusive range.
    Both are computed from `source` alone, so the caller can reuse one read.
    """
    account = source["account"]
    opening = source["opening"]
    start, end = source["range"]["start"], source["range"]["end"]
    opening_net = opening["debit_cents"] - opening["credit_cents"]
    rows = _ledger_rows(source, account["code"])

    range_opening = opening_net + sum(
        line["debit_cents"] - line["credit_cents"]
        for voucher, line in rows if voucher["date"] < start
    )
    running = range_opening
    entries = []
    debit_total = credit_total = 0
    for voucher, line in rows:
        if not start <= voucher["date"] <= end:
            continue
        debit, credit = line["debit_cents"], line["credit_cents"]
        running += debit - credit
        debit_total += debit
        credit_total += credit
        entries.append({
            "voucher_id": voucher["id"],
            "voucher_number": voucher["number"],
            "voucher_date": voucher["date"].isoformat(),
            "revision": voucher["revision"],
            "position": line["position"],
            "memo": voucher["memo"],
            "debit": serialize_cents(debit) if debit else None,
            "credit": serialize_cents(credit) if credit else None,
            "balance": ledger_balance(running),
        })

    return {
        "book": {
            "id": source["book"]["id"],
            "period": {"start": source["book"]["period"]["start"].isoformat(),
                       "end": source["book"]["period"]["end"].isoformat()},
        },
        "account": {
            "code": account["code"],
            "name": account["name"],
            "kind": account["kind"],
            "kind_label": ACCOUNT_TYPES[account["kind"]],
            "normal_side": account["normal_side"],
            "normal_side_label": DIRECTIONS[account["normal_side"]],
            "postable": True,
        },
        "range": {"start": start.isoformat(), "end": end.isoformat(),
                  "defaulted": source["range"]["defaulted"]},
        "opening_balance": opening_balance(opening["debit_cents"], opening["credit_cents"]),
        "range_opening_balance": ledger_balance(range_opening),
        "entries": entries,
        "totals": {
            "debit": serialize_cents(debit_total),
            "credit": serialize_cents(credit_total),
            "entry_count": len(entries),
        },
        "closing_balance": ledger_balance(running),
    }


def _read_ledger_balances(actor, book_id, account_code, *, start_date=None, end_date=None):
    """I2-era internal entry retained for its tests: read plus calculation, no warnings.

    The public service is `read_account_ledger`; this helper is not exposed and
    must not be used by new callers.
    """
    source = read_ledger_source(actor, book_id, account_code,
                                start_date=start_date, end_date=end_date)
    return _calculate_account_ledger(source)


def ledger_warnings(source):
    """Structured diagnostics for parent-only openings; never changes the numbers.

    Parent openings are validated separately from leaf openings and are not
    allocated, so any parent row with a non-zero side is reported once. The
    accounts are ordered by code point and every amount goes through the same
    serialization ceiling as the ledger body.
    """
    openings = source["parent_openings"]
    if not openings:
        return []
    accounts = []
    debit_total = credit_total = 0
    for row in sorted(openings, key=lambda item: item["code"]):
        debit, credit = row["debit_cents"], row["credit_cents"]
        accounts.append({
            "code": row["code"],
            "debit": serialize_cents(debit),
            "credit": serialize_cents(credit),
            "net": serialize_cents(debit - credit),
            "side": ledger_direction(debit - credit),
        })
        debit_total += debit
        credit_total += credit
    return [{
        "code": "parent_opening_balance_unallocated",
        "accounts": accounts,
        "total": {"debit": serialize_cents(debit_total),
                  "credit": serialize_cents(credit_total)},
        "message": "父级科目期初余额未计入末级明细账；汇总核算将在 3B-2B 提供。",
    }]


def ledger_response_body(result):
    """Serialize with the project's payload convention: UTF-8, non-ASCII kept literal."""
    return json.dumps(result, default=str, ensure_ascii=False).encode("utf-8")


def check_response_size(result, end_date):
    """Reject the assembled response when its real serialized size exceeds the limit."""
    actual = len(ledger_response_body(result))
    if actual > MAX_LEDGER_RESPONSE_BYTES:
        params = {
            "scope": "response", "limit": MAX_LEDGER_RESPONSE_BYTES, "actual": actual,
            "end": end_date.isoformat(), "truncated": False, "label": "响应体",
        }
        raise error(
            "book",
            f"响应体 {actual} 字节超过上限 {MAX_LEDGER_RESPONSE_BYTES} 字节"
            f"（end={end_date.isoformat()}）。",
            "ledger_capacity_exceeded",
            params,
        )
    return actual


def read_account_ledger(actor, book_id, account_code, *, start_date=None, end_date=None):
    """Return the complete dynamic account ledger for one postable leaf account.

    One authorized read feeds the pure calculation, the warnings and the
    response-size check; nothing below the first call touches the database.
    The result is JSON-ready and contains no model, UUID, date or Decimal value.
    """
    source = read_ledger_source(actor, book_id, account_code,
                                start_date=start_date, end_date=end_date)
    result = _calculate_account_ledger(source)
    result["warnings"] = ledger_warnings(source)
    check_response_size(result, source["range"]["end"])
    return result


def _capacity_count(scope, limit, actual, end_date, *, noun):
    """Structured whole-book capacity error (3B-2B-I1, D1-R1 §13.3).

    Same code and params shape as `_capacity`; the message fits count-type
    scopes. `params.end` is the book period end because these checks run
    before user date parsing (F01-B).
    """
    params = {
        "scope": scope, "limit": limit, "actual": actual,
        "end": end_date.isoformat(), "truncated": False, "label": noun,
    }
    return error(
        "book",
        f"{noun} {actual} 超过上限 {limit}（end={end_date.isoformat()}）。",
        "ledger_capacity_exceeded",
        params,
    )


def _calculate_direct_accounts(context, resolved_range, vouchers):
    """Pure whole-book direct accounting (3B-2B-I1, D1-R1 §4 + F05).

    One pass over the validated lines accumulates integer cents per account;
    accounts are never re-scanned per voucher. No queries, no floats, no
    writes, no mutation of `context` or `vouchers`. Every chart account
    appears in the result, including accounts without openings or activity.
    Parent accounts never carry voucher lines (`check_voucher` rejects them),
    so their period amounts are structurally zero and their direct openings
    are preserved verbatim — never allocated to descendants.
    """
    accounts, _parents = context.chart
    start, end = resolved_range["start"], resolved_range["end"]
    direct = {}
    for code in accounts:
        debit, credit = context.openings.get(code, (0, 0))
        direct[code] = {
            "opening_debit": debit,
            "opening_credit": credit,
            "opening_net": debit - credit,
            "pre_start_net": 0,
            "period_debit": 0,
            "period_credit": 0,
        }
    consumed = 0
    for voucher in vouchers:
        for line in voucher["lines"]:
            consumed += 1
            entry = direct[line["account_code"]]
            debit, credit = line["debit_cents"], line["credit_cents"]
            if voucher["date"] < start:
                entry["pre_start_net"] += debit - credit
            else:
                # Query end already bounds every included voucher date.
                entry["period_debit"] += debit
                entry["period_credit"] += credit
    result = {}
    for code, entry in direct.items():
        range_opening = entry["opening_net"] + entry["pre_start_net"]
        closing = range_opening + entry["period_debit"] - entry["period_credit"]
        result[code] = {
            **entry,
            "range_opening_net": range_opening,
            "closing_net": closing,
            "side": ledger_direction(closing),
            "closing_debit": closing if closing > 0 else 0,
            "closing_credit": -closing if closing < 0 else 0,
        }
    return result, consumed


def _raw_cents(value):
    """Raw JOIN amount as integer cents; a non-amount becomes an opaque token."""
    if value is None:
        return 0
    cents = _cents(value)
    return cents if cents is not None else f"invalid:{value!r}"


def _verify_direct_closure(context, resolved_range, vouchers, direct, consumed, counts=None,
                           rows=None):
    """Twelve internal closure checks for direct accounting (D1-R1 §11.2 + F06/F01-A).

    Integer cents throughout; error params carry raw cent integers so
    formatting cannot mask a real closure failure. Checks 10–11 re-aggregate
    independently from the source voucher lines — the accumulated result is
    never used as its own verification. F01-A extends that second pass to
    every account's five base quantities (original opening debit/credit,
    pre-start net, period debit/credit), so total-only agreement cannot hide
    exchanged, omitted, duplicated or misassigned amounts. The opening
    component is re-parsed from the raw snapshot rows rather than from
    `context.openings`, and the voucher list must reconcile with the
    JOIN-derived counts, so a misassigned opening or a whole voucher that was
    dropped or counted twice cannot agree with its own second pass. When the
    raw JOIN rows are supplied, the grouped vouchers are also compared back to
    them by identity (header, line id, position, account, amount), so an equal
    count and equal total cannot hide a swapped voucher or a re-pointed line.
    Whole-book root aggregation and its closure belong to I2 and are
    deliberately absent.
    """
    accounts, parents = context.chart
    start = resolved_range["start"]
    failures = []

    def fail(check, **detail):
        failures.append({"check": check, **detail})

    # 12. consumption completeness: every line counted once, every account present.
    total_lines = sum(len(voucher["lines"]) for voucher in vouchers)
    if consumed != total_lines:
        fail("consumption", expected=total_lines, actual=consumed,
             difference=total_lines - consumed)
    if set(direct) != set(accounts):
        fail("account_coverage", expected=len(accounts), actual=len(direct))
    # F01-A. The voucher list must reconcile with the JOIN-derived counts and
    # carry no repeated identity: otherwise a whole voucher dropped from or
    # duplicated inside `vouchers` would also be dropped or duplicated by the
    # second pass, and `consumed == total_lines` would still hold.
    if counts is not None:
        if len(vouchers) != counts["vouchers"]:
            fail("voucher_count", expected=counts["vouchers"], actual=len(vouchers),
                 difference=len(vouchers) - counts["vouchers"])
        if total_lines != counts["lines"]:
            fail("line_count", expected=counts["lines"], actual=total_lines,
                 difference=total_lines - counts["lines"])
    distinct_vouchers = len({voucher["id"] for voucher in vouchers})
    if distinct_vouchers != len(vouchers):
        fail("voucher_identity", expected=distinct_vouchers, actual=len(vouchers),
             difference=len(vouchers) - distinct_vouchers)
    # F01-C. Grouped vouchers must still be the same objects the JOIN returned:
    # equal counts and equal totals cannot detect a voucher replaced by another
    # valid voucher, a line id re-pointed, or two same-amount lines exchanging
    # accounts. Compare the raw rows back to the grouped structure by identity.
    if rows is not None:
        raw_headers = {(row["id"], row["number"], row["date"], row["revision"])
                       for row in rows}
        grouped_headers = {(voucher["id"], voucher["number"], voucher["date"],
                            voucher["revision"]) for voucher in vouchers}
        if raw_headers != grouped_headers:
            fail("voucher_source_identity", expected=len(raw_headers),
                 actual=len(grouped_headers),
                 difference=len(grouped_headers) - len(raw_headers))
        raw_lines = {
            (row["id"], row["line_id"], row["position"], row["account_code"],
             _raw_cents(row["debit"]), _raw_cents(row["credit"]))
            for row in rows if row["line_id"] is not None
        }
        grouped_lines = {
            (voucher["id"], line["id"], line["position"], line["account_code"],
             line["debit_cents"], line["credit_cents"])
            for voucher in vouchers for line in voucher["lines"]
        }
        if raw_lines != grouped_lines:
            fail("line_source_identity", expected=len(raw_lines),
                 actual=len(grouped_lines),
                 difference=len(grouped_lines) - len(raw_lines))

    sums = {"opening_debit": 0, "opening_credit": 0, "range_opening_debit": 0,
            "range_opening_credit": 0, "period_debit": 0, "period_credit": 0,
            "closing_debit": 0, "closing_credit": 0, "leaf_closing_net": 0,
            "parent_opening_net": 0}
    # 10–11 + F01-A. Independent per-account recomputation from the snapshot
    # openings and the source lines (second pass). Account identity, not only
    # whole-book totals: exchanged amounts, a whole voucher omitted or counted
    # twice, a same-amount line booked to the wrong account, a missed
    # pre-start entry and a misassigned original opening all stay invisible to
    # total-only checks, so every account's five base quantities are compared.
    # The opening component is re-parsed from the raw rows: comparing against
    # `context.openings` alone would let two accounts swapped with equal
    # totals agree with themselves. `ledger_openings` already validated the
    # list in phase A, so this re-parse raises no new damage error in practice.
    raw_openings = {}
    for row in context.snapshot.opening_balances:
        code = row["account"]
        raw_openings[code] = (_opening_cents(row.get("debit"), code),
                              _opening_cents(row.get("credit"), code))
    indep = {}
    for code in accounts:
        debit, credit = raw_openings.get(code, (0, 0))
        indep[code] = {"opening_debit": debit, "opening_credit": credit,
                       "pre_start_net": 0, "period_debit": 0, "period_credit": 0}
    for voucher in vouchers:
        for line in voucher["lines"]:
            account = indep.get(line["account_code"])
            if account is None:
                fail("source_account_unknown", account=line["account_code"])
                continue
            debit, credit = line["debit_cents"], line["credit_cents"]
            if voucher["date"] < start:
                account["pre_start_net"] += debit - credit
            else:
                account["period_debit"] += debit
                account["period_credit"] += credit
    indep_sums = {
        "pre_start_net": sum(entry["pre_start_net"] for entry in indep.values()),
        "in_range_debit": sum(entry["period_debit"] for entry in indep.values()),
        "in_range_credit": sum(entry["period_credit"] for entry in indep.values()),
    }

    for code in accounts:
        entry = direct.get(code)
        if entry is None:
            continue
        # 1. opening debit − credit == opening net.
        if entry["opening_debit"] - entry["opening_credit"] != entry["opening_net"]:
            fail("opening_net_identity", account=code,
                 expected=entry["opening_net"],
                 actual=entry["opening_debit"] - entry["opening_credit"])
        # 2. opening net + pre-start net == range-opening net.
        if entry["opening_net"] + entry["pre_start_net"] != entry["range_opening_net"]:
            fail("range_opening_identity", account=code,
                 expected=entry["range_opening_net"],
                 actual=entry["opening_net"] + entry["pre_start_net"])
        # 3. range-opening + period debit − credit == closing net.
        if (entry["range_opening_net"] + entry["period_debit"] - entry["period_credit"]
                != entry["closing_net"]):
            fail("closing_identity", account=code, expected=entry["closing_net"],
                 actual=(entry["range_opening_net"] + entry["period_debit"]
                         - entry["period_credit"]))
        # 4. side and split agree with the closing net.
        net = entry["closing_net"]
        expected_side = "debit" if net > 0 else ("credit" if net < 0 else "balanced")
        if (entry["side"] != expected_side
                or entry["closing_debit"] != max(net, 0)
                or entry["closing_credit"] != max(-net, 0)):
            fail("closing_split_identity", account=code, expected=expected_side,
                 actual=entry["side"])
        sums["opening_debit"] += entry["opening_debit"]
        sums["opening_credit"] += entry["opening_credit"]
        ro = entry["range_opening_net"]
        sums["range_opening_debit"] += ro if ro > 0 else 0
        sums["range_opening_credit"] += -ro if ro < 0 else 0
        sums["period_debit"] += entry["period_debit"]
        sums["period_credit"] += entry["period_credit"]
        sums["closing_debit"] += entry["closing_debit"]
        sums["closing_credit"] += entry["closing_credit"]
        if code in parents:
            sums["parent_opening_net"] += entry["opening_net"]
        else:
            sums["leaf_closing_net"] += entry["closing_net"]

    # F01-A. Per-account comparison against the independent recomputation.
    for code in accounts:
        entry = direct.get(code)
        if entry is None:
            continue
        expected = indep[code]
        for field in ("opening_debit", "opening_credit"):
            if entry[field] != expected[field]:
                fail("opening_source", account=code, field=field,
                     expected=expected[field], actual=entry[field],
                     difference=entry[field] - expected[field])
        for field in ("pre_start_net", "period_debit", "period_credit"):
            if entry[field] != expected[field]:
                fail("source_identity", account=code, field=field,
                     expected=expected[field], actual=entry[field],
                     difference=entry[field] - expected[field])

    # 5–8. whole-book debit/credit balance on each basis.
    for check, debit_key, credit_key in (
        ("opening_balance", "opening_debit", "opening_credit"),
        ("range_opening_balance", "range_opening_debit", "range_opening_credit"),
        ("period_balance", "period_debit", "period_credit"),
        ("closing_balance", "closing_debit", "closing_credit"),
    ):
        if sums[debit_key] != sums[credit_key]:
            fail(check, expected=sums[debit_key], actual=sums[credit_key],
                 difference=sums[debit_key] - sums[credit_key])
    # 9. leaf closing nets + parent direct opening nets == 0.
    if sums["leaf_closing_net"] + sums["parent_opening_net"] != 0:
        fail("leaf_parent_closure", expected=0,
             actual=sums["leaf_closing_net"] + sums["parent_opening_net"],
             difference=sums["leaf_closing_net"] + sums["parent_opening_net"])
    # 10. direct period amounts equal the independent source aggregation.
    if sums["period_debit"] != indep_sums["in_range_debit"]:
        fail("period_debit_independent", expected=indep_sums["in_range_debit"],
             actual=sums["period_debit"],
             difference=sums["period_debit"] - indep_sums["in_range_debit"])
    if sums["period_credit"] != indep_sums["in_range_credit"]:
        fail("period_credit_independent", expected=indep_sums["in_range_credit"],
             actual=sums["period_credit"],
             difference=sums["period_credit"] - indep_sums["in_range_credit"])
    # 11. pre-start amounts equal the independent source aggregation.
    pre_total = sum(entry["pre_start_net"] for entry in direct.values())
    if pre_total != indep_sums["pre_start_net"]:
        fail("pre_start_independent", expected=indep_sums["pre_start_net"],
             actual=pre_total, difference=pre_total - indep_sums["pre_start_net"])

    if failures:
        first = failures[0]
        params = {
            "scope": "direct_accounting",
            "check": first["check"],
            "failed_checks": [item["check"] for item in failures],
        }
        for key in ("account", "expected", "actual", "difference"):
            if key in first:
                params[key] = first[key]
        raise error(
            "book",
            f"全账套直接核算内部闭合检查失败：{first['check']}。",
            "ledger_internal_inconsistency",
            params,
        )


def _direct_book_state(actor, book_id, *, start_date=None, end_date=None, context=None):
    """One authorized whole-book read through the direct-accounting guard (F01-B).

    Phase A (with the provisional caps) → date range → phase B → pure direct
    accounting → closure guard. The single `BookContext` is returned with the
    validated amounts so I2 aggregation reads the chart, attributes, depth and
    direct values from the same authorized read instead of querying the
    snapshot again. No serialization happens here; values stay integer cents.

    3B-2H-I1: `context` lets the HTTP safety path supply a `BookContext` built
    from a storage-guarded snapshot, so authorization, the snapshot query and
    the credential JOIN each run exactly once. Omitting it changes nothing.
    """
    if context is None:
        context = load_book_context(actor, book_id,
                                    account_cap=MAX_GL_ACCOUNTS,
                                    depth_cap=MAX_ACCOUNT_DEPTH)
    resolved = ledger_range(context.period, start_date, end_date)
    rows, counts, vouchers = fetch_validated_vouchers(context, resolved)
    direct, consumed = _calculate_direct_accounts(context, resolved, vouchers)
    _verify_direct_closure(context, resolved, vouchers, direct, consumed, counts, rows)
    return context, resolved, counts, direct, consumed


def ledger_from_context(kind, context, *, account_code=None, start_date=None,
                        end_date=None):
    """Internal entry point that renders one ledger from a prepared context.

    3B-2H-I1 (F06): the HTTP safety path authorizes once, reads the snapshot
    under a storage guard, builds the `BookContext` and then calls this to reuse
    the published accounting, aggregation, closure and response assembly. The
    three public services keep their own signatures and are not re-implemented;
    this function only reorders the same helpers around a context the caller
    already owns.

    `kind` is `"account"`, `"general"` or `"trial"`. The returned mapping is
    exactly what the matching public service returns, without the response-size
    check, which the caller applies to the bytes it will actually send.
    """
    if kind == "account":
        source = read_ledger_source(context.book.created_by_id, context.book.pk,
                                    account_code, start_date=start_date,
                                    end_date=end_date, context=context)
        result = _calculate_account_ledger(source)
        result["warnings"] = ledger_warnings(source)
        return result
    state = _direct_book_state(context.book.created_by_id, context.book.pk,
                               start_date=start_date, end_date=end_date,
                               context=context)
    _state_context, resolved, counts, direct, _consumed = state
    if kind == "general":
        return _general_ledger_result(_state_context, resolved, counts, direct)
    if kind == "trial":
        return _trial_balance_result(_state_context, resolved, counts, direct)
    raise ValueError(f"未知账簿类型：{kind!r}")


def _read_direct_balances(actor, book_id, *, start_date=None, end_date=None):
    """Internal whole-book direct-accounting entry (3B-2B-I1).

    Thin projection of `_direct_book_state`; the public services are
    `read_general_ledger` (I2) and the I3 trial balance.
    """
    context, resolved, counts, direct, _consumed = _direct_book_state(
        actor, book_id, start_date=start_date, end_date=end_date)
    return {
        "book": {"id": str(context.book.pk),
                 "period": {"start": context.period[0], "end": context.period[1]}},
        "range": resolved,
        "counts": counts,
        "direct": direct,
    }


_AGGREGATE_FIELDS = ("opening_net", "range_opening_net", "period_debit",
                     "period_credit", "closing_net")


def _calculate_aggregate_accounts(context, direct):
    """Topological hierarchy aggregation (3B-2B-I2, D1-R1 §5.2 + F02/F03).

    Iterative only: children index → child counts (indeg) → depth → queue of
    childless nodes. A node finishes when it leaves the queue; it then adds
    its five accumulated quantities to its direct parent exactly once and
    decrements that parent's remaining count. Roots end up holding their
    subtree totals. No Python recursion on any depth; sibling order never
    affects the result; response ordering is a separate deterministic sort.

    Five base quantities stay integer cents and are accumulated separately:
    original opening net, range-opening net, period debit, period credit and
    closing net. A parent's own direct opening joins its own accumulator and
    is never allocated to descendants; closing nets are split into debit and
    credit only after accumulation. Returns `(aggregate, processed, depths,
    contributions)` so the closure guard can prove single consumption.
    """
    accounts, _parents = context.chart
    children = {code: [] for code in accounts}
    for code, account in accounts.items():
        parent = account["parent"]
        if parent is not None:
            children[parent].append(code)
    depths = _chart_depths(accounts)
    aggregate = {
        code: {field: direct[code][field] for field in _AGGREGATE_FIELDS}
        for code in accounts
    }
    indeg = {code: len(kids) for code, kids in children.items()}
    contributions = {}
    queue = collections.deque(code for code in accounts if indeg[code] == 0)
    processed = 0
    while queue:
        code = queue.popleft()
        processed += 1
        parent = accounts[code]["parent"]
        if parent is None:
            continue
        target, source = aggregate[parent], aggregate[code]
        for field in _AGGREGATE_FIELDS:
            target[field] += source[field]
        contributions[parent] = contributions.get(parent, 0) + 1
        indeg[parent] -= 1
        if indeg[parent] == 0:
            queue.append(parent)
    return aggregate, processed, depths, contributions


def _verify_aggregate_closure(context, direct, aggregate, processed, contributions, depths):
    """Twelve hierarchy closure checks (3B-2B-I2, D1-R1 §11.2 + F04).

    Integer cents, raw ints in params. Check 1 recomputes every node from its
    own direct values plus its direct children's aggregates; checks 2–3 verify
    the per-node identity and the split/direction; 4–5 prove every node was
    processed and every non-root contributed exactly once; 6–11 close the
    roots against the direct totals; 12 requires leaf closing nets plus parent
    direct opening nets to be zero. Nothing is adjusted to make a check pass.
    Returns the verified closure summary used by the response.
    """
    accounts, parents = context.chart
    children = {code: [] for code in accounts}
    roots = []
    for code, account in accounts.items():
        parent = account["parent"]
        if parent is None:
            roots.append(code)
        else:
            children[parent].append(code)
    failures = []

    def fail(check, **detail):
        failures.append({"check": check, **detail})

    # 1. aggregate == own direct + every direct child's aggregate.
    for code in sorted(accounts, key=lambda item: depths[item], reverse=True):
        expected = {field: direct[code][field] for field in _AGGREGATE_FIELDS}
        for child in children[code]:
            for field in _AGGREGATE_FIELDS:
                expected[field] += aggregate[child][field]
        actual = aggregate[code]
        for field in _AGGREGATE_FIELDS:
            if actual[field] != expected[field]:
                fail("node_aggregate", account=code, field=field,
                     expected=expected[field], actual=actual[field],
                     difference=actual[field] - expected[field])
    # 2–3. per-node identity and actual direction of every split.
    for code in accounts:
        node = aggregate[code]
        if (node["range_opening_net"] + node["period_debit"] - node["period_credit"]
                != node["closing_net"]):
            fail("node_identity", account=code,
                 expected=(node["range_opening_net"] + node["period_debit"]
                           - node["period_credit"]),
                 actual=node["closing_net"],
                 difference=(node["range_opening_net"] + node["period_debit"]
                             - node["period_credit"] - node["closing_net"]))
        for field in ("opening_net", "range_opening_net", "closing_net"):
            net = node[field]
            debit, credit = max(net, 0), max(-net, 0)
            if debit - credit != net or debit < 0 or credit < 0 or (debit and credit):
                fail("node_split", account=code, field=field, expected=net,
                     actual=debit - credit, difference=debit - credit - net)
    # 4–5. all nodes processed; every non-root contributes exactly once.
    if processed != len(accounts):
        fail("node_processing", expected=len(accounts), actual=processed,
             difference=processed - len(accounts))
    for parent, kids in children.items():
        if contributions.get(parent, 0) != len(kids):
            fail("single_contribution", account=parent, expected=len(kids),
                 actual=contributions.get(parent, 0),
                 difference=contributions.get(parent, 0) - len(kids))
    non_roots = len(accounts) - len(roots)
    if sum(contributions.values()) != non_roots:
        fail("contribution_total", expected=non_roots,
             actual=sum(contributions.values()),
             difference=sum(contributions.values()) - non_roots)
    # 6–11. root closure against the direct totals.
    root_opening = sum(aggregate[code]["opening_net"] for code in roots)
    root_range = sum(aggregate[code]["range_opening_net"] for code in roots)
    root_closing = sum(aggregate[code]["closing_net"] for code in roots)
    direct_opening = sum(direct[code]["opening_net"] for code in accounts)
    direct_range = sum(direct[code]["range_opening_net"] for code in accounts)
    direct_closing = sum(direct[code]["closing_net"] for code in accounts)
    for check, value in (("root_opening_balance", root_opening),
                         ("root_range_opening_balance", root_range),
                         ("root_closing_balance", root_closing)):
        if value != 0:
            fail(check, expected=0, actual=value, difference=value)
    root_period_debit = sum(aggregate[code]["period_debit"] for code in roots)
    root_period_credit = sum(aggregate[code]["period_credit"] for code in roots)
    total_period_debit = sum(direct[code]["period_debit"] for code in accounts)
    total_period_credit = sum(direct[code]["period_credit"] for code in accounts)
    if root_period_debit != total_period_debit:
        fail("root_period_debit", expected=total_period_debit, actual=root_period_debit,
             difference=root_period_debit - total_period_debit)
    if root_period_credit != total_period_credit:
        fail("root_period_credit", expected=total_period_credit, actual=root_period_credit,
             difference=root_period_credit - total_period_credit)
    if (root_opening, root_range, root_closing) != (direct_opening, direct_range, direct_closing):
        fail("root_net_equivalence",
             expected=(direct_opening, direct_range, direct_closing),
             actual=(root_opening, root_range, root_closing))
    # 12. leaf closing nets + parent direct opening nets == 0.
    leaf_closing = sum(aggregate[code]["closing_net"] for code in accounts
                       if code not in parents)
    parent_openings = sum(direct[code]["opening_net"] for code in accounts
                          if code in parents)
    leaf_parent = leaf_closing + parent_openings
    if leaf_parent != 0:
        fail("leaf_parent_openings", expected=0, actual=leaf_parent, difference=leaf_parent)

    opening_debit = sum(max(direct[code]["range_opening_net"], 0) for code in accounts)
    opening_credit = sum(max(-direct[code]["range_opening_net"], 0) for code in accounts)
    closing_debit = sum(direct[code]["closing_debit"] for code in accounts)
    closing_credit = sum(direct[code]["closing_credit"] for code in accounts)
    closure = {
        "opening_balanced": opening_debit == opening_credit,
        "period_balanced": total_period_debit == total_period_credit,
        "closing_balanced": closing_debit == closing_credit,
        "leaf_plus_parent_openings_net": leaf_parent,
        "root_aggregate_net_sum": root_closing,
    }
    for check, difference in (
        ("opening_balanced", opening_debit - opening_credit),
        ("period_balanced", total_period_debit - total_period_credit),
        ("closing_balanced", closing_debit - closing_credit),
    ):
        if not closure[check]:
            fail(check, expected=0, actual=difference, difference=difference)

    if failures:
        first = failures[0]
        params = {
            "scope": "aggregation",
            "check": first["check"],
            "failed_checks": [item["check"] for item in failures],
        }
        for key in ("account", "field", "expected", "actual", "difference"):
            if key in first:
                params[key] = first[key]
        raise error(
            "book",
            f"总账层级汇总内部闭合检查失败：{first['check']}。",
            "ledger_internal_inconsistency",
            params,
        )
    return closure


def _opening_block(debit, credit):
    """Opening side: original split (direct) or accumulated net split (aggregate)."""
    net = debit - credit
    return {"debit": serialize_cents(debit), "credit": serialize_cents(credit),
            "net": serialize_cents(net), "side": ledger_direction(net)}


def _period_block(debit, credit):
    return {"debit": serialize_cents(debit), "credit": serialize_cents(credit)}


def _closing_block(net):
    return {"net": serialize_cents(net), "side": ledger_direction(net),
            "debit": serialize_cents(max(net, 0)), "credit": serialize_cents(max(-net, 0))}


def _direct_block(entry):
    return {
        "opening": _opening_block(entry["opening_debit"], entry["opening_credit"]),
        "range_opening": ledger_balance(entry["range_opening_net"]),
        "period": _period_block(entry["period_debit"], entry["period_credit"]),
        "closing": _closing_block(entry["closing_net"]),
    }


def _aggregate_block(entry):
    opening = entry["opening_net"]
    return {
        "opening": _opening_block(max(opening, 0), max(-opening, 0)),
        "range_opening": ledger_balance(entry["range_opening_net"]),
        "period": _period_block(entry["period_debit"], entry["period_credit"]),
        "closing": _closing_block(entry["closing_net"]),
    }


def _general_ledger_accounts(context, direct, aggregate, depths):
    """Every chart account in code-point order with direct and aggregate blocks."""
    accounts, parents = context.chart
    rows = []
    for code in sorted(accounts):
        account = accounts[code]
        rows.append({
            "code": code,
            "name": account["name"],
            "kind": account["kind"],
            "kind_label": ACCOUNT_TYPES[account["kind"]],
            "normal_side": account["normal_side"],
            "normal_side_label": DIRECTIONS[account["normal_side"]],
            "parent_code": account["parent"],
            "depth": depths[code],
            "postable": code not in parents,
            "direct": _direct_block(direct[code]),
            "aggregate": _aggregate_block(aggregate[code]),
        })
    return rows


def strict_response_body(result):
    """Strict JSON-native serialization for the whole-book services (R05).

    No `default=str`: every value must already be a JSON-native type, so an
    accidental date, UUID or Decimal fails loudly instead of being coerced.
    """
    return json.dumps(result, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def _check_gl_response_size(result, end_date):
    """Reject the assembled general ledger when its strict UTF-8 size exceeds the limit."""
    actual = len(strict_response_body(result))
    if actual > MAX_GL_RESPONSE_BYTES:
        params = {
            "scope": "response", "limit": MAX_GL_RESPONSE_BYTES, "actual": actual,
            "end": end_date.isoformat(), "truncated": False, "label": "响应体",
        }
        raise error(
            "book",
            f"响应体 {actual} 字节超过上限 {MAX_GL_RESPONSE_BYTES} 字节"
            f"（end={end_date.isoformat()}）。",
            "ledger_capacity_exceeded",
            params,
        )
    return actual


def read_general_ledger(actor, book_id, *, start_date=None, end_date=None):
    """Return the complete whole-book general ledger (3B-2B-I2, D1-R1 §6).

    Fixed order: one authorized whole-book read → direct accounting → direct
    closure → topological aggregation → hierarchy closure → response assembly
    → strict serialization and response-size check. Four business SELECTs on
    the success path; calculation, aggregation, closure, assembly and
    serialization add none. Amounts are two-decimal strings, dates and ids are
    strings, `warnings` is `[]`, and every chart account appears.
    """
    context, resolved, counts, direct, _consumed = _direct_book_state(
        actor, book_id, start_date=start_date, end_date=end_date)
    result = _general_ledger_result(context, resolved, counts, direct)
    _check_gl_response_size(result, resolved["end"])
    return result


def _general_ledger_result(context, resolved, counts, direct):
    """Assemble the general-ledger response body; no queries, no size check.

    3B-2H-I1 (F06) splits assembly from the response ceiling so the HTTP safety
    path can reuse both without re-deriving the accounting.
    """
    aggregate, processed, depths, contributions = _calculate_aggregate_accounts(context, direct)
    closure = _verify_aggregate_closure(context, direct, aggregate, processed,
                                        contributions, depths)
    return {
        "book": {
            "id": str(context.book.pk),
            "period": {"start": context.period[0].isoformat(),
                       "end": context.period[1].isoformat()},
        },
        "range": {"start": resolved["start"].isoformat(),
                  "end": resolved["end"].isoformat(),
                  "defaulted": resolved["defaulted"]},
        "accounts": _general_ledger_accounts(context, direct, aggregate, depths),
        "warnings": [],
        "closure": {
            "opening_balanced": closure["opening_balanced"],
            "period_balanced": closure["period_balanced"],
            "closing_balanced": closure["closing_balanced"],
            "leaf_plus_parent_openings_net":
                serialize_cents(closure["leaf_plus_parent_openings_net"]),
            "root_aggregate_net_sum": serialize_cents(closure["root_aggregate_net_sum"]),
        },
        "counts": {"accounts": len(context.chart[0]), "vouchers": counts["vouchers"],
                   "lines": counts["lines"], "rows": counts["rows"]},
    }


_TRIAL_BALANCE_COLUMNS = ("opening_debit", "opening_credit", "period_debit",
                          "period_credit", "closing_debit", "closing_credit")


def _trial_balance_cells(entry):
    """Six display amounts for one account, all from the range-start balance.

    `opening_*` is the query range opening (D1-R1 R02), never the original
    book opening, which stays in the general ledger's `direct.opening`. The
    actual balance side is derived from the net, never from `normal_side`.
    """
    opening = entry["range_opening_net"]
    closing = entry["closing_net"]
    return {
        "opening_debit": max(opening, 0),
        "opening_credit": max(-opening, 0),
        "period_debit": entry["period_debit"],
        "period_credit": entry["period_credit"],
        "closing_debit": max(closing, 0),
        "closing_credit": max(-closing, 0),
    }


def _trial_balance_rows(context, direct):
    """Listed rows, six column totals and the omission rule (D1-R1 §7.3 + F04).

    Totals accumulate every chart account before the omission test, so an
    omitted all-zero row can never change a total. A parent is judged on its
    own direct values only: a non-zero descendant aggregate does not keep a
    zero parent in the table.
    """
    accounts = context.chart[0]
    rows = []
    totals = {column: 0 for column in _TRIAL_BALANCE_COLUMNS}
    for code in sorted(accounts):
        cells = _trial_balance_cells(direct[code])
        for column in _TRIAL_BALANCE_COLUMNS:
            totals[column] += cells[column]
        if not any(cells.values()):
            continue
        row = {"code": code, "name": accounts[code]["name"]}
        row.update({column: serialize_cents(cells[column])
                    for column in _TRIAL_BALANCE_COLUMNS})
        rows.append(row)
    return rows, totals


def _trial_balance_balance(totals):
    """Three independent balance blocks; `difference` is debit minus credit."""
    blocks = {}
    for name, debit_key, credit_key in (
        ("opening", "opening_debit", "opening_credit"),
        ("period", "period_debit", "period_credit"),
        ("closing", "closing_debit", "closing_credit"),
    ):
        difference = totals[debit_key] - totals[credit_key]
        blocks[name] = {"balanced": difference == 0,
                        "difference": serialize_cents(difference)}
    return blocks


def _check_tb_response_size(result, end_date):
    """Reject the assembled trial balance when its strict UTF-8 size exceeds the limit."""
    actual = len(strict_response_body(result))
    if actual > MAX_GL_RESPONSE_BYTES:
        params = {
            "scope": "response", "limit": MAX_GL_RESPONSE_BYTES, "actual": actual,
            "end": end_date.isoformat(), "truncated": False, "label": "响应体",
        }
        raise error(
            "book",
            f"响应体 {actual} 字节超过上限 {MAX_GL_RESPONSE_BYTES} 字节"
            f"（end={end_date.isoformat()}）。",
            "ledger_capacity_exceeded",
            params,
        )
    return actual


def read_trial_balance(actor, book_id, *, start_date=None, end_date=None):
    """Return the complete whole-book trial balance (3B-2B-I3, D1-R1 §7).

    Same authorized read as the general ledger: one `_direct_book_state` call
    yields context, range, counts, direct values and the consumed line count,
    so the six columns are built from integer cents without re-reading the
    snapshot, without calling the public general ledger and without parsing
    its amount strings. Aggregation and hierarchy closure run in memory on the
    same source and direct values, which supplies the root closure check; the
    public general-ledger response is never assembled, so its response ceiling
    cannot reject a trial balance that fits its own.
    """
    context, resolved, counts, direct, _consumed = _direct_book_state(
        actor, book_id, start_date=start_date, end_date=end_date)
    result = _trial_balance_result(context, resolved, counts, direct)
    _check_tb_response_size(result, resolved["end"])
    return result


def _trial_balance_result(context, resolved, counts, direct):
    """Assemble the trial-balance response body; no queries, no size check.

    3B-2H-I1 (F06) splits assembly from the response ceiling, mirroring
    `_general_ledger_result`.
    """
    aggregate, processed, depths, contributions = _calculate_aggregate_accounts(context, direct)
    _verify_aggregate_closure(context, direct, aggregate, processed, contributions, depths)
    rows, totals = _trial_balance_rows(context, direct)
    total_accounts = len(context.chart[0])
    return {
        "book": {
            "id": str(context.book.pk),
            "period": {"start": context.period[0].isoformat(),
                       "end": context.period[1].isoformat()},
        },
        "range": {"start": resolved["start"].isoformat(),
                  "end": resolved["end"].isoformat(),
                  "defaulted": resolved["defaulted"]},
        "rows": rows,
        "warnings": [],
        "totals": {column: serialize_cents(totals[column])
                   for column in _TRIAL_BALANCE_COLUMNS},
        "balance": _trial_balance_balance(totals),
        "counts": {"total_accounts": total_accounts,
                   "listed_accounts": len(rows),
                   "omitted_empty_accounts": total_accounts - len(rows),
                   "vouchers": counts["vouchers"], "lines": counts["lines"]},
    }


def _damaged(reason):
    return error("book", f"账套内容快照损坏：{reason}", "ledger_snapshot_damaged", {"reason": reason})


def _damaged_voucher(voucher, reason, params=None):
    label = voucher["number"] or "（无编号）"
    details = {"voucher": str(voucher["id"]), "reason": reason}
    if params:
        details.update(params)
    return error("book", f"凭证 {label}（{voucher['id']}）数据损坏：{reason}",
                 "ledger_damaged_voucher", details)


def _capacity(scope, limit, actual, end_date, *, truncated=False):
    params = {
        "scope": scope, "limit": limit, "actual": actual, "end": end_date.isoformat(),
        "truncated": truncated, "label": _CAPACITY_LABELS[scope],
    }
    prefix = "至少 " if truncated else ""
    return error(
        "book",
        f"本次查询涉及 {prefix}%(actual)s 条%(label)s，超过上限 %(limit)s 条（end=%(end)s）。",
        "ledger_capacity_exceeded",
        params,
    )


def _option_date(value, field):
    if value is None or value == "":
        return None
    if type(value) is date:
        return value
    if isinstance(value, str) and _DAY_PATTERN.fullmatch(value):
        parsed = read_date(value)
        if parsed is not None:
            return parsed
    raise error(field, "请提供 YYYY-MM-DD 格式的日期。", "date_invalid", {"field": field})


def _cents(value):
    """Exact integer cents, or None when the value is not a finite 2-decimal amount."""
    if not isinstance(value, Decimal) or not value.is_finite():
        return None
    scaled = value.scaleb(2)
    if scaled != scaled.to_integral_value():
        return None
    return int(scaled)


def _opening_cents(value, code):
    amount = decimal_value(value)
    if amount is None:
        raise _damaged(f"科目 {code} 的期初金额格式无效。")
    cents = _cents(amount)
    if cents is None or cents < 0:
        raise _damaged(f"科目 {code} 的期初金额精度无效。")
    return cents


def _line_cents(value, voucher, line):
    if value is None:
        return None
    cents = _cents(value)
    if cents is None or cents <= 0:
        raise _damaged_voucher(voucher, "分录金额不是有效的正两位小数。",
                               {"position": line["position"]})
    return cents


def load_report_state(actor, book_id):
    """Return the K0 report foundation state from one consistent read."""
    from .reports.state import read_report_state

    return read_report_state(actor, book_id)
