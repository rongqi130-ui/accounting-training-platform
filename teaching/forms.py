from django import forms

from .models import Classroom, Team
from .services import classroom_cases


class ClassroomForm(forms.ModelForm):
    class Meta:
        model = Classroom
        fields = ["name"]


class TeamForm(forms.Form):
    name = forms.CharField(label="小组名称", max_length=100)


class EnrollmentForm(forms.Form):
    username = forms.CharField(label="学生用户名", max_length=150)
    team = forms.ModelChoiceField(label="小组", queryset=Team.objects.none(), required=False)

    def __init__(self, classroom, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["team"].queryset = classroom.teams.order_by("name")


class PublishForm(forms.Form):
    case = forms.ModelChoiceField(label="案例", queryset=classroom_cases().order_by("code", "-version"))
    request_key = forms.UUIDField(widget=forms.HiddenInput)


class TaskActionForm(forms.Form):
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    body = forms.CharField(label="作答或评语", max_length=10000, required=False, widget=forms.Textarea)
