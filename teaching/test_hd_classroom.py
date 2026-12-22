from uuid import uuid4

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Case, Enrollment, Team
from .services import publish_tasks
from .test_dynamic_training import fixture


class ClassroomDetailTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner, cls.foreign, cls.student, _, cls.room = fixture()
        cls.url = reverse("classroom", args=[cls.room.pk])
        cls.team = Team.objects.create(classroom=cls.room, name="一组")
        for i in range(23):
            student = User.objects.create_user(f"member{i:02}")
            Enrollment.objects.create(student=student, classroom=cls.room, team=cls.team)
        publish_tasks(cls.room, Case.objects.get(code="A01"), uuid4())

    def setUp(self):
        self.client.force_login(self.owner)

    def test_paged_filters(self):
        for tab in ("students", "review", "grades"):
            params = {"tab": tab, "q": "member"}
            if tab == "students":
                params["team"] = self.team.pk
            page = self.client.get(self.url, params)
            self.assertContains(page, 'data-next="2"')
            rest = self.client.get(self.url, {**params, "section": "detail", "page": 2})
            self.assertNotContains(rest, "<header>")
            self.assertEqual(len(rest.context["rows"]), 3)
            self.assertEqual(len(set(page.context["rows"]) | set(rest.context["rows"])), 23)
        self.assertContains(self.client.get(self.url, {"tab": "teams"}), "23 人")
        self.assertContains(self.client.get(self.url, {"tab": "publish"}), "布置动态实训")

    def test_team_filter_and_errors(self):
        page = self.client.get(self.url, {"tab":"students", "team":self.team.pk})
        self.assertEqual(page.context["rows"].paginator.count, 23)
        error = self.client.post(reverse("add_team", args=[self.room.pk]), {"name":self.team.name})
        self.assertContains(error, "该班已存在同名小组")
        self.assertEqual(error.context["tab"], "teams")
        self.assertContains(self.client.get(self.url, {"tab":"grades"}), "不计分")

    def test_access(self):
        for user in (self.foreign, self.student):
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url, {"tab":"grades","section":"detail"}).status_code, 404)
