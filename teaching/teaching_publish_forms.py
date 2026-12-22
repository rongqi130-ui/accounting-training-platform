from uuid import uuid4

from django import forms

from .models import Classroom, DynamicAssignment
from .teaching_publish import released_versions


class AssignmentForm(forms.Form):
    case = forms.ModelChoiceField(label="已发布案例版本", queryset=None)
    classroom = forms.ModelChoiceField(label="班级", queryset=None)
    title = forms.CharField(label="任务名称", max_length=120)
    instructions = forms.CharField(label="任务说明", required=False, max_length=4000,
                                   widget=forms.Textarea(attrs={"rows": 3}))
    starts_at = forms.DateTimeField(label="实训开始", widget=forms.DateTimeInput(
        format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"},
    ))
    ends_at = forms.DateTimeField(label="实训结束", widget=forms.DateTimeInput(
        format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"},
    ))
    mode = forms.ChoiceField(label="任务模式", choices=DynamicAssignment.Mode.choices)
    report_mode = forms.ChoiceField(label="报表教学模式", choices=DynamicAssignment.ReportMode.choices)
    scoring_scheme = forms.ChoiceField(label="评分方案", choices=DynamicAssignment.ScoringScheme.choices)
    voucher_weight = forms.IntegerField(label="独立编表时凭证权重（%）", min_value=1, max_value=99, required=False)
    report_weight = forms.IntegerField(label="独立编表时报表权重（%）", min_value=1, max_value=99, required=False)
    attempt_limit = forms.IntegerField(label="考核提交次数", min_value=1, max_value=100, required=False,
                                       initial=1)
    score_policy = forms.ChoiceField(label="考核成绩取值", choices=DynamicAssignment.ScorePolicy.choices,
                                     required=False, initial=DynamicAssignment.ScorePolicy.LATEST)
    request_key = forms.UUIDField(widget=forms.HiddenInput)

    def __init__(self, actor, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["case"].queryset = released_versions(actor)
        self.fields["classroom"].queryset = Classroom.objects.filter(teacher=actor, archived_at__isnull=True).order_by("name", "pk")
        self.initial.setdefault("request_key", uuid4())

    def clean(self):
        data = super().clean()
        start, end = data.get("starts_at"), data.get("ends_at")
        if start and end and end <= start:
            self.add_error("ends_at", "结束时间必须晚于开始时间。")
        mode = data.get("report_mode")
        if mode == DynamicAssignment.ReportMode.AUTOMATIC:
            data.update(voucher_weight=100, report_weight=0)
        elif mode == DynamicAssignment.ReportMode.INDEPENDENT and not (
            "voucher_weight" in self.errors or "report_weight" in self.errors
        ):
            voucher, report = data.get("voucher_weight"), data.get("report_weight")
            if voucher is None and report is None:
                voucher, report = 60, 40
            elif voucher is None:
                voucher = 100 - report
            elif report is None:
                report = 100 - voucher
            if voucher + report != 100:
                self.add_error("report_weight", "凭证与报表权重之和必须是 100%。")
            else:
                data.update(voucher_weight=voucher, report_weight=report)
        if data.get("mode") == DynamicAssignment.Mode.PRACTICE:
            data.update(attempt_limit=0, score_policy=DynamicAssignment.ScorePolicy.HIGHEST)
        else:
            data.update(attempt_limit=data.get("attempt_limit") or 1,
                        score_policy=data.get("score_policy") or DynamicAssignment.ScorePolicy.LATEST)
        return data


class ReleaseForm(forms.Form):
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
