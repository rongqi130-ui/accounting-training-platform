from uuid import uuid4

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

from .models import Case, Classroom, Enrollment, Publication, Task
from .services import TEACHER_GROUP


class DashboardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher = User.objects.create_user("teacher")
        cls.teacher.groups.add(Group.objects.create(name=TEACHER_GROUP))
        cls.student = User.objects.create_user("student")
        cls.url = reverse("dashboard")
        case = Case.objects.get(code="A01")
        for index in range(23):
            room = Classroom.objects.create(teacher=cls.teacher, name=f"教学班{index:02}")
            Enrollment.objects.create(student=cls.student, classroom=room)
            publication = Publication.objects.create(case=case, classroom=room, request_key=uuid4())
            Task.objects.create(student=cls.student, publication=publication)

    def test_batches(self):
        for user in (self.teacher, self.student):
            self.client.force_login(user)
            first = self.client.get(self.url)
            for section in ("classrooms", "tasks"):
                second = self.client.get(self.url, {"section": section, "page": 2})
                self.assertEqual(len(first.context[section]), 20)
                self.assertEqual(len(second.context[section]), 3)
                self.assertEqual(len(set(first.context[section]) | set(second.context[section])), 23)
                self.assertNotContains(second, "<header>")
                self.assertNotContains(second, "data-next=")

    def test_student_class_filter(self):
        self.client.force_login(self.student)
        room = Classroom.objects.first()
        page = self.client.get(self.url, {"classroom": room.pk})
        self.assertEqual(len(page.context["tasks"]), 1)
        self.assertEqual(page.context["tasks"][0].publication.classroom, room)
        other = Classroom.objects.create(teacher=self.teacher, name="其他班")
        self.assertEqual(self.client.get(self.url, {"classroom": other.pk}).status_code, 404)
