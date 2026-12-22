from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Classroom
from .services import TEACHER_GROUP


class AdminHomeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("manager", password="example")
        cls.teacher = User.objects.create_user("teacher")
        cls.teacher.groups.add(Group.objects.create(name=TEACHER_GROUP))
        cls.student = User.objects.create_user("student")
        cls.home = reverse("admin_home")

    def test_login(self):
        for role in ("admin", ""):
            page = self.client.post(reverse("login"), {
                "username": "manager", "password": "example", "role": role,
            }, follow=True)
            self.assertEqual(page.request["PATH_INFO"], self.home)
            self.assertContains(page, "暂无待确认的归档申请")
            self.assertNotContains(page, "我的实训任务")
            self.client.logout()

    def test_dual_role(self):
        self.admin.groups.add(Group.objects.get(name=TEACHER_GROUP))
        page = self.client.post(reverse("login"), {
            "username": "manager", "password": "example", "role": "teacher",
        }, follow=True)
        self.assertContains(page, "教学工作台")
        self.assertNotContains(page, "管理员首页")

    def test_access(self):
        for url in (self.home, reverse("admin_password")):
            self.client.logout()
            self.assertEqual(self.client.get(url).status_code, 302)
            for user in (self.student, self.teacher):
                self.client.force_login(user)
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_pending_batches_and_archive(self):
        self.client.force_login(self.admin)
        for i in range(21):
            Classroom.objects.create(teacher=self.teacher, name=f"room-{i}", archive_requested_at=timezone.now())
        Classroom.objects.create(teacher=self.teacher, name="active")
        first = self.client.get(self.home)
        self.assertContains(first, "当前教学班（22）")
        self.assertContains(first, "data-room=", count=20)
        second = self.client.get(self.home, {"page": 2, "section": "rooms"})
        self.assertContains(second, "data-room=", count=1)
        self.assertNotContains(second, "<html")
        room = second.context["rooms"][0]
        self.assertNotContains(first, f'data-room="{room.name}"')
        page = self.client.post(reverse("class_archive", args=[room.pk]), {
            "action": "archive", "origin": "overview",
        }, follow=True)
        self.assertContains(page, "历史教学班（1）")
        self.assertNotContains(page, "data-next=")

    def test_password_change(self):
        self.client.force_login(self.admin)
        page = self.client.post(reverse("admin_password"), {
            "old_password": "example", "new_password1": "Example.test.776", "new_password2": "Example.test.776",
        }, follow=True)
        self.assertContains(page, "密码已修改")
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password("Example.test.776"))
