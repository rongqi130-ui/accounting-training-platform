import json
from decimal import Decimal

from django import forms
from django.forms import formset_factory

from .case_editor_forms import EntryLineForm, money_input
from .scoring_rules import PARTIAL_MODES


def percent(label):
    return money_input(label, maximum=Decimal("100"), digits=5)


class WeightsForm(forms.Form):
    account = percent("会计科目（%）")
    direction = percent("借贷方向（%）")
    amount = percent("金额准确性（%）")


class GlobalScoringForm(WeightsForm):
    total = money_input("案例总分")
    partial = forms.ChoiceField(label="默认部分给分", choices=[("", "请选择"), *PARTIAL_MODES.items()], required=False)
    field_order = ["total", "account", "direction", "amount", "partial"]


class BusinessScoringForm(WeightsForm):
    maximum = money_input("业务满分")
    override = forms.BooleanField(label="使用独立权重", required=False)
    partial = forms.ChoiceField(
        label="部分给分规则", choices=[("", "继承默认"), *PARTIAL_MODES.items()], required=False,
    )

    def __init__(self, *args, number, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["aria-label"] = f"{number} {field.label}"


class MockAnswerLine(EntryLineForm):
    business = forms.ChoiceField(label="经济业务", required=False)
    memo = None
    field_order = ["business", "account", "debit", "credit", "DELETE"]

    def __init__(self, *args, businesses, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["business"].choices = [("", "请选择"), *((row["id"], row["number"]) for row in businesses)]

    def clean(self):
        values = super().clean()
        if any(values.get(key) for key in ("account", "debit", "credit")) and not values.get("business"):
            self.add_error("business", "请选择这行分录所属的经济业务。")
        return values


MOCK_ANSWER_FIELDS = ("business", "account", "debit", "credit", "DELETE")
COMPACT_FORM_THRESHOLD = 160


def mock_answer_formset(limit):
    return formset_factory(MockAnswerLine, extra=0, can_delete=True, max_num=limit,
                           validate_max=True, absolute_max=limit)


def mock_answer_data(post, limit):
    """Expand compact submissions into the same fields validated by the regular formset."""
    try:
        total = int(post.get("lines-TOTAL_FORMS", ""))
        initial = int(post.get("lines-INITIAL_FORMS", ""))
    except ValueError as error:
        raise ValueError("测试分录行信息无效。") from error
    if total > limit:
        raise ValueError(f"本案例试评分最多可提交 {limit} 行。")
    if not 0 <= initial <= min(2, total):
        raise ValueError("测试分录行信息无效。")
    payload = post.get("lines-payload")
    if payload is None:
        return post
    if len(payload) > limit * 580 + 2:
        raise ValueError("测试分录数据超出大小限制。")
    try:
        rows = json.loads(payload)
    except (ValueError, RecursionError) as error:
        raise ValueError("测试分录数据格式无效。") from error
    if not isinstance(rows, list) or len(rows) != total:
        raise ValueError("测试分录行数与提交数据不一致。")
    data = {"lines-TOTAL_FORMS": str(total), "lines-INITIAL_FORMS": str(initial)}
    for index, row in enumerate(rows):
        if (not isinstance(row, list) or len(row) != len(MOCK_ANSWER_FIELDS)
                or any(not isinstance(value, str) or len(value) > 128 for value in row)):
            raise ValueError(f"第 {index + 1} 行测试分录格式无效。")
        for field, value in zip(MOCK_ANSWER_FIELDS, row, strict=True):
            data[f"lines-{index}-{field}"] = value
    return data
