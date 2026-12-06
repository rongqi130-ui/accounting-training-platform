from decimal import Decimal

from django import forms

from .case_a01 import ACCOUNTS, SOURCES


class RevisionForm(forms.Form):
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    draft_version = forms.IntegerField(min_value=0, widget=forms.HiddenInput)


class VoucherForm(forms.Form):
    memo = forms.CharField(label="凭证摘要", max_length=120, required=False)
    debit_account = forms.ChoiceField(
        label="借方科目", choices=[("", "请选择"), *ACCOUNTS.items()], required=False
    )
    debit_amount = forms.DecimalField(label="借方金额", max_digits=10, decimal_places=2, required=False)
    credit_account = forms.ChoiceField(
        label="贷方科目", choices=[("", "请选择"), *ACCOUNTS.items()], required=False
    )
    credit_amount = forms.DecimalField(label="贷方金额", max_digits=10, decimal_places=2, required=False)

    def __init__(self, *args, submitting=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.submitting = submitting
        for field in self.fields.values():
            field.required = submitting

    def clean(self):
        values = super().clean()
        debit = values.get("debit_amount")
        credit = values.get("credit_amount")
        for field, amount in (("debit_amount", debit), ("credit_amount", credit)):
            if amount is not None and amount <= 0:
                self.add_error(field, "请输入大于 0 的金额。")
        if self.submitting:
            if debit is not None and credit is not None and debit != credit:
                self.add_error("credit_amount", "借贷金额不平，请核对两方金额。")
            if values.get("debit_account") and values.get("debit_account") == values.get("credit_account"):
                self.add_error("credit_account", "借方与贷方须使用不同科目。")
        return values

    def voucher(self):
        return {
            field: format(value, ".2f") if isinstance(value, Decimal) else value
            for field, value in self.cleaned_data.items()
        }


def voucher_forms(data, vouchers, *, submitting):
    return [
        (source, VoucherForm(
            data, prefix=source.code, initial=vouchers.get(source.code, {}),
            submitting=submitting,
        ))
        for source in SOURCES
    ]
