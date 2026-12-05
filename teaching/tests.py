from io import StringIO
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Case, Classroom, Enrollment, Publication, Task, Team
from .services import TEACHER_GROUP


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class DemoLoginTests(TestCase):
    def test_seeded_accounts_can_sign_in_to_different_workspaces(self):
        password = str(uuid4())
        with patch("teaching.management.commands.seed_demo.getpass", return_value=password):
            call_command("seed_demo", stdout=StringIO())
        response = self.client.post(reverse("login"), {
            "username": "demo_teacher", "password": password,
        }, follow=True)
        self.assertContains(response, "会计实训一班")
        self.assertNotContains(response, "会计实训二班")
        self.client.post(reverse("logout"))
        response = self.client.post(reverse("login"), {
            "username": "demo_student01", "password": password,
        }, follow=True)
        self.assertContains(response, "我的实训任务")
        self.assertNotContains(response, "创建班级")


class TeachingFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.teacher = users.create_user("teacher")
        cls.teacher.groups.add(Group.objects.create(name=TEACHER_GROUP))
        cls.other_teacher = users.create_user("other_teacher")
        cls.classroom = Classroom.objects.create(name="一班", teacher=cls.teacher)
        cls.other_classroom = Classroom.objects.create(name="二班", teacher=cls.other_teacher)
        cls.first_team = Team.objects.create(classroom=cls.classroom, name="第一组")
        cls.second_team = Team.objects.create(classroom=cls.classroom, name="第二组")
        cls.outside_team = Team.objects.create(classroom=cls.other_classroom, name="二班第一组")
        cls.students = [users.create_user(f"student{index}") for index in range(7)]
        for index, student in enumerate(cls.students[:6]):
            team = cls.first_team if index < 3 else cls.second_team
            Enrollment.objects.create(classroom=cls.classroom, student=student, team=team)
        Enrollment.objects.create(
            classroom=cls.other_classroom, student=cls.students[6], team=cls.outside_team
        )

    def publish_case(self, code, key=None):
        self.client.force_login(self.teacher)
        return self.client.post(reverse("publish", args=[self.classroom.pk]), {
            "case": Case.objects.get(code=code).pk,
            "request_key": key or uuid4(),
        })

    def test_teacher_creates_class_and_students_cannot(self):
        url = reverse("create_classroom")
        self.client.force_login(self.students[0])
        self.assertEqual(self.client.post(url, {"name": "未授权班级"}).status_code, 403)
        self.client.force_login(self.teacher)
        response = self.client.post(url, {"name": "新班级"})
        classroom = Classroom.objects.get(name="新班级")
        self.assertRedirects(response, reverse("classroom", args=[classroom.pk]))
        self.assertEqual(classroom.teacher, self.teacher)
        self.assertContains(self.client.get(response.url), "发布案例")

    def test_retrying_publication_creates_one_task_per_student_and_team(self):
        key = uuid4()
        self.assertEqual(self.publish_case("A01", key).status_code, 302)
        self.assertEqual(self.publish_case("A01", key).status_code, 302)
        self.assertEqual(self.publish_case("B01").status_code, 302)
        self.assertEqual(Publication.objects.count(), 2)
        self.assertEqual(Task.objects.filter(student__isnull=False).count(), 6)
        self.assertEqual(Task.objects.filter(team__isnull=False).count(), 2)

    def test_publish_rolls_back_when_a_group_is_incomplete(self):
        Enrollment.objects.filter(student=self.students[2]).delete()
        response = self.publish_case("B01")
        self.assertContains(response, "每个小组恰好有三名学生")
        self.assertFalse(Publication.objects.exists())

    def test_class_and_team_isolation_for_dashboard_details_and_post(self):
        self.publish_case("A01")
        self.publish_case("B01")
        individual = Task.objects.get(student=self.students[0])
        team = Task.objects.get(team=self.first_team)
        individual_url = reverse("task", args=[individual.pk])
        team_url = reverse("task", args=[team.pk])
        self.client.force_login(self.students[1])
        self.assertEqual(self.client.get(individual_url).status_code, 404)
        self.assertEqual(self.client.get(team_url).status_code, 200)
        for actor in (self.students[3], self.students[6], self.other_teacher):
            self.client.force_login(actor)
            self.assertNotContains(self.client.get(reverse("dashboard")), f'href="{team_url}"')
            self.assertEqual(self.client.get(team_url).status_code, 404)
            self.assertEqual(self.client.post(team_url, {
                "revision": 0, "action": "submit", "body": "越权提交"
            }).status_code, 404)
        self.assertFalse(team.events.exists())
        self.assertEqual(
            self.client.get(reverse("classroom", args=[self.classroom.pk])).status_code, 404
        )

    def test_teacher_cannot_add_a_student_to_a_foreign_team_or_unlock_a_published_group(self):
        self.client.force_login(self.teacher)
        url = reverse("add_enrollment", args=[self.classroom.pk])
        response = self.client.post(url, {"username": self.students[6].username, "team": self.outside_team.pk})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.classroom.enrollments.filter(student=self.students[6]).exists())
        self.publish_case("B01")
        response = self.client.post(url, {"username": self.students[6].username, "team": self.first_team.pk})
        self.assertContains(response, "本班学生的分组已锁定")
        self.assertFalse(self.classroom.enrollments.filter(student=self.students[6]).exists())

    def test_return_resubmit_and_approval_preserve_history_and_reject_stale_retries(self):
        Case.objects.create(code="TEXT", title="文本实训", instructions="文本作答",
                            mode=Case.Mode.INDIVIDUAL)
        self.publish_case("TEXT")
        student = self.students[0]
        task = Task.objects.get(student=student)
        url = reverse("task", args=[task.pk])

        def act(actor, action, revision, body=""):
            self.client.force_login(actor)
            return self.client.post(url, {"action": action, "revision": revision, "body": body}, follow=True)

        self.assertContains(act(self.teacher, "submit", 0, "教师代提交"), "不支持这项操作")
        self.assertContains(act(student, "submit", 0, "初稿"), "初稿")
        self.assertContains(act(student, "approve", 1), "不支持这项操作")
        self.assertContains(act(self.teacher, "return", 1), "须填写理由")
        self.assertContains(act(self.teacher, "return", 1, "补充账簿"), "补充账簿")
        self.assertContains(act(student, "submit", 0, "旧表单"), "任务已更新")
        act(student, "submit", 2, "已补交")
        response = act(self.teacher, "approve", 3, "通过验收")
        for text in ("初稿", "补充账簿", "已补交", "通过验收"):
            self.assertContains(response, text)
        task.refresh_from_db()
        self.assertEqual(task.status, Task.Status.APPROVED)
        self.assertEqual(task.revision, 4)
        self.assertEqual(list(task.events.values_list("actor", flat=True)),
                         [student.pk, self.teacher.pk, student.pk, self.teacher.pk])
