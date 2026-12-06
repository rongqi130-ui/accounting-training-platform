from collections import defaultdict
from decimal import Decimal, localcontext

from .case_design import (
    DIRECTIONS, MAX_CASE_ENTRY_ROWS, MAX_ENTRY_ROWS, decimal_value, entry_capacity_message, entry_row_count,
)
from .models import CaseAssessment, CaseContent
from .scoring_rules import CENT, CRITERIA, criterion_maxima, number, scoring_issues, weight_values

ZERO = Decimal("0.00")


class InvalidScoringInput(ValueError):
    """The configuration, reference answers or submission scope cannot be scored."""

    def __init__(self, issues):
        self.issues = issues
        super().__init__(" ".join(issues))


def bucket_name(bucket, accounts):
    code, side = bucket
    return f"{code} {accounts[code]}（{DIRECTIONS[side]}）"


def describe_book(buckets, accounts):
    return " · ".join(f"{bucket_name(key, accounts)} {buckets[key]:.2f} 元" for key in sorted(buckets)) or "未作答"


def read_book(answer, accounts, *, reference=False):
    """Reduce valid rows to account-and-direction totals, without netting opposite sides."""
    totals = defaultdict(lambda: ZERO)
    problems = []
    entered = []
    if not isinstance(answer, dict) or not isinstance(answer.get("entries", []), list):
        return {}, ["分录数据格式无效。"], "分录数据格式无效"
    for entry_index, entry in enumerate(answer.get("entries", []), 1):
        label = f"第 {entry_index} 笔分录"
        entry_totals = {"debit": ZERO, "credit": ZERO}
        previous_errors = len(problems)
        if not isinstance(entry, dict) or not isinstance(entry.get("lines"), list) or not entry["lines"]:
            problems.append(f"{label}没有分录行。")
            continue
        if reference and len(entry["lines"]) > MAX_ENTRY_ROWS:
            problems.append(f"{label}超过每笔标准分录 {MAX_ENTRY_ROWS} 行的上限。")
            continue
        for index, row in enumerate(entry["lines"], 1):
            row_label = f"{label}第 {index} 行"
            if not isinstance(row, dict):
                problems.append(f"{row_label}格式无效。")
                continue
            code = row.get("account")
            amounts = {key: decimal_value(row.get(key)) for key in DIRECTIONS}
            entered.append(f"{row_label} 科目 {str(code or '空')[:32]}，"
                           f"借 {str(row.get('debit') or '空')[:40]}，贷 {str(row.get('credit') or '空')[:40]}")
            if not isinstance(code, str) or code not in accounts:
                problems.append(f"{row_label}会计科目无效。")
            if None in amounts.values():
                problems.append(f"{row_label}存在非法金额，金额须非负且最多两位小数。")
                continue
            positive_sides = [side for side, amount in amounts.items() if amount]
            if len(positive_sides) != 1:
                problems.append(f"{row_label}须且仅须在借方或贷方填正金额。")
                continue
            side = positive_sides[0]
            entry_totals[side] += amounts[side]
            if isinstance(code, str) and code in accounts:
                totals[(code, side)] += amounts[side]
        if previous_errors == len(problems) and entry_totals["debit"] != entry_totals["credit"]:
            problems.append(
                f"{label}借贷不平衡，借方 {entry_totals['debit']:.2f} 元，贷方 {entry_totals['credit']:.2f} 元。"
            )
    return totals, problems, " · ".join(entered)


def match_buckets(expected, actual, accounts):
    """Match exact sides first, then pair unused opposite sides of the same account once."""
    exact = set(expected) & set(actual)
    remaining = set(actual) - exact
    missing = []
    reversed_sides = []
    for key in sorted(set(expected) - exact):
        code, side = key
        reverse = (code, "credit" if side == "debit" else "debit")
        if reverse in remaining:
            remaining.remove(reverse)
            reversed_sides.append(key)
        else:
            missing.append(key)
    correct_amount = {key for key in exact if expected[key] == actual[key]}
    count = {
        "account": len(exact) + len(reversed_sides),
        "direction": len(exact),
        "amount": len(correct_amount),
    }
    extra = ", ".join(bucket_name(key, accounts) for key in sorted(remaining))
    absent = ", ".join(bucket_name(key, accounts) for key in missing)
    reversed_labels = ", ".join(bucket_name(key, accounts) for key in reversed_sides)
    expected_codes = {code for code, _ in expected}
    wrong_accounts = ", ".join(bucket_name(key, accounts) for key in sorted(remaining) if key[0] not in expected_codes)
    shared = []
    if absent:
        shared.append(f"缺少必要会计分录 {absent}。")
    if extra:
        shared.append(f"存在多余会计分录 {extra}。")
    reasons = {
        "account": [f"会计科目选择错误 {wrong_accounts}。"] if wrong_accounts else [],
        "direction": [f"借贷方向错误，参考方向为 {reversed_labels}。"] if reversed_labels else [],
        "amount": [
            f"金额填写错误，{bucket_name(key, accounts)} 应为 {expected[key]:.2f} 元，填写 {actual[key]:.2f} 元。"
            for key in sorted(exact - correct_amount)
        ],
    }
    if reversed_sides:
        reasons["amount"].append("借贷方向错误的金额不计分。")
    return count, {key: reasons[key] + shared for key in CRITERIA}


