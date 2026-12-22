from uuid import uuid4

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

from .models import Case, Classroom, Enrollment, Publication, Task
from .services import TEACHER_GROUP


class ClassroomManagementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher = User.objects.create_user("teacher")
        cls.teacher.groups.add(Group.objects.create(name=TEACHER_GROUP))
        cls.admin = User.objects.create_user("admin", is_superuser=True)
        cls.student = User.objects.create_user("student")
        cls.room = Classroom.objects.create(teacher=cls.teacher, name="一班")
        Enrollment.objects.create(student=cls.student, classroom=cls.room)
        cls.url = reverse("manage_classes")
        cls.action = reverse("class_archive", args=[cls.room.pk])

    def setUp(self):
        self.client.force_login(self.teacher)

    def test_round_trip(self):
        self.assertContains(self.client.get(self.url), "1 人")
        self.client.post(self.action, {"action": "request"})
        self.assertContains(self.client.get(self.url), "待确认归档")
        self.assertEqual(self.client.post(self.action, {"action": "archive"}).status_code, 403)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(self.url), "确认归档")
        self.assertContains(self.client.post(self.action, {"action": "archive"}, follow=True), "恢复教学班")
        self.client.force_login(self.teacher)
        self.assertNotContains(self.client.get(self.url), "一班")
        self.assertNotContains(self.client.get("/"), "一班")
        history = self.client.get(self.url, {"tab": "history"})
        self.assertContains(history, "一班")
        self.assertNotContains(history, "恢复教学班")
        self.assertEqual(self.client.get(reverse("classroom", args=[self.room.pk])).status_code, 404)
        self.client.force_login(self.admin)
        self.client.post(self.action, {"action": "restore"})
        self.assertContains(self.client.get(self.url), "一班")
        self.assertEqual(self.room.enrollments.count(), 1)

    def test_admin_approves_instead_of_requesting(self):
        self.client.force_login(self.admin)
        page = self.client.get(self.url)
        self.assertContains(page, "审批归档申请")
        self.assertNotContains(page, "申请归档")
        self.assertEqual(self.client.post(self.action, {"action": "request"}).status_code, 403)
        self.room.refresh_from_db()
        self.assertIsNone(self.room.archive_requested_at)
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get(self.url), "申请归档")
        self.client.post(self.action, {"action": "request"})
        self.client.force_login(self.admin)
        page = self.client.get(self.url)
        self.assertContains(page, "确认归档")
        self.assertContains(page, "驳回申请")
        self.assertNotContains(page, "撤销申请")

    def test_pending_recheck(self):
        self.client.post(self.action, {"action": "request"})
        pub = Publication.objects.create(classroom=self.room, case=Case.objects.get(code="A01"), request_key=uuid4())
        Task.objects.create(publication=pub, student=self.student)
        self.client.force_login(self.admin)
        self.assertContains(self.client.post(self.action, {"action": "archive"}, follow=True), "暂不能归档")
        self.client.post(self.action, {"action": "cancel"})
        self.room.refresh_from_db()
        self.assertIsNone(self.room.archived_at)
        self.assertIsNone(self.room.archive_requested_at)

    def test_scope_and_paging(self):
        Classroom.objects.create(name="外班",teacher=self.admin)
        for i in range(23):
            Classroom.objects.create(name=f"教学{i:02}",teacher=self.teacher)
        self.assertNotContains(self.client.get(self.url), "外班")
        first = self.client.get(self.url, {"q": "教学"})
        self.assertContains(first, 'data-next="2"')
        second = self.client.get(self.url, {"section":"rooms","page":2,"q":"教学"})
        self.assertEqual(len(second.context["rooms"]), 3)
        self.assertNotContains(second, "<header>")
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(self.url).status_code, 403)
