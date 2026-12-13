from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from .models import AccountingBook, CaseAssessment, Classroom, DynamicAssignment, Enrollment, PublishedCase, Task
from .reports.report_service import BALANCE, INCOME
from .teaching_publish import assign_case, check_case, initialize_student_book, publish_case
from .test_accounting_books import source_case, teacher


def settings():
    now = timezone.localtime()
    return {
        "mode": "assessment", "report_mode": "independent", "scoring_scheme": "case",
        "title": "月末动态实训", "instructions": "根据原始凭证登记业务。",
        "starts_at": now - timedelta(days=1), "ends_at": now + timedelta(days=1),
        "voucher_weight": 60, "report_weight": 40,
    }


def assign_data(classroom, case, **fields):
    data = {**settings(), **fields}
    return {"classroom": classroom.pk, "case": case.pk, "request_key": uuid4(),
            **{key: value.strftime("%Y-%m-%dT%H:%M") if key in ("starts_at", "ends_at") else value
               for key, value in data.items()}}


class TeachingPublishTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = teacher("publishing_teacher")
        cls.other = teacher("other_publishing_teacher")
        cls.student = get_user_model().objects.create_user("assigned_student")
        cls.second = get_user_model().objects.create_user("second_student")
        cls.outsider = get_user_model().objects.create_user("outside_student")
        cls.resource, cls.source = source_case(cls.owner)
        cls.classroom = Classroom.objects.create(name="合成班级", teacher=cls.owner)
        cls.foreign = Classroom.objects.create(name="其他教师班级", teacher=cls.other)
        for student in (cls.student, cls.second):
            Enrollment.objects.create(classroom=cls.classroom, student=student)

    def setUp(self):
        self.client.force_login(self.owner)
        self.release_url = reverse("resources:release_case", args=[self.resource.pk])

    def publish(self):
        return publish_case(self.owner, self.resource.pk, self.resource.revision)

    def assign(self, case, **updates):
        return assign_case(self.owner, self.classroom, case, uuid4(), **{**settings(), **updates})

    def test_publish_freezes_snapshot_and_report_results_and_replays(self):
        preview = self.client.get(self.release_url)
        self.assertContains(preview, "降级")
        self.assertContains(preview, "冻结并发布案例")
        data = {"revision": self.resource.revision, "standard_reports": {"closing": "999999.99"}}
        result = self.client.post(self.release_url, data)
        self.assertEqual(result.status_code, 302)
        self.assertEqual(self.client.post(self.release_url, data).url, result.url)
        release = PublishedCase.objects.get()
        assessment = release.version.content_snapshot.assessment
        self.assertEqual(assessment.scoring_rules["scope"], {"version": release.version_id})
        self.assertEqual(assessment.reference_answers, self.source.assessment.reference_answers)
        self.assertEqual(release.version.content_snapshot.document_attachments.count(), 1)
        self.assertTrue(release.standard_reports["trial_balance"]["balance"]["closing"]["balanced"])
        balance = release.standard_reports[BALANCE]
        self.assertTrue(balance["columns"][0]["available"])
        self.assertFalse(balance["columns"][1]["available"])
        self.assertIn("5100.00", [row["amounts"]["closing"] for row in balance["items"]])
        income = release.standard_reports[INCOME]
        self.assertIsNone(next(row["amounts"]["period"] for row in income["items"] if row["id"] == "IS_INTEREST_EXPENSE"))
        self.assertContains(self.client.get(result.url), "已发布")
        self.assertEqual(self.client.post(result.url, data).status_code, 405)
        self.assertEqual(self.client.post(reverse("resources:editor", args=[
            self.resource.pk, "company",
        ]), {"action": "save", "revision": self.resource.revision, "name": "修改后的草稿", "industry": "零售",
             "scope": "商品", "background": "教学", "period_start": "2026-12-01", "period_end": "2026-12-31"}).status_code, 302)
        self.assertEqual(self.client.post(self.release_url, data).url, result.url)
        self.resource.refresh_from_db()
        newer = self.publish()
        self.assertNotEqual(newer.pk, release.version_id)
        self.assertEqual(release.version.content_snapshot.company["name"], "模拟企业")
        self.assertEqual(newer.content_snapshot.company["name"], "修改后的草稿")

    def test_bad_voucher_dates_attachments_and_scoring_block_publication(self):
        assessment = self.source.assessment
        original = assessment.reference_answers
        key = self.source.transactions[0]["id"]
        entry = original[key]["entries"][0]
        entry["lines"][0]["debit"] = "99.00"
        assessment.save()
        response = self.client.post(self.release_url, {"revision": self.resource.revision})
        self.assertContains(response, "借贷不平衡", status_code=422)
        entry["lines"][0]["debit"] = "100.00"
        assessment.scoring_rules["weights"]["amount"] = "10"
        assessment.save()
        self.assertContains(self.client.get(self.release_url), "合计必须为 100%")
        assessment.scoring_rules["weights"]["amount"] = "40"
        assessment.save()
        business = self.source.transactions[0]
        business["date"] = "2026-11-30"
        self.source.save()
        self.assertContains(self.client.get(self.release_url), "不在有效会计期间")
        business["date"] = "2026-12-05"
        self.source.source_documents[0]["has_attachment"] = True
        self.source.save()
        self.source.document_attachments.all().delete()
        self.assertContains(self.client.get(self.release_url), "附件文件缺失")
        self.assertFalse(PublishedCase.objects.exists())

    def test_balanced_but_unmapped_case_is_blocked(self):
        resource, _ = source_case(self.owner, "UNMAPPED", debit_code="9999")
        url = reverse("resources:release_case", args=[resource.pk])
        self.assertContains(self.client.post(url, {"revision": resource.revision}), "未映射", status_code=422)
        self.assertFalse(PublishedCase.objects.exists())

    def test_legal_loss_is_informational(self):
        source = self.source
        source.accounts.append({"code": "6602", "name": "管理费用", "kind": "expense", "normal_side": "debit"})
        source.save(update_fields=["accounts"])
        assessment = source.assessment
        entry = next(iter(assessment.reference_answers.values()))["entries"][0]
        entry["lines"] = [{"account": "6602", "debit": "100.00"}, {"account": "1002", "credit": "100.00"}]
        assessment.save()
        _, diagnostics = check_case(self.owner, self.resource.pk)
        self.assertIn(("C14c", "notice"), {(row["code"], row["level"]) for row in diagnostics})
        reports = self.publish().teaching_release.standard_reports
        net_profit = next(row for row in reports[INCOME]["items"] if row["id"] == "IS_NET_PROFIT")
        self.assertEqual(net_profit["amounts"]["period"], "-100.00")

    def test_assignment_permission_configuration_and_replay(self):
        case = self.publish()
        endpoint = reverse("assign_dynamic")
        data = assign_data(self.classroom, case, voucher_weight="", report_weight="")
        for _ in range(2):
            self.assertRedirects(self.client.post(endpoint, data), reverse("classroom", args=[self.classroom.pk]))
        assignment = DynamicAssignment.objects.get()
        self.assertEqual((assignment.voucher_weight, assignment.report_weight), (60, 40))
        self.assertEqual(assignment.publication.case_id, case.pk)
        self.assertEqual(set(assignment.publication.tasks.values_list("student_id", flat=True)),
                         {self.student.pk, self.second.pk})
        self.assertEqual(self.client.post(endpoint, {**data, "title": "变更的任务"}).status_code, 400)
        self.assertEqual(self.client.post(endpoint, assign_data(self.foreign, case)).status_code, 400)
        self.assertEqual(self.client.post(endpoint, assign_data(self.classroom, case, report_weight="45")).status_code, 400)
        automatic = assign_data(self.classroom, case, report_mode="automatic")
        self.assertEqual(self.client.post(endpoint, automatic).status_code, 302)
        self.assertEqual(DynamicAssignment.objects.get(report_mode="automatic").report_weight, 0)
        custom = assign_data(self.classroom, case, voucher_weight="70", report_weight="30")
        self.assertEqual(self.client.post(endpoint, custom).status_code, 302)
        self.assertEqual(DynamicAssignment.objects.get(report_weight=30).voucher_weight, 70)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.release_url).status_code, 404)
        self.assertEqual(self.client.post(endpoint, data).status_code, 400)
        with self.assertRaises(PermissionDenied):
            assign_case(self.other, self.foreign, case, uuid4(), **settings())

    def test_student_allowlist_and_pinned_version_survive_new_release(self):
        first = self.publish()
        assignment = self.assign(first)
        task = assignment.publication.tasks.get(student=self.student)
        second_task = assignment.publication.tasks.get(student=self.second)
        self.source.company["background"] = "草稿新增的说明"
        self.source.save(update_fields=["company"])
        self.source.document_attachments.all().delete()
        draft_assessment = self.source.assessment
        draft_assessment.scoring_rules["weights"] = {"account": "50", "direction": "25", "amount": "25"}
        draft_assessment.save(update_fields=["scoring_rules"])
        self.resource.revision += 1
        self.resource.save(update_fields=["revision"])
        newer = self.publish()
        self.assertNotEqual(first.pk, newer.pk)
        self.assertEqual(first.content_snapshot.assessment.scoring_rules["weights"]["account"], "30.00")
        self.assertEqual(newer.content_snapshot.assessment.scoring_rules["weights"]["account"], "50")
        read = reverse("student_case", args=[task.pk])
        init = reverse("student_initialize_book", args=[task.pk])
        self.client.force_login(self.student)
        payload = self.client.get(read)
        self.assertEqual(payload.status_code, 200)
        self.assertIn("no-store", payload["Cache-Control"])
        self.assertEqual(payload.json()["case"]["id"], first.pk)
        self.assertEqual(payload.json()["materials"]["company"]["background"], "教学案例")
        for secret in ("reference_answers", "standard_reports", "scoring_rules", "scoring_scheme", "voucher_weight", "私有解析"):
            self.assertNotContains(payload, secret)
        document_url = payload.json()["materials"]["source_documents"][0]["attachment_url"]
        self.assertEqual(self.client.get(document_url).status_code, 200)
        created, replay = self.client.post(init), self.client.post(init)
        self.assertEqual((created.status_code, replay.status_code), (201, 200))
        self.assertEqual(created.json(), replay.json())
        book = AccountingBook.objects.get(student_task=task)
        self.assertEqual(book.source_version_id, first.pk)
        self.assertFalse(book.vouchers.exists())
        self.assertFalse(CaseAssessment.objects.filter(content=book.content_snapshot).exists())
        self.assertEqual(self.client.get(reverse("reports:income-statement", args=[book.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("student_case", args=[second_task.pk])).status_code, 404)
        for actor in (self.outsider, self.owner, self.other):
            self.client.force_login(actor)
            self.assertEqual(self.client.get(read).status_code, 404)
            self.assertEqual(self.client.post(init).status_code, 404)
            self.assertEqual(self.client.get(document_url).status_code, 404)

    def test_student_start_time_and_empty_class_assignment_rollback(self):
        version = self.publish()
        now = timezone.now()
        assignment = self.assign(version, starts_at=now + timedelta(hours=1), ends_at=now + timedelta(hours=2))
        task = assignment.publication.tasks.get(student=self.student)
        self.client.force_login(self.student)
        self.assertEqual(self.client.post(reverse("student_initialize_book", args=[task.pk])).status_code, 409)
        self.assertFalse(AccountingBook.objects.filter(student_task=task).exists())
        empty = Classroom.objects.create(name="空班级", teacher=self.owner)
        with self.assertRaisesMessage(ValidationError, "请先添加学生"):
            assign_case(self.owner, empty, version, uuid4(), **settings())
        self.assertFalse(empty.publications.exists())


class ConcurrentTeachingPublishTests(TransactionTestCase):
    def race(self, action):
        ready = Barrier(2)

        def execute():
            close_old_connections()
            try:
                ready.wait(timeout=10)
                return action().pk
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = [pool.submit(execute) for _ in range(2)]
            self.assertEqual(first.result(timeout=25), second.result(timeout=25))

    def test_simultaneous_release_assignment_and_book_replay(self):
        owner = teacher("concurrent_teacher")
        student = get_user_model().objects.create_user("concurrent_student")
        resource, _ = source_case(owner)
        classroom = Classroom.objects.create(name="并发班级", teacher=owner)
        Enrollment.objects.create(classroom=classroom, student=student)
        self.race(lambda: publish_case(owner, resource.pk, resource.revision))
        version = PublishedCase.objects.get().version
        key, configuration = uuid4(), settings()
        self.race(lambda: assign_case(owner, classroom, version, key, **configuration))
        task = Task.objects.get(publication__classroom=classroom)
        self.race(lambda: initialize_student_book(student, task.pk)[0])
        self.assertEqual(AccountingBook.objects.filter(student_task=task).count(), 1)
