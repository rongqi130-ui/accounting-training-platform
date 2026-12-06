from decimal import Decimal
from pathlib import PurePath

from django import forms
from django.forms import formset_factory

from .case_design import (
    ACCOUNT_CODE_PATTERN, ACCOUNT_PRESETS, ACCOUNT_TYPES, BUSINESS_NUMBER_PATTERN, BUSINESS_TYPES, COMPANY_FIELDS,
    DECIMAL_FORMAT_ERROR, DECIMAL_INPUT_PATTERN, DIRECTIONS, DOCUMENT_FIELDS, MAX_ENTRY_ROWS,
    decimal_text, decimal_value, document_fields,
)


def date_input(label):
    return forms.DateField(
        label=label, required=False, input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )


class PlainDecimalField(forms.DecimalField):
    def __init__(self, *args, raw_limit=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.raw_limit = raw_limit

    def to_python(self, value):
        if isinstance(value, str):
            if self.raw_limit is not None and len(value) > self.raw_limit:
                raise forms.ValidationError("原始输入最多 %(limit)d 个字符（含空格）。",
                                            code="max_length", params={"limit": self.raw_limit})
            value = decimal_text(value)
        if value in self.empty_values:
            return None
        result = decimal_value(value)
        if result is None:
            raise forms.ValidationError(DECIMAL_FORMAT_ERROR, code="invalid")
        return result


def money_input(label, minimum="0", *, maximum=None, digits=14, raw_limit=None):
    pattern = DECIMAL_INPUT_PATTERN
    title = DECIMAL_FORMAT_ERROR
    if raw_limit is not None:
        pattern = rf"(?=.{{0,{raw_limit}}}$){pattern}"
        title = f"原始输入最多 {raw_limit} 个字符（含空格）。{title}"
    return PlainDecimalField(
        label=label, required=False, max_digits=digits, decimal_places=2, min_value=Decimal(minimum),
        max_value=maximum, raw_limit=raw_limit, widget=forms.TextInput(attrs={
            "inputmode": "decimal", "pattern": pattern, "title": title,
        }),
    )


class DraftRevisionForm(forms.Form):
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)


class CompanyForm(forms.Form):
    name = forms.CharField(label=COMPANY_FIELDS["name"], max_length=120, required=False)
    industry = forms.CharField(label=COMPANY_FIELDS["industry"], max_length=100, required=False)
    scope = forms.CharField(
        label=COMPANY_FIELDS["scope"], max_length=3000, required=False, widget=forms.Textarea(attrs={"rows": 3}),
    )
    background = forms.CharField(
        label=COMPANY_FIELDS["background"], max_length=3000, required=False, widget=forms.Textarea(attrs={"rows": 3}),
    )
    period_start = date_input(COMPANY_FIELDS["period_start"])
    period_end = date_input(COMPANY_FIELDS["period_end"])


class AccountForm(forms.Form):
    preset = forms.ChoiceField(
        label="沿用常用科目", required=False,
        choices=[("", "手动设置科目"), *((code, f"{code} {item[0]}") for code, item in ACCOUNT_PRESETS.items())],
        help_text="选择常用科目时沿用其编码、名称、类型和余额方向。",
    )
    code = forms.RegexField(rf"^{ACCOUNT_CODE_PATTERN}$", label="科目编码", required=False, max_length=20)
    name = forms.CharField(label="科目名称", max_length=120, required=False)
    kind = forms.ChoiceField(label="科目类型", choices=[("", "请选择"), *ACCOUNT_TYPES.items()], required=False)
    normal_side = forms.ChoiceField(label="余额方向", choices=[("", "请选择"), *DIRECTIONS.items()], required=False)
    debit = money_input("期初借方（元）")
    credit = money_input("期初贷方（元）")

    def clean(self):
        values = super().clean()
        if preset := values.get("preset"):
            name, kind, side = ACCOUNT_PRESETS[preset]
            values.update(code=preset, name=name, kind=kind, normal_side=side)
        else:
            for name in ("code", "name", "kind", "normal_side"):
                if not values.get(name) and name not in self.errors:
                    self.add_error(name, "请填写自定义科目的完整资料，或选择常用科目。")
        if values.get("debit") and values.get("credit"):
            self.add_error("credit", "同一科目的期初余额只能填在借方或贷方。")
        if values.get("code"):
            values["code"] = values["code"].upper()
        return values


