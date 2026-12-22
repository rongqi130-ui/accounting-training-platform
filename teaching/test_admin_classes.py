from uuid import uuid4

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Case, DynamicAssignment, DynamicSubmission, Enrollment, Publication, Task, Team
from .test_dynamic_training import fixture
from .test_teaching_publish import settings


class AdminClassTests(TestCase):
    def setUp(self):
        self.owner, self.other, self.student, _, self.room = fixture()
        self.admin = User.objects.create_superuser("admin")
        self.client.force_login(self.admin)
        self.url = reverse("admin_class", args=[self.room.pk])
        self.archive = reverse("class_archive", args=[self.room.pk])

    def test_batch(self):
        team = Team.objects.create(classroom=self.room, name="一组")
        self.room.enrollments.update(team=team)
        User.objects.create_user("new")
        User.objects.create_user("disabled", is_active=False)
        for bad in ("disabled", "admin", self.owner.username, "missing"):
            response = self.client.post(self.url, {"action": "enroll", "students": "new，" + bad})
            self.assertContains(response, "整批未添加")
            self.assertEqual(self.room.enrollments.count(), 2)
        response = self.client.post(self.url, {"action": "enroll", "students": "new new，final_student"}, follow=True)
        self.assertContains(response, "已添加 1 人")
        self.assertEqual(self.room.enrollments.filter(team=team).count(), 2)
        self.assertEqual(self.room.enrollments.count(), 3)

    def test_teacher(self):
        data = {"action": "teacher", "previous": self.owner.pk, "teacher": self.student.username}
        self.assertContains(self.client.post(self.url, data), "请填写已启用")
        data["teacher"] = self.other.username
        self.assertRedirects(self.client.post(self.url, data), self.url)
        self.assertContains(self.client.post(self.url, data), "已变更")
        self.room.refresh_from_db()
        self.assertEqual(self.room.teacher, self.other)
        for actor in (self.student, self.owner, self.other):
            self.client.force_login(actor)
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(self.client.post(self.url, data).status_code, 403)

    def test_grade_archive_restore(self):
        pub = Publication.objects.create(case=Case.objects.get(code="A01"), classroom=self.room, request_key=uuid4())
        assignment = DynamicAssignment.objects.create(publication=pub, **settings())
        task = Task.objects.create(publication=pub, student=self.student, status=Task.Status.APPROVED)
        for attempt, score in enumerate([93, 0], 1):
            event = task.events.create(actor=self.student, status=Task.Status.SUBMITTED)
            DynamicSubmission.objects.create(task=task, event=event, case_version=pub.case,
                request_key=uuid4(), attempt=attempt, snapshot={}, score=score)
        self.assertContains(self.client.get(self.url, {"tab": "grades"}), ">0.00<")
        assignment.mode = "practice"
        assignment.save()
        self.client.force_login(self.owner)
        self.client.post(self.archive, {"action": "request"})
        self.client.force_login(self.admin)
        self.client.post(self.archive, {"action": "archive"})
        self.assertContains(self.client.get(reverse("manage_classes"), {"tab": "history"}), self.url)
        self.assertNotContains(self.client.get(self.url), "添加到本班")
        for action in ("teacher", "enroll"):
            self.assertEqual(self.client.post(self.url, {"action": action}).status_code, 403)
        for action in ("restore", None):
            self.assertContains(self.client.get(self.url, {"tab": "grades", "q": "final_student"}), ">93.00<")
            if action:
                self.client.post(self.archive, {"action": action})
        self.assertContains(self.client.get(self.url), "添加到本班")

    def test_batches(self):
        pub = Publication.objects.create(case=Case.objects.get(code="A01"), classroom=self.room, request_key=uuid4())
        for i in range(19):
            Enrollment.objects.create(student=User.objects.create_user(f"user{i}"), classroom=self.room)
        for member in self.room.enrollments.all():
            Task.objects.create(publication=pub, student=member.student)
        for tab in ("students", "grades"):
            first = self.client.get(self.url, {"tab": tab})
            self.assertContains(first, "data-record=", count=20)
            second = self.client.get(self.url, {"tab": tab, "section": "records", "page": 2})
            guarded = self.client.get(self.url, {"tab": tab, "section": "records", "page": 2,
                                                 "after": first.context["page"].continuation})
            self.assertEqual(guarded.status_code, 200)
            self.assertEqual(list(guarded.context["page"]), list(second.context["page"]))
            self.assertContains(second, "data-record=", count=1)
            self.assertNotContains(second, "<html")
            self.assertNotContains(first, f'data-record="{second.context["page"][0].pk}"')

    def test_group_lookup(self):
        team = Team.objects.create(classroom=self.room, name="一组")
        self.room.enrollments.update(team=team)
        pub = Publication.objects.create(case=Case.objects.get(code="B01"), classroom=self.room, request_key=uuid4())
        Task.objects.create(publication=pub, team=team)
        result = self.client.get(self.url, {"tab": "grades", "q": "final_student"})
        self.assertContains(result, "小组：一组", count=1)
        self.assertContains(result, ">—<")
