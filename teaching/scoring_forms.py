import json
from decimal import Decimal

from django import forms
from django.conf import settings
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


MOCK_ANSWER_FIELDS = ("business", "account", "debit", "credit", "DELETE")
MOCK_FIELD_LIMIT = 128
COMPACT_FORM_THRESHOLD = 160
COMPACT_FIELD_RECOVERY_LIMIT = 2 * MOCK_FIELD_LIMIT
# An astral code point can be sent as two JSON Unicode escapes.
JSON_MAX_BYTES_PER_CHARACTER = len(json.dumps("\U00010000", ensure_ascii=True)) - 2
JSON_ROW_OVERHEAD = len(json.dumps([""] * len(MOCK_ANSWER_FIELDS)))


def compact_payload_limit(total):
    """Bound the decoded request field before parsing, including room to return field errors."""
    row_limit = JSON_ROW_OVERHEAD + len(MOCK_ANSWER_FIELDS) * COMPACT_FIELD_RECOVERY_LIMIT * JSON_MAX_BYTES_PER_CHARACTER
    structure = len("[]") + max(0, total - 1) * len(", ")
    payload_limit = structure + total * row_limit
    request_limit = settings.DATA_UPLOAD_MAX_MEMORY_SIZE
    return min(payload_limit, request_limit) if request_limit is not None else payload_limit


class MockAnswerChoice(forms.ChoiceField):
    def to_python(self, value):
        if isinstance(value, str) and len(value) > MOCK_FIELD_LIMIT:
            raise forms.ValidationError("原始输入最多 %(limit)d 个字符。",
                                        code="max_length", params={"limit": MOCK_FIELD_LIMIT})
        return super().to_python(value)


class MockAnswerLine(EntryLineForm):
    business = MockAnswerChoice(label="经济业务", required=False)
    account = MockAnswerChoice(label="会计科目", required=False)
    debit = money_input("借方金额（元）", raw_limit=MOCK_FIELD_LIMIT)
    credit = money_input("贷方金额（元）", raw_limit=MOCK_FIELD_LIMIT)
    memo = None
    field_order = ["business", "account", "debit", "credit", "DELETE"]

    def __init__(self, *args, businesses, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["business"].choices = [("", "请选择"), *((row["id"], row["number"]) for row in businesses)]

    def clean(self):
        values = super().clean()
        deletion = self.data.get(self.add_prefix("DELETE"))
        if isinstance(deletion, str) and len(deletion) > MOCK_FIELD_LIMIT:
            self.add_error("DELETE", "删除标记格式无效。")
        if any(values.get(key) for key in ("account", "debit", "credit")) and not values.get("business"):
            self.add_error("business", "请选择这行分录所属的经济业务。")
        return values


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
    management = {
        "lines-TOTAL_FORMS": str(total), "lines-INITIAL_FORMS": str(initial),
        "lines-MIN_NUM_FORMS": "0", "lines-MAX_NUM_FORMS": str(limit),
    }
    if payload is None:
        data = post.copy()
        for name, value in management.items():
            data[name] = value
        return data
    if len(payload.encode("utf-8")) > compact_payload_limit(total):
        raise ValueError("测试分录数据超出大小限制。")
    try:
        rows = json.loads(payload)
    except (ValueError, RecursionError) as error:
        raise ValueError("测试分录数据格式无效。") from error
    if not isinstance(rows, list) or len(rows) != total:
        raise ValueError("测试分录行数与提交数据不一致。")
    for index, row in enumerate(rows):
        if (not isinstance(row, list) or len(row) != len(MOCK_ANSWER_FIELDS)
                or any(not isinstance(value, str) for value in row)):
            raise ValueError(f"第 {index + 1} 行测试分录格式无效。")
        for field, value in zip(MOCK_ANSWER_FIELDS, row, strict=True):
            if len(value) > COMPACT_FIELD_RECOVERY_LIMIT:
                raise ValueError("测试分录数据超出大小限制。")
            try:
                value.encode("utf-8")
            except UnicodeEncodeError as error:
                raise ValueError(f"第 {index + 1} 行测试分录格式无效。") from error
            management[f"lines-{index}-{field}"] = value
    return management
