from functools import wraps
from zipfile import BadZipFile
from xml.etree.ElementTree import ParseError

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.models import Group, User
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from openpyxl import Workbook, load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from .batches import batch
from .services import TEACHER_GROUP

ROLES = {"teacher": "教师", "student": "学生"}
HEADERS = ("账号", "姓名", "初始密码", "邮箱")


def manager(view):
    @login_required
    @wraps(view)
    def checked(request, role, **kwargs):
        if not request.user.is_superuser:
            raise PermissionDenied
        if role not in ROLES:
            raise Http404
        return view(request, role, **kwargs)
    return checked


def users(role):
    qs = User.objects.filter(is_superuser=False, is_staff=False)
    teachers = Q(groups__name=TEACHER_GROUP)
    return qs.filter(teachers if role == "teacher" else ~teachers)


def screen(request, role, **context):
    partial = "page" in context and request.GET.get("section") == "accounts"
    return render(request, "teaching/account_rows.html" if partial else "teaching/accounts.html", {
        "admin_desk": True, "role": role, "label": ROLES[role], **context,
    })


@manager
@require_GET
def index(request, role):
    q = request.GET.get("q", "").strip()[:150]
    room = request.GET.get("room", "").strip()[:150] if role == "student" else ""
    qs = users(role)
    if q:
        qs = qs.filter(Q(username__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q))
    if room:
        qs = qs.filter(enrollment__classroom__name__icontains=room).distinct()
    page = batch(qs.order_by("username", "pk"), request.GET.get("page", 1), request=request, section="accounts")
    return screen(request, role, page=page, q=q, room=room)


class Profile(forms.ModelForm):
    class Meta:
        model = User
        fields = ["first_name", "last_name", "email"]
        labels = {"first_name": "名字或完整姓名", "last_name": "姓氏（可选）", "email": "邮箱（可选）"}


class NewAccount(Profile):
    password = forms.CharField(label="初始密码", strip=False, widget=forms.PasswordInput, max_length=128)

    class Meta(Profile.Meta):
        fields = ["username", "first_name", "email"]
        labels = {"username": "账号", "first_name": "姓名", "email": "邮箱（可选）"}

    def create(self, role):
        user = self.save(commit=False)
        user.set_password(self.cleaned_data["password"])
        user.save()
        if role == "teacher":
            user.groups.add(Group.objects.get_or_create(name=TEACHER_GROUP)[0])


@manager
@require_http_methods(["GET", "POST"])
def change(request, role, pk=None, reset=False):
    data = request.POST if request.method == "POST" else None
    target = get_object_or_404(users(role), pk=pk) if pk else None
    if reset:
        form, title = SetPasswordForm(target, data), "重置密码"
    elif target:
        form, title = Profile(data, instance=target), "编辑资料"
    else:
        form, title = NewAccount(data), "创建账号"
    if form.is_valid():
        try:
            with transaction.atomic():
                if reset:
                    form.save()
                elif target:
                    form.save(commit=False).save(update_fields=Profile.Meta.fields)
                else:
                    form.create(role)
        except IntegrityError:
            form.add_error(None, "账号已存在，请重新核对。")
        else:
            messages.success(request, title + "成功。")
            return redirect("accounts", role=role)
    return screen(request, role, form=form, title=title, target=target)


@manager
@require_POST
def toggle(request, role, pk):
    target = get_object_or_404(users(role), pk=pk)
    status = request.POST.get("status")
    if status not in ("enable", "disable"):
        raise Http404
    target.is_active = status == "enable"
    target.save(update_fields=["is_active"])
    messages.success(request, target.username + (" 已启用。" if target.is_active else " 已停用。"))
    return redirect("accounts", role=role)


@manager
@require_GET
def template(request, role):
    book = Workbook()
    sheet = book.active
    sheet.title = ROLES[role] + "账号"
    sheet.append(HEADERS)
    for col in "ABCD":
        sheet.column_dimensions[col].width = 25
        sheet.column_dimensions[col].number_format = "@"
    response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = f'attachment; filename="{role}.xlsx"'
    book.save(response)
    return response


class Upload(forms.Form):
    file = forms.FileField(label="Excel 文件", widget=forms.FileInput(attrs={"accept": ".xlsx"}))

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if not upload.name.lower().endswith(".xlsx") or upload.size > 2 * 1024 * 1024:
            raise forms.ValidationError("请选择不超过 2 MB 的 .xlsx 文件。")
        try:
            book = load_workbook(upload, read_only=True)
            try:
                return read_rows(book.worksheets[0])
            finally:
                book.close()
        except (BadZipFile, InvalidFileException, KeyError, ValueError, OSError, ParseError,
                IndexError, TypeError, EOFError, SyntaxError):
            raise forms.ValidationError("无法读取工作簿，请重新下载模板填写。")


def read_rows(sheet):
    rows = sheet.iter_rows(max_col=4)
    if tuple(c.value for c in next(rows, ())) != HEADERS:
        raise forms.ValidationError("首行应为账号、姓名、初始密码、邮箱，请使用模板。")
    seen, forms_list, errors = set(), [], []
    for n, cells in enumerate(rows, 2):
        if n > 201:
            raise forms.ValidationError("单次最多导入 200 行。")
        if all(c.value is None for c in cells):
            continue
        if any(c.data_type in ("f", "e") for c in cells):
            errors.append(f"第 {n} 行含公式或错误值，请改为文本。")
            continue
        form = NewAccount(dict(zip(NewAccount.Meta.fields[:2] + ["password", "email"],
                                   [str(c.value) if c.value is not None else "" for c in cells])))
        if not form.is_valid():
            errors.append(f"第 {n} 行：" + "、".join(form.fields[k].label for k in form.errors)
                          + "有误或账号已存在。")
            continue
        key = form.cleaned_data["username"]
        if key in seen:
            errors.append(f"第 {n} 行账号重复。")
        seen.add(key)
        forms_list.append(form)
    if errors or not forms_list:
        raise forms.ValidationError(errors or ["没有可导入的账号。"])
    return forms_list


@manager
@require_http_methods(["GET", "POST"])
def upload(request, role):
    form = Upload(request.POST, request.FILES) if request.method == "POST" else Upload()
    if form.is_valid():
        batch = form.cleaned_data["file"]
        try:
            with transaction.atomic():
                for account in batch:
                    account.create(role)
        except IntegrityError:
            form.add_error(None, "账号冲突，整批未导入。")
        else:
            messages.success(request, f"已创建 {len(batch)} 个{ROLES[role]}账号。")
            return redirect("accounts", role=role)
    return screen(request, role, title="批量导入", form=form, uploading=True)
