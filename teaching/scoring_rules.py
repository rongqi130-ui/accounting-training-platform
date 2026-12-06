from decimal import Decimal, ROUND_DOWN, localcontext

from .case_design import decimal_text, decimal_value

CENT = Decimal("0.01")
HUNDRED = Decimal("100.00")
CRITERIA = {
    "account": "会计科目",
    "direction": "借贷方向",
    "amount": "金额准确性",
}
DEFAULT_WEIGHTS = {"account": "30.00", "direction": "30.00", "amount": "40.00"}
PARTIAL_MODES = {"proportional": "按匹配比例给分", "complete": "整笔正确才给分"}


def number(value):
    if value is None or isinstance(value, str) and not decimal_text(value):
        return None
    return decimal_value(value)


def score_scope(content):
    if content.version_id is not None:
        return {"version": content.version_id}
    if content.book_id is not None:
        return {"book": str(content.book_id)}
    return {"draft": content.draft_id}


def bind_rules(content, rules):
    return {**rules, "scope": score_scope(content)}


def equal_maxima(total, count):
    if total is None:
        return [None] * count
    if not count:
        return []
    with localcontext() as context:
        context.prec = 40
        cents, remainder = divmod(int(total / CENT), count)
        return [format(CENT * (cents + (i < remainder)), ".2f") for i in range(count)]


def default_rules(content):
    return bind_rules(content, {
        "total": "100.00",
        "weights": DEFAULT_WEIGHTS.copy(),
        "partial": "proportional",
        "businesses": {
            row["id"]: {"maximum": maximum, "weights": None, "partial": None}
            for row, maximum in zip(content.transactions, equal_maxima(HUNDRED, len(content.transactions)), strict=True)
        },
    })


def sync_business_rules(content, saved, transactions, copies):
    rules = saved if isinstance(saved, dict) and saved else default_rules(content)
    previous = rules.get("businesses")
    previous = previous if isinstance(previous, dict) else {}
    rows = {}
    for business in transactions:
        key = business["id"]
        row = previous.get(key)
        if not isinstance(row, dict):
            source = previous.get(copies.get(key))
            source = source if isinstance(source, dict) else {}
            row = {"maximum": None, "weights": source.get("weights"), "partial": source.get("partial")}
        rows[key] = row
    return {**rules, "businesses": rows}


def weight_values(weights):
    if not isinstance(weights, dict) or set(weights) != set(CRITERIA):
        return None
    values = {key: number(weights[key]) for key in CRITERIA}
    if any(value is None or value > HUNDRED for value in values.values()):
        return None
    return values


def scoring_issues(content, rules):
    issues = []
    if not isinstance(rules, dict):
        return [("total", "评分配置缺失或格式无效。")]
    if rules.get("scope") != score_scope(content):
        issues.append(("total", "评分配置与当前案例草稿或版本不一致。"))
    total = number(rules.get("total"))
    if not total:
        issues.append(("total", "案例总分须大于零，最多两位小数。"))
    weights = weight_values(rules.get("weights"))
    if not weights or sum(weights.values()) != HUNDRED:
        issues.append(("weights", "全局评分权重须为 0 至 100 的有效百分比，合计必须为 100%。"))
    if rules.get("partial") not in tuple(PARTIAL_MODES):
        issues.append(("partial", "请选择有效的默认部分给分规则。"))
    businesses = {business["id"]: business["number"] for business in content.transactions}
    if len(businesses) != len(content.transactions):
        issues.append(("total", "案例包含重复的业务标识，请核对业务数据。"))
    if not businesses:
        issues.append(("total", "至少添加一笔经济业务后才能使用评分配置。"))
    rows = rules.get("businesses")
    if not isinstance(rows, dict):
        rows = {}
    if rows.keys() - businesses.keys():
        issues.append(("total", "配置含已删除的业务，请保存当前列表后重新核对。"))
    maxima = []
    for key, label in businesses.items():
        row = rows.get(key)
        if not isinstance(row, dict):
            issues.append((key, f"{label} 缺少业务评分配置。"))
            continue
        maximum = number(row.get("maximum"))
        if row.get("maximum") is None:
            issues.append((key, f"{label} 的业务满分待分配。"))
        elif not maximum:
            issues.append((key, f"{label} 的业务满分须大于零，最多两位小数。"))
        else:
            maxima.append(maximum)
        if row.get("weights") is not None:
            values = weight_values(row["weights"])
            if not values or sum(values.values()) != HUNDRED:
                issues.append((key, f"{label} 的独立权重合计必须为 100%。"))
        if row.get("partial") is not None and row["partial"] not in tuple(PARTIAL_MODES):
            issues.append((key, f"{label} 的部分给分规则无效。"))
    if total and businesses and sum(maxima) != total:
        issues.append(("total", f"业务满分合计为 {sum(maxima):.2f}，必须等于案例总分 {total:.2f}。"))
    return issues


def criterion_maxima(maximum, weights):
    """Divide one business's cents by largest remainder, with ties in CRITERIA order."""
    with localcontext() as context:
        context.prec = 40
        exact = {key: maximum * weights[key] / HUNDRED for key in CRITERIA}
        amounts = {key: value.quantize(CENT, rounding=ROUND_DOWN) for key, value in exact.items()}
        cents_left = int((maximum - sum(amounts.values())) / CENT)
        by_remainder = sorted(CRITERIA, key=lambda key: exact[key] - amounts[key], reverse=True)
        for key in by_remainder[:cents_left]:
            amounts[key] += CENT
        return amounts
