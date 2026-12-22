from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client, TestCase
from django.urls import reverse

from practice.models import PracticeAttempt

from .models import Case, CaseAssessment, CaseCategory, CaseContent, CaseResource, Classroom, Enrollment, Publication, Task
from .services import TEACHER_GROUP, publish_tasks


class ResourceCenterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        group = Group.objects.create(name=TEACHER_GROUP)
        cls.teacher = users.create_user("resource-teacher")
        cls.other = users.create_user("other-resource-teacher")
        cls.teacher.groups.add(group)
        cls.other.groups.add(group)
        cls.student = users.create_user("resource-student")
        cls.classroom = Classroom.objects.create(name="会计班", teacher=cls.teacher)
        Enrollment.objects.create(classroom=cls.classroom, student=cls.student)
        cls.category = CaseCategory.objects.create(creator=cls.teacher, name="我的期末练习")
        cls.foreign_category = CaseCategory.objects.create(creator=cls.other, name="别人的私有分类")

    def setUp(self):
        self.client.force_login(self.teacher)

    def route(self, name, pk=None):
        return reverse("resources:" + name, args=() if pk is None else (pk,))

    def payload(self, **overrides):
        return {
            "code": "ac-01", "title": "期末综合案例", "description": "复习试算平衡表",
            "objectives": "核对本期发生额", "difficulty": "intermediate", "course": "基础会计",
            "category": self.category.pk, "mode": Case.Mode.INDIVIDUAL, **overrides,
        }

    def create_draft(self, **overrides):
        response = self.client.post(self.route("create"), self.payload(**overrides))
        resource = CaseResource.objects.get(creator=self.teacher, code=self.payload(**overrides)["code"].upper())
        self.assertRedirects(response, self.route("detail", resource.pk))
        return resource

    def test_teacher_navigation_and_builtin_entries(self):
        index = self.route("index")
        self.assertContains(self.client.get(reverse("dashboard")), "教学资源中心")
        response = self.client.get(index)
        self.assertSetEqual({item.code for item in response.context["page"]}, {"A01", "B01"})
        self.assertEqual(dict(response.context["statistics"]), {"内置可用": 2, "草稿": 0, "已归档": 0})
        a01 = Case.objects.get(code="A01", version=1)
        self.assertEqual(a01.resource.category.system_key, "basic")
        self.assertContains(self.client.get(self.route("detail", a01.resource_id)), "第 1 版")
        self.assertEqual(Client().get(index).status_code, 302)
        self.client.force_login(self.student)
        self.assertNotContains(self.client.get(reverse("dashboard")), "教学资源中心")
        self.assertEqual(self.client.get(index).status_code, 403)
        self.assertEqual(self.client.get(self.route("detail", a01.resource_id)).status_code, 403)

    def test_create_sets_owner_status_and_keeps_case_metadata_only(self):
        resource = self.create_draft(creator=self.other.pk, status="builtin")
        self.assertEqual(resource.creator, self.teacher)
        self.assertEqual(resource.status, CaseResource.Status.DRAFT)
        self.assertEqual(resource.code, "AC-01")
        self.assertEqual(resource.category, self.category)
        self.assertIsNotNone(resource.created_at)
        self.assertFalse(resource.versions.exists())
        self.assertFalse(Case.objects.filter(code=resource.code).exists())
        self.assertFalse(CaseContent.objects.filter(draft=resource).exists())
        response = self.client.get(self.route("detail", resource.pk))
        for text in ("期末综合案例", "复习试算平衡表", "核对本期发生额", "中级", "基础会计", "resource-teacher"):
            self.assertContains(response, text)

    def test_edit_updates_metadata_and_rejects_stale_revision(self):
        resource = self.create_draft()
        edit = self.route("edit", resource.pk)
        payload = self.payload(revision=0, title="更新的标题", description="更新的简介")
        self.assertRedirects(self.client.post(edit, payload), self.route("detail", resource.pk))
        response = self.client.post(edit, {**payload, "title": "陈旧标题"})
        self.assertContains(response, "草稿已更新或归档", status_code=409)
        resource.refresh_from_db()
        self.assertEqual((resource.title, resource.description, resource.revision), ("更新的标题", "更新的简介", 1))

    def test_copy_makes_independent_draft_and_private_content_records(self):
        resource = self.create_draft()
        content = CaseContent.objects.create(draft=resource, company={"name": "本测试专用数据"})
        assessment = CaseAssessment.objects.create(
            content=content, reference_answers={"entry": "PRIVATE-ANSWER"}, scoring_rules={"rule": "PRIVATE-RULE"},
        )
        response = self.client.post(self.route("copy", resource.pk))
        duplicate = self.teacher.case_resources.exclude(pk=resource.pk).get()
        self.assertRedirects(response, self.route("edit", duplicate.pk))
        self.assertNotEqual(duplicate.code, resource.code)
        self.assertEqual(duplicate.title, resource.title + "（副本）")
        self.assertEqual(duplicate.objectives, resource.objectives)
        self.assertEqual(duplicate.status, CaseResource.Status.DRAFT)
        self.assertFalse(duplicate.versions.exists())
        self.assertNotEqual(duplicate.draft_content.pk, content.pk)
        self.assertEqual(duplicate.draft_content.company, content.company)
        self.assertEqual(duplicate.draft_content.assessment.reference_answers, assessment.reference_answers)
        self.assertEqual(duplicate.draft_content.assessment.scoring_rules, assessment.scoring_rules)
        self.assertNotContains(self.client.get(self.route("detail", duplicate.pk)), "PRIVATE-ANSWER")
        self.assertNotContains(self.client.get(self.route("edit", duplicate.pk)), "PRIVATE-RULE")

    def test_archiving_keeps_retrievable_case_and_disables_mutations(self):
        resource = self.create_draft()
        archive = self.route("archive", resource.pk)
        detail = self.route("detail", resource.pk)
        self.assertEqual(self.client.get(archive).status_code, 405)
        self.assertRedirects(self.client.post(archive), detail)
        self.assertRedirects(self.client.post(archive), detail)
        resource.refresh_from_db()
        self.assertEqual((resource.status, resource.revision), (CaseResource.Status.ARCHIVED, 1))
        self.assertNotContains(self.client.get(detail), "保存草稿")
        self.assertEqual(self.client.get(self.route("edit", resource.pk)).status_code, 404)
        self.assertEqual(self.client.post(self.route("copy", resource.pk)).status_code, 404)
        archived = self.client.get(self.route("index"), {"status": "archived"})
        self.assertEqual(list(archived.context["page"]), [resource])

    def test_category_create_rename_archive_and_activate(self):
        response = self.client.post(self.route("categories"), {"name": "Personal accounts"})
        self.assertRedirects(response, self.route("categories"))
        category = CaseCategory.objects.get(creator=self.teacher, name="Personal accounts")
        duplicate = self.client.post(self.route("categories"), {"name": "PERSONAL ACCOUNTS"})
        self.assertContains(duplicate, "已有同名分类")
        self.assertRedirects(self.client.post(self.route("category_edit", category.pk), {"name": "改名后分类"}),
                             self.route("categories"))
        resource = self.create_draft(category=category.pk)
        status = self.route("category_status", category.pk)
        self.assertRedirects(self.client.post(status, {"status": "archive"}), self.route("categories"))
        resource.refresh_from_db()
        self.assertTrue(resource.category.archived)
        self.assertContains(self.client.get(self.route("detail", resource.pk)), "改名后分类")
        rejected = self.client.post(self.route("create"), self.payload(code="NEW", category=category.pk))
        self.assertIn("category", rejected.context["form"].errors)
        self.assertRedirects(self.client.post(self.route("edit", resource.pk), self.payload(
            category=category.pk, revision=0,
        )), self.route("detail", resource.pk))
        self.client.post(self.route("copy", resource.pk))
        self.assertEqual(self.teacher.case_resources.exclude(pk=resource.pk).get().category, category)
        self.assertRedirects(self.client.post(status, {"status": "activate"}), self.route("categories"))
        category.refresh_from_db()
        self.assertFalse(category.archived)

    def test_search_and_pagination_preserve_scoped_category_and_status(self):
        one = self.create_draft()
        CaseResource.objects.bulk_create([
            CaseResource(creator=self.teacher, category=self.category, code=f"M{i:02}", title="期末练习",
                         mode=Case.Mode.INDIVIDUAL) for i in range(23)
        ])
        CaseResource.objects.create(creator=self.other, category=self.foreign_category, code="AC-01",
                                    title="期末私有案例", mode=Case.Mode.INDIVIDUAL)
        index = self.route("index")
        filters = {"q": "期末", "category": self.category.pk, "status": "draft"}
        first = self.client.get(index, filters)
        self.assertEqual(first.context["page"].paginator.count, 24)
        self.assertEqual(len(first.context["page"]), 20)
        self.assertContains(first, f"category={self.category.pk}&amp;status=draft&amp;page=2")
        second = self.client.get(index, {**filters, "page": 2})
        self.assertIn(one, list(second.context["page"]))
        fragment = self.client.get(index, {**filters, "page": 2, "section": "resources"})
        self.assertNotContains(fragment, "<header>")
        self.assertContains(fragment, f'data-preview="case-{one.pk}"')
        self.assertEqual(len(fragment.context["page"]), 4)
        guarded = self.client.get(index, {**filters, "page": 2, "section": "resources",
                                          "after": first.context["page"].continuation})
        self.assertEqual(guarded.status_code, 200)
        self.assertEqual(list(guarded.context["page"]), list(fragment.context["page"]))
        self.assertNotContains(fragment, 'data-next=')
        self.assertNotContains(second, "期末私有案例")
        self.assertContains(self.client.get(index, {"q": "试算平衡表"}), one.title)
        self.assertEqual(list(self.client.get(index, {"q": "AC-01"}).context["page"]), [one])

    def test_category_batches_only_show_visible_categories(self):
        for i in range(23):
            CaseCategory.objects.create(creator=self.teacher, name=f"分类{i:02}")
        url = self.route("categories")
        first = self.client.get(url)
        second = self.client.get(url, {"page": 2, "section": "categories"})
        self.assertEqual(len(first.context["categories"]), 20)
        self.assertContains(first, 'data-next="2"')
        self.assertNotContains(second, "<header>")
        self.assertNotContains(second, self.foreign_category.name)
        self.assertFalse(set(first.context["categories"]) & set(second.context["categories"]))

    def test_teachers_cannot_read_modify_copy_or_archive_other_creators_resources(self):
        resource = self.create_draft()
        self.client.force_login(self.other)
        for name in ("detail", "edit"):
            self.assertEqual(self.client.get(self.route(name, resource.pk)).status_code, 404)
        for name in ("edit", "copy", "archive"):
            self.assertEqual(self.client.post(self.route(name, resource.pk), self.payload()).status_code, 404)
        self.assertEqual(self.client.get(self.route("category_edit", self.category.pk)).status_code, 404)
        self.assertEqual(self.client.post(self.route("category_status", self.category.pk), {
            "status": "archive",
        }).status_code, 404)
        forged = self.client.post(self.route("create"), self.payload())
        self.assertIn("category", forged.context["form"].errors)
        self.assertNotContains(self.client.get(self.route("index")), resource.title)
        self.assertFalse(self.other.case_resources.exists())

    def test_builtin_entries_and_categories_are_read_only(self):
        resource = CaseResource.objects.get(code="A01", creator=None)
        for name in ("edit", "copy", "archive"):
            self.assertEqual(self.client.post(self.route(name, resource.pk), self.payload()).status_code, 404)
        for name in ("category_edit", "category_status"):
            self.assertEqual(self.client.post(self.route(name, resource.category_id), {
                "name": "试图改名", "status": "archive",
            }).status_code, 404)

    def test_teacher_operations_require_csrf_and_students_cannot_read_assessment(self):
        draft = self.create_draft()
        content = CaseContent.objects.create(draft=draft)
        CaseAssessment.objects.create(content=content, reference_answers={"entry": "PRIVATE-ANSWER"})
        checked = Client(enforce_csrf_checks=True)
        checked.force_login(self.teacher)
        self.assertEqual(checked.post(self.route("copy", draft.pk)).status_code, 403)
        self.client.force_login(self.student)
        deny = self.client.get(self.route("detail", draft.pk))
        self.assertNotContains(deny, "PRIVATE-ANSWER", status_code=403)
        self.assertEqual(self.client.post(self.route("create"), self.payload()).status_code, 403)
        self.assertEqual(self.client.post(self.route("archive", draft.pk)).status_code, 403)

    def test_unreleased_case_cannot_be_published_through_classroom_or_service(self):
        draft = self.create_draft()
        case = Case.objects.create(
            code="PRIVATE", title=draft.title, instructions=draft.description,
            mode=draft.mode, resource=draft,
        )
        response = self.client.get(reverse("classroom", args=[self.classroom.pk]))
        self.assertNotIn(case, response.context["publish_form"].fields["case"].queryset)
        self.client.post(reverse("publish", args=[self.classroom.pk]), {"case": case.pk, "request_key": uuid4()})
        self.assertFalse(Publication.objects.filter(case=case).exists())
        with self.assertRaises(ValidationError):
            publish_tasks(self.classroom, case, uuid4())
        self.assertFalse(Task.objects.exists())
        self.assertEqual(self.client.get(self.route("edit", draft.pk)).status_code, 404)

    def test_builtin_statistics_use_teachers_own_classes_and_history_keeps_case_version(self):
        case = Case.objects.get(code="A01", version=1)
        snapshot = (case.pk, case.version, case.title, case.instructions, case.mode)
        other_class = Classroom.objects.create(name="另一位老师的班级", teacher=self.other)
        Enrollment.objects.create(classroom=other_class, student=self.student)
        publish_tasks(self.classroom, case, uuid4())
        publish_tasks(other_class, case, uuid4())
        resource = self.create_draft()
        self.client.post(self.route("archive", resource.pk))
        b01 = Case.objects.get(code="B01", version=1)
        publish_form = self.client.get(reverse("classroom", args=[self.classroom.pk])).context["publish_form"]
        self.assertIn(b01, publish_form.fields["case"].queryset)
        details = self.client.get(self.route("detail", case.resource_id))
        self.assertEqual((details.context["publication_count"], details.context["task_count"]), (1, 1))
        assigned = Task.objects.get(publication__classroom=self.classroom)
        self.client.force_login(self.student)
        self.assertContains(self.client.get(reverse("task", args=[assigned.pk])), case.title)
        self.client.post(reverse("practice:start", args=[case.pk]))
        attempt = PracticeAttempt.objects.get(student=self.student)
        self.assertEqual(attempt.case_id, case.pk)
        case.refresh_from_db()
        self.assertEqual((case.pk, case.version, case.title, case.instructions, case.mode), snapshot)

    def test_content_has_one_draft_or_version_parent(self):
        resource = self.create_draft()
        case = Case.objects.get(code="A01", version=1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            CaseContent.objects.create(draft=resource, version=case)
        with self.assertRaises(IntegrityError), transaction.atomic():
            CaseContent.objects.create()
        snapshot = CaseContent.objects.create(version=case)
        self.assertEqual(case.content_snapshot, snapshot)