class BusinessForm(forms.Form):
    number = forms.RegexField(rf"^{BUSINESS_NUMBER_PATTERN}$", label="业务编号", max_length=30)
    date = date_input("业务日期")
    kind = forms.ChoiceField(label="业务类型", choices=[("", "请选择"), *BUSINESS_TYPES.items()], required=False)
    description = forms.CharField(
        label="业务描述", max_length=4000, required=False, widget=forms.Textarea(attrs={"rows": 4}),
    )
    amount = money_input("业务金额（元）", "0.01")

    def clean_number(self):
        return self.cleaned_data["number"].upper()


ATTACHMENT_LIMIT = 2 * 1024 * 1024
ATTACHMENT_FORMATS = {
    ".pdf": ("application/pdf", b"%PDF-", b"%%EOF"),
    ".png": ("image/png", b"\x89PNG\r\n\x1a\n", b"IEND\xaeB`\x82"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff", b"\xff\xd9"),
}
ATTACHMENT_FORMATS[".jpg"] = ATTACHMENT_FORMATS[".jpeg"]


class DocumentForm(forms.Form):
    def __init__(self, kind, *args, attachment=None, **kwargs):
        super().__init__(*args, **kwargs)
        for field in document_fields(kind):
            label, field_type = DOCUMENT_FIELDS[field]
            if field_type == "date":
                self.fields[field] = date_input(label)
            elif field_type == "amount":
                self.fields[field] = money_input(label, "0.01")
            else:
                self.fields[field] = forms.CharField(label=label, required=False, max_length=180)
        self.fields["attachment"] = forms.FileField(
            label="上传附件", required=False, max_length=180,
            widget=forms.ClearableFileInput(attrs={"accept": ".pdf,.png,.jpg,.jpeg"}),
            help_text="每张单据可关联一个 PDF、PNG 或 JPEG 文件，上限 2 MiB。上传新文件会替换原附件。",
        )
        if attachment:
            self.fields["remove_attachment"] = forms.BooleanField(label="移除当前附件", required=False)

    def clean_attachment(self):
        upload = self.cleaned_data.get("attachment")
        if not upload:
            return None
        if upload.size > ATTACHMENT_LIMIT:
            raise forms.ValidationError("附件不能超过 2 MiB。")
        filename = PurePath(upload.name.replace("\\", "/")).name
        if not filename or not filename.isprintable():
            raise forms.ValidationError("附件名称无效。")
        allowed = ATTACHMENT_FORMATS.get(PurePath(filename).suffix.lower())
        if not allowed:
            raise forms.ValidationError("附件只接受 PDF、PNG 或 JPEG。")
        content_type, start, end = allowed
        data = upload.read(ATTACHMENT_LIMIT + 1)
        if len(data) > ATTACHMENT_LIMIT:
            raise forms.ValidationError("附件不能超过 2 MiB。")
        valid_end = data[-1024:].rstrip().endswith(end) if content_type == "application/pdf" else data.endswith(end)
        if (upload.content_type not in ("", None, "application/octet-stream", content_type)
                or not data.startswith(start) or not valid_end):
            raise forms.ValidationError("文件内容与附件类型不符。")
        return {"name": filename, "content_type": content_type, "data": data}

    def clean(self):
        values = super().clean()
        if values.get("attachment") and values.get("remove_attachment"):
            self.add_error("attachment", "请在替换附件和移除附件之间选择一项。")
        return values


class ExplanationForm(forms.Form):
    explanation = forms.CharField(
        label="知识点解析", max_length=4000, required=False, widget=forms.Textarea(attrs={"rows": 4}),
    )


class EntryForm(forms.Form):
    memo = forms.CharField(label="分录摘要", max_length=120, required=False)


class EntryLineForm(forms.Form):
    account = forms.ChoiceField(label="会计科目", required=False)
    debit = money_input("借方金额（元）")
    credit = money_input("贷方金额（元）")
    memo = forms.CharField(label="行摘要", max_length=120, required=False)

    def __init__(self, *args, accounts, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].choices = [
            ("", "请选择"), *((row["code"], f'{row["code"]} {row["name"]}') for row in accounts),
        ]

    def clean(self):
        values = super().clean()
        if values.get("debit") and values.get("credit"):
            self.add_error("credit", "同一分录行只能填借方或贷方。")
        return values


EntryLines = formset_factory(
    EntryLineForm, extra=0, can_delete=True, max_num=MAX_ENTRY_ROWS, validate_max=True, absolute_max=MAX_ENTRY_ROWS + 10,
)
