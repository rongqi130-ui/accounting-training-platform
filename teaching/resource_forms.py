import re

from django import forms
from django.db.models import Q, Value
from django.db.models.functions import Lower

from .models import CaseCategory, CaseResource


def visible_categories(teacher):
    return CaseCategory.objects.filter(Q(creator=teacher) | Q(creator__isnull=True))


class ResourceFilterForm(forms.Form):
    q = forms.CharField(label="搜索案例", max_length=120, required=False, widget=forms.SearchInput)
    category = forms.ModelChoiceField(
        label="案例分类", queryset=CaseCategory.objects.none(), required=False, empty_label="全部分类",
    )
    status = forms.ChoiceField(
        label="发布状态", choices=[("", "全部状态"), *CaseResource.Status.choices], required=False,
    )

    def __init__(self, teacher, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = visible_categories(teacher)


class ResourceForm(forms.ModelForm):
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)

    class Meta:
        model = CaseResource
        fields = ["code", "title", "category", "description", "objectives", "difficulty", "course", "mode"]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 4}),
            "objectives": forms.Textarea(attrs={"rows": 4}),
        }
        help_texts = {"code": "可用英文字母、数字、连字符和下划线，首位须为字母或数字。"}

    def __init__(self, teacher, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.teacher = teacher
        self.initial["revision"] = self.instance.revision
        self.fields["revision"].required = self.instance.pk is not None
        self.fields["category"].queryset = visible_categories(teacher).filter(
            Q(archived=False) | Q(pk=self.instance.category_id),
        )

    def clean_code(self):
        code = self.cleaned_data["code"].upper()
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{0,19}", code):
            raise forms.ValidationError("请输入 1 至 20 位有效案例编号。")
        if CaseResource.objects.filter(creator=self.teacher, code=code).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("你的资源中已使用此案例编号。")
        return code


class CategoryForm(forms.ModelForm):
    class Meta:
        model = CaseCategory
        fields = ["name"]

    def __init__(self, teacher, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.teacher = teacher

    def clean_name(self):
        name = self.cleaned_data["name"]
        if CaseCategory.objects.filter(creator=self.teacher).alias(
            normalized_name=Lower("name")
        ).filter(normalized_name=Lower(Value(name))).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("你的分类中已有同名分类。")
        return name
