from decimal import Decimal

from django import forms
from django.forms import formset_factory

from .case_editor_forms import EntryLineForm, money_input
from .scoring_rules import PARTIAL_MODES


def percent(label):
    return forms.DecimalField(
        label=label, required=False, min_value=Decimal("0"), max_value=Decimal("100"),
        max_digits=5, decimal_places=2, widget=forms.NumberInput(attrs={"inputmode": "decimal"}),
    )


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


MockAnswerLines = formset_factory(
    MockAnswerLine, extra=0, can_delete=True, max_num=120, validate_max=True, absolute_max=140,
)
