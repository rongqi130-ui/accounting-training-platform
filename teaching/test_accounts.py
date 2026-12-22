from io import BytesIO

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from .models import Classroom, Enrollment
from .services import is_teacher


class AccountTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("admin")
        self.client.force_login(self.admin)

    def test_create_and_update(self):
        for role in ("teacher", "student"):
            response = self.client.post(reverse("account_create", args=[role]), {
                "username": role, "first_name": "张三", "password": "example",
            })
            self.assertRedirects(response, reverse("accounts", args=[role]))
            user = User.objects.get(username=role)
            self.assertEqual(is_teacher(user), role == "teacher")
            args = [role, user.pk]
            self.client.post(reverse("account_edit", args=args), {"first_name": "李四", "username": "other"})
            self.client.post(reverse("account_reset", args=args), {
                "new_password1": "Example.test.776", "new_password2": "Example.test.776",
            })
            for status in ("disable", "enable"):
                self.client.post(reverse("account_toggle", args=args), {"status": status})
                user.refresh_from_db()
                self.assertEqual(user.is_active, status == "enable")
                self.assertEqual(user.username, role)
                self.assertEqual(user.first_name, "李四")
                self.assertTrue(user.check_password("Example.test.776"))

    def test_filter_batches(self):
        room = Classroom.objects.create(teacher=self.admin, name="实训一班")
        for i in range(21):
            user = User.objects.create_user(f"test{i:02}")
            Enrollment.objects.create(student=user, classroom=room)
        User.objects.create_user("test99")
        url = reverse("accounts", args=["student"])
        data = {"room": "一班", "q": "test"}
        first = self.client.get(url, data)
        self.assertContains(first, "data-account=", count=20)
        second = self.client.get(url, dict(data, section="accounts", page=2))
        self.assertContains(second, "data-account=", count=1)
        self.assertContains(second, "test20")
        self.assertNotContains(second, "<html")
        self.assertContains(self.client.get(url, {"room": "none"}), "暂无符合条件")

    def test_access(self):
        user = User.objects.create_user("learner")
        for pk in (self.admin.pk, user.pk):
            url = reverse("account_toggle", args=["teacher", pk])
            self.assertEqual(self.client.post(url, {"status": "disable"}).status_code, 404)
        self.client.force_login(user)
        for name in ("accounts", "account_create", "account_import", "account_template"):
            self.assertEqual(self.client.get(reverse(name, args=["teacher"])).status_code, 403)

    def upload(self, *names):
        template = self.client.get(reverse("account_template", args=["teacher"]))
        book = load_workbook(BytesIO(template.content))
        for name in names:
            book.active.append([name, "王老师", "example", ""])
        data = BytesIO()
        book.save(data)
        return self.client.post(reverse("account_import", args=["teacher"]), {
            "file": SimpleUploadedFile("teacher.xlsx", data.getvalue()),
        })

    def test_import(self):
        self.assertEqual(self.upload("0001", "0002").status_code, 302)
        user = User.objects.get(username="0001")
        self.assertTrue(is_teacher(user))
        self.assertTrue(user.check_password("example"))

    def test_invalid_batch(self):
        for name in ("0001", "admin", "=1+2"):
            self.assertContains(self.upload("0001", name), "第 3 行")
            self.assertFalse(User.objects.filter(username="0001").exists())
        response = self.client.post(reverse("account_import", args=["student"]), {
            "file": SimpleUploadedFile("bad.xlsx", b"bad"),
        })
        self.assertContains(response, "无法读取工作簿")
