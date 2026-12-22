from pathlib import Path

from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.views import LoginView
from django.http import FileResponse
from django.views.decorators.cache import cache_control

from .services import is_teacher


class PlatformLoginForm(AuthenticationForm):
    role = forms.ChoiceField(
        required=False,
        choices=[("admin", "管理员"), ("teacher", "教师"), ("student", "学生")],
    )

    def clean(self):
        data = super().clean()
        role = data.get("role")
        if role and self.user_cache:
            user = self.user_cache
            teacher = is_teacher(user)
            allowed = {
                "admin": user.is_superuser,
                "teacher": teacher,
                "student": not teacher and not user.is_superuser,
            }
            if not allowed[role]:
                self.add_error("role", "请核对所选身份")
        return data


class PlatformLoginView(LoginView):
    authentication_form = PlatformLoginForm

    def form_valid(self, form):
        response = super().form_valid(form)
        self.request.session["platform_role"] = form.cleaned_data.get("role") or ""
        return response


@cache_control(public=True, max_age=86400)
def calculator(request):
    image = Path(__file__).parent / "assets" / "login-calculator.png"
    return FileResponse(image.open("rb"), content_type="image/png")
