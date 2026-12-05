from django import forms
from django.contrib.auth import get_user_model

from .case_b01 import PAYABLE, RECEIPT_REFERENCE


class RevisionForm(forms.Form):
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)


class AssignmentForm(RevisionForm):
    maker = forms.ModelChoiceField(label="制单岗", queryset=get_user_model().objects.none())
    reviewer = forms.ModelChoiceField(label="审核岗", queryset=get_user_model().objects.none())
    cashier = forms.ModelChoiceField(label="出纳岗", queryset=get_user_model().objects.none())

    def __init__(self, task, *args, **kwargs):
        super().__init__(*args, **kwargs)
        members = get_user_model().objects.filter(
            enrollment__team=task.team, enrollment__classroom=task.publication.classroom,
            is_active=True,
        ).order_by("username")
        for role in ("maker", "reviewer", "cashier"):
            self.fields[role].queryset = members

    def clean(self):
        values = super().clean()
        roles = [values[name].pk for name in ("maker", "reviewer", "cashier") if name in values]
        if len(set(roles)) != len(roles):
            raise forms.ValidationError("制单、审核和出纳必须由三位不同的本组学生担任。")
        return values


class ApplicationForm(RevisionForm):
    purpose = forms.CharField(label="付款用途", max_length=150)
    amount = forms.DecimalField(label="申请金额（元）", max_digits=10, decimal_places=2, min_value=0)
    supporting_note = forms.CharField(
        label="模拟附件说明", max_length=500, required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount != PAYABLE:
            raise forms.ValidationError("申请金额应与 B01-01 付款申请一致，为 1,200.00 元。")
        return amount


class NoteForm(RevisionForm):
    note = forms.CharField(label="说明", max_length=500, required=False,
                           widget=forms.Textarea(attrs={"rows": 3}))


class ReceiptForm(RevisionForm):
    receipt_reference = forms.CharField(label="模拟付款回执编号", max_length=24)

    def clean_receipt_reference(self):
        value = self.cleaned_data["receipt_reference"].upper()
        if value != RECEIPT_REFERENCE:
            raise forms.ValidationError("请输入本案例的模拟回执编号 B01-02。")
        return value