def prepare_scoring(content, reference_answers, rules):
    issues = [message for _, message in scoring_issues(content, rules)]
    if issues:
        raise InvalidScoringInput(issues)
    if not isinstance(reference_answers, dict):
        raise InvalidScoringInput(["标准答案数据格式无效。"])
    if entry_row_count(reference_answers) > MAX_CASE_ENTRY_ROWS:
        raise InvalidScoringInput([entry_capacity_message()])
    accounts = {account["code"]: account["name"] for account in content.accounts}
    expected = {}
    for business in content.transactions:
        key = business["id"]
        answer = reference_answers.get(key, {})
        bucket, problems, _ = read_book(answer, accounts, reference=True)
        if problems or not bucket:
            issues.extend(f'{business["number"]} 标准答案{problem}' for problem in (problems or ["尚未录入。"]))
        else:
            expected[key] = (bucket, str(answer.get("explanation") or ""))
    if issues:
        raise InvalidScoringInput(issues)
    return accounts, expected


def grade_content(content, reference_answers, student_answers, rules):
    """Score one draft or snapshot. Results use Decimal and the existing grading detail keys."""
    with localcontext() as context:
        context.prec = 40
        return _grade_content(content, reference_answers, student_answers, rules)


def allocate_scores(maximum, weights, maxima, counts, bucket_count):
    """Round an exact weighted business score and apportion the awarded cents."""
    maximum_cents = int(maximum / CENT)
    denominator = 10000 * bucket_count  # Weights are stored to 0.01 percent.
    numerators = {key: maximum_cents * int(weights[key] / CENT) * counts[key] for key in CRITERIA}
    target, remainder = divmod(sum(numerators.values()), denominator)
    target += 2 * remainder >= denominator
    weighted_loss = any(weights[key] and counts[key] < bucket_count for key in CRITERIA)
    enforce_loss = weighted_loss and target == maximum_cents
    if enforce_loss:
        target -= 1

    quotients = {key: divmod(numerators[key], denominator) for key in CRITERIA}
    scores = {key: whole for key, (whole, _) in quotients.items()}
    eligible = sorted(
        (key for key, (whole, rest) in quotients.items() if rest and whole * CENT < maxima[key]),
        key=lambda key: quotients[key][1], reverse=True,
    )
    remaining = target - sum(scores.values())
    for key in eligible[:remaining]:
        scores[key] += 1
    notes = []
    if enforce_loss:
        notes.append("有计分项存在实际扣分，按当前精度至少扣 0.01 分。")
    if remaining > len(eligible):
        notes.append("部分得分低于明细可分配的分值精度，未计入显示得分。")
    return {key: value * CENT for key, value in scores.items()}, notes


def _grade_content(content, reference_answers, student_answers, rules):
    accounts, expected_answers = prepare_scoring(content, reference_answers, rules)
    if not isinstance(student_answers, dict) or student_answers.keys() - expected_answers.keys():
        raise InvalidScoringInput(["提交包含不属于当前案例的经济业务，或答案结构无效。"])
    if entry_row_count(student_answers) > MAX_CASE_ENTRY_ROWS:
        raise InvalidScoringInput([entry_capacity_message()])
    business_results = []
    details = []
    for business in content.transactions:
        key = business["id"]
        label = business["number"]
        expected, explanation = expected_answers[key]
        actual, validation, raw = read_book(student_answers.get(key, {}), accounts)
        counts, reasons = match_buckets(expected, actual, accounts)
        maximum = number(rules["businesses"][key]["maximum"])
        weights = weight_values(rules["businesses"][key].get("weights") or rules["weights"])
        maxima = criterion_maxima(maximum, weights)
        partial = rules["businesses"][key].get("partial") or rules["partial"]
        correct = not validation and expected == actual
        require_full = partial == "complete" and not correct
        bucket_count = max(len(expected), len(actual))
        if validation or require_full:
            scores, precision_notes = dict.fromkeys(CRITERIA, ZERO), []
        else:
            scores, precision_notes = allocate_scores(maximum, weights, maxima, counts, bucket_count)
        student_text = (raw or "录入格式无效") if validation else describe_book(actual, accounts)
        reference_text = describe_book(expected, accounts)
        items = []
        for criterion, title in CRITERIA.items():
            if validation:
                deduction = validation
            elif require_full:
                deduction = ["本业务采用整笔正确才给分。", *reasons[criterion]]
                if not reasons[criterion]:
                    deduction.extend(dict.fromkeys(
                        reason for group in reasons.values() for reason in group
                    ))
            else:
                deduction = reasons[criterion]
            items.append({
                "business": label, "label": title, "student": student_text, "reference": reference_text,
                "score": scores[criterion], "maximum": maxima[criterion], "explanation": explanation,
                "criterion": criterion, "correct": not validation and counts[criterion] == bucket_count,
                "reason": "".join(deduction),
            })
        score = sum((item["score"] for item in items), ZERO)
        business_results.append({
            "business_id": key, "code": label, "maximum": maximum, "score": score, "details": items,
            "validation": validation, "student": items[0]["student"], "reference": items[0]["reference"],
            "explanation": explanation, "correct": correct, "precision_notes": precision_notes,
        })
        details.extend(items)
    return {
        "maximum": number(rules["total"]),
        "score": sum((item["score"] for item in business_results), ZERO),
        "correct": all(item["correct"] for item in business_results),
        "businesses": business_results, "details": details,
    }


def grade_case(version, reference_answers, student_answers, rules):
    """Grade against a concrete Case version; callers must supply that snapshot's private answers and rules."""
    try:
        content = version.content_snapshot
        assessment = content.assessment
    except (CaseContent.DoesNotExist, CaseAssessment.DoesNotExist) as error:
        raise InvalidScoringInput(["当前案例版本没有可评分的内容和答案快照。"]) from error
    if reference_answers != assessment.reference_answers or rules != assessment.scoring_rules:
        raise InvalidScoringInput(["提供的标准答案或评分规则与当前版本的快照不一致。"])
    return grade_content(content, reference_answers, student_answers, rules)
