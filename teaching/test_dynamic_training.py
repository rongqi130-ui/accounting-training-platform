from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, ROUND_HALF_UP
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import close_old_connections
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from .dynamic_training import reports_for_book, return_to_student, save_report, submission_for_grade, submit
from .dynamic_vouchers import create_voucher
from .models import Classroom, DynamicSubmission, Enrollment
from .scoring_rules import default_rules
from .student_access import StudentBookAccess
from .teaching_publish import assign_case, initialize_student_book, publish_case
from .test_accounting_books import source_case, teacher
from .test_teaching_publish import settings


def fixture():
    owner, foreign = teacher("final_teacher"), teacher("foreign_final_teacher")
    student = get_user_model().objects.create_user("final_student")
    other = get_user_model().objects.create_user("other_final_student")
    classroom = Classroom.objects.create(teacher=owner, name="合成班级")
    for account in (student, other):
        Enrollment.objects.create(classroom=classroom, student=account)
    return owner, foreign, student, other, classroom


def post_voucher(student, book, business, number, amount="100.00", accounts=("1002", "4001")):
    return create_voucher(StudentBookAccess(student), book.pk, uuid4(), {
        "number": number, "date": business["date"], "business_id": business["id"], "memo": "合成凭证",
        "lines": [{"account": accounts[0], "debit": amount}, {"account": accounts[1], "credit": amount}],
    }, ready=True)


def calculated_amounts(student, book):
    _, reports = reports_for_book(student, book)
    return {
        f'{row["id"]}.{key}': value for report in reports.values() for row in report["items"]
        for key, value in row["amounts"].items() if value is not None
    }


def weighted(voucher, report, assignment):
    return ((voucher * assignment.voucher_weight + report * assignment.report_weight) / 100).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP,
    )


class DynamicTrainingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner, cls.foreign, cls.student, cls.other, cls.classroom = fixture()
        cls.resource, cls.source = source_case(cls.owner, code="A01")

    def assignment(self, case=None, **updates):
        case = case or publish_case(self.owner, self.resource.pk, self.resource.revision)
        assignment = assign_case(self.owner, self.classroom, case, uuid4(), **{**settings(), **updates})
        task = assignment.publication.tasks.get(student=self.student)
        book, _ = initialize_student_book(self.student, task.pk)
        return assignment, task, book

    def assess(self, task, book, amounts=None):
        revision = save_report(self.student, task.pk, task.revision,
                               calculated_amounts(self.student, book) if amounts is None else amounts)
        return submit(self.student, task.pk, revision, uuid4())

    def test_all_correct_and_legacy_a01_endpoint_is_inaccessible(self):
        assignment, task, book = self.assignment(voucher_weight=73, report_weight=27)
        post_voucher(self.student, book, self.source.transactions[0], "JZ-1")
        result = self.assess(task, book)
        self.assertEqual((result.voucher_score, result.report_score, result.score), (100, 100, 100), result.grading)
        self.assertEqual(result.snapshot["config"]["voucher_weight"], 73)
        self.assertEqual(result.snapshot["standard_reports"]["balance_sheet"]["items"][0]["amounts"]["closing"], "5100.00")
        self.assertEqual(result.snapshot["derived_reports"]["balance_sheet"]["items"][0]["amounts"]["closing"], "5100.00")
        scoped = Client()
        scoped.force_login(self.student)
        self.assertEqual(scoped.get(reverse("basic_accounting:edit", args=[task.pk])).status_code, 404)
        review = reverse("teacher_dynamic_submission", args=[task.pk, 1])
        self.assertEqual(scoped.get(review).status_code, 404)
        own_review = reverse("student_dynamic_submission", args=[task.pk, 1])
        self.assertContains(scoped.get(own_review), "考核结束后显示成绩")
        self.assertNotContains(scoped.get(own_review), "本人账套应有金额")
        self.assertNotContains(scoped.get(own_review), "冻结标准金额")
        scoped.force_login(self.other)
        self.assertEqual(scoped.get(own_review).status_code, 404)
        scoped.force_login(self.foreign)
        self.assertEqual(scoped.get(review).status_code, 404)
        scoped.force_login(self.owner)
        self.assertContains(scoped.get(review), "本人账套应有金额")
        self.assertEqual(assignment.publication.case_id, result.case_version_id)

    def test_correct_report_follows_wrong_voucher_without_repeat_penalty(self):
        assignment, task, book = self.assignment(voucher_weight=73, report_weight=27)
        post_voucher(self.student, book, self.source.transactions[0], "JZ-1", "90.00")
        result = self.assess(task, book)
        rules = assignment.publication.case.content_snapshot.assessment.scoring_rules
        expected = Decimal(rules["weights"]["account"]) + Decimal(rules["weights"]["direction"])
        self.assertEqual(result.voucher_score, expected)
        self.assertEqual(result.report_score, 100)
        self.assertEqual(result.score, weighted(expected, Decimal(100), assignment))
        self.assertNotEqual(result.snapshot["standard_reports"]["balance_sheet"]["items"][0]["amounts"],
                            result.snapshot["derived_reports"]["balance_sheet"]["items"][0]["amounts"])

    def test_report_error_is_independent_of_full_voucher_score(self):
        assignment, task, book = self.assignment()
        post_voucher(self.student, book, self.source.transactions[0], "JZ-1")
        amounts = calculated_amounts(self.student, book)
        amounts["BS_CASH.closing"] = "5099.99"
        result = self.assess(task, book, amounts)
        weights = assignment.report_scoring
        expected = (100 - Decimal(weights["accuracy"]) / len(amounts)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        self.assertEqual(result.voucher_score, 100)
        self.assertEqual(result.report_score, expected)
        self.assertEqual(result.score, weighted(Decimal(100), expected, assignment))
        self.assertEqual(result.grading["reports"]["reasons"][0]["item"], "货币资金")

    def test_omission_and_duplicate_deduct_voucher_score_and_splits_do_not(self):
        business = self.source.transactions[0]
        for values, target in (([], 0), (["100.00", "100.00"], 60), (["40.00", "60.00"], 100)):
            with self.subTest(values=values):
                assignment, task, book = self.assignment()
                for index, amount in enumerate(values, 1):
                    post_voucher(self.student, book, business, f"JZ-{index}", amount)
                result = self.assess(task, book)
                rules = assignment.publication.case.content_snapshot.assessment.scoring_rules
                expected = 100 - Decimal(rules["weights"]["amount"]) if len(values) > 1 and values[0] == values[1] else target
                self.assertEqual(result.voucher_score, expected)
                self.assertEqual(result.report_score, 100)

    def closing_case(self):
        self.source.accounts.extend([
            {"code": "6001", "name": "主营业务收入", "kind": "income", "normal_side": "credit"},
            {"code": "4103", "name": "本年利润", "kind": "equity", "normal_side": "credit"},
        ])
        revenue = self.source.transactions[0]
        closing = {**revenue, "id": str(uuid4()), "number": "YW-002", "description": "结转本期利润", "date": "2026-12-31"}
        self.source.transactions.append(closing)
        original = self.source.source_documents[0]
        self.source.source_documents.append({
            **original, "has_attachment": False, "id": str(uuid4()), "business_id": closing["id"],
            "fields": {**original["fields"], "number": "RCPT-2", "date": closing["date"]},
        })
        self.source.save()
        assessment = self.source.assessment
        assessment.reference_answers[revenue["id"]]["entries"][0]["lines"][1]["account"] = "6001"
        assessment.reference_answers[closing["id"]] = {"explanation": "期末结转", "entries": [{
            "id": str(uuid4()), "memo": "期末结转",
            "lines": [{"account": "6001", "debit": "100.00"}, {"account": "4103", "credit": "100.00"}],
        }]}
        assessment.scoring_rules = default_rules(self.source)
        assessment.save()
        return revenue, closing

    def test_closing_valid_corrections_and_batched_closing(self):
        revenue, closing = self.closing_case()
        _, task, book = self.assignment()
        post_voucher(self.student, book, revenue, "JZ-1", accounts=("1002", "6001"))
        post_voucher(self.student, book, closing, "JZ-2", "60.00", ("6001", "4103"))
        post_voucher(self.student, book, closing, "JZ-3", "60.00", ("4103", "6001"))
        post_voucher(self.student, book, closing, "JZ-4", "70.00", ("6001", "4103"))
        post_voucher(self.student, book, closing, "JZ-5", "30.00", ("6001", "4103"))
        result = self.assess(task, book)
        self.assertEqual(result.score, 100, result.grading)
        income = result.snapshot["derived_reports"]["income_statement"]
        self.assertIn("C06d", {row["code"] for row in income["checks"]})
        self.assertIn("C06b", {row["code"] for row in income["checks"]})

    def test_student_invalid_closing_reduces_scores_without_voiding_the_submission(self):
        revenue, closing = self.closing_case()
        _, task, book = self.assignment()
        post_voucher(self.student, book, revenue, "JZ-1", accounts=("1002", "6001"))
        post_voucher(self.student, book, closing, "JZ-2", "120.00", ("6001", "4103"))
        result = self.assess(task, book)
        self.assertLess(result.voucher_score, 100)
        self.assertLess(result.report_score, 100)
        self.assertIsNotNone(result.score)
        self.assertTrue(any(row["code"] == "C06a" and row["owner"] == "student"
                            for row in result.grading["reports"]["reasons"]))

    def test_legal_loss_and_annual_columns(self):
        self.source.accounts.append({"code": "6602", "name": "管理费用", "kind": "expense", "normal_side": "debit"})
        self.source.save(update_fields=["accounts"])
        assessment = self.source.assessment
        entry = next(iter(assessment.reference_answers.values()))["entries"][0]
        entry["lines"] = [{"account": "6602", "debit": "100.00"}, {"account": "1002", "credit": "100.00"}]
        assessment.save()
        _, task, book = self.assignment()
        post_voucher(self.student, book, self.source.transactions[0], "JZ-1", accounts=("6602", "1002"))
        result = self.assess(task, book)
        self.assertEqual(result.snapshot["amounts"]["IS_NET_PROFIT.period"], "-100.00")
        self.assertEqual(result.score, 100)
        self.assertEqual(len(result.grading["reports"]["omitted"]), 2)
        self.assertNotIn("IS_NET_PROFIT.ytd", result.snapshot["amounts"])

    def test_january_opening_and_cumulative_columns_are_scored_when_available(self):
        self.source.company["period_start"] = "2026-01-01"
        self.source.save(update_fields=["company"])
        _, task, book = self.assignment()
        scoped = Client()
        scoped.force_login(self.student)
        page = reverse("student_report_draft", args=[task.pk])
        self.assertContains(scoped.get(page), 'name="BS_CASH.year_opening"')
        self.assertNotContains(scoped.get(page), 'name="IS_NET_PROFIT.ytd"')
        post_voucher(self.student, book, self.source.transactions[0], "JZ-1")
        self.assertContains(scoped.get(page), 'name="IS_NET_PROFIT.ytd"')
        amounts = calculated_amounts(self.student, book)
        amounts["IS_NET_PROFIT.ytd"] = "1.00"
        result = self.assess(task, book, amounts)
        self.assertEqual(result.voucher_score, 100)
        self.assertLess(result.report_score, 100)
        self.assertTrue(any(row.get("column") == "本年累计金额" for row in result.grading["reports"]["reasons"]))

    def test_teacher_and_system_errors_store_null_scores_and_attribution(self):
        for owner in ("teacher", "system"):
            with self.subTest(owner=owner):
                assignment, task, book = self.assignment()
                post_voucher(self.student, book, self.source.transactions[0], "JZ-1")
                amounts = calculated_amounts(self.student, book)
                if owner == "teacher":
                    assessment = assignment.publication.case.content_snapshot.assessment
                    assessment.scoring_rules["weights"]["amount"] = "99.00"
                    assessment.save(update_fields=["scoring_rules"])
                    result = self.assess(task, book, amounts)
                else:
                    with (patch("teaching.dynamic_training.calculate_reports", side_effect=RuntimeError("synthetic")),
                          self.assertLogs("teaching.dynamic_training", "ERROR")):
                        result = self.assess(task, book, amounts)
                self.assertIsNone(result.score)
                self.assertEqual(result.grading["reasons"][0]["owner"], owner)

    def test_assessment_http_no_answers_and_automatic_uses_voucher_only(self):
        _, task, book = self.assignment()
        scoped = Client(enforce_csrf_checks=True)
        scoped.force_login(self.student)
        entry = reverse("student_report_draft", args=[task.pk])
        page = scoped.get(entry)
        self.assertContains(page, 'name="BS_CASH.closing"')
        self.assertNotContains(page, "5100.00")
        self.assertNotContains(page, "私有解析")
        for action in ("state", "balance-sheet", "income-statement", "trace"):
            self.assertEqual(scoped.get(reverse(f"student_api:{action}", args=[book.pk])).status_code, 404)
        self.assertEqual(scoped.post(entry, {"revision": 0, "amounts": {}}, content_type="application/json").status_code, 403)
        _, auto, auto_book = self.assignment(report_mode="automatic", voucher_weight=100, report_weight=0)
        post_voucher(self.student, auto_book, self.source.transactions[0], "JZ-1")
        self.assertContains(scoped.get(reverse("student_api:balance-sheet", args=[auto_book.pk])), "5100.00")
        self.assertEqual(scoped.get(reverse("student_report_draft", args=[auto.pk])).status_code, 404)
        result = submit(self.student, auto.pk, 0, uuid4())
        self.assertEqual(result.score, result.voucher_score)
        self.assertIsNone(result.report_score)

    def test_retry_immutability_report_conflict_and_return_cap(self):
        _, task, book = self.assignment(attempt_limit=2)
        business = self.source.transactions[0]
        voucher = post_voucher(self.student, book, business, "JZ-1")
        amounts = calculated_amounts(self.student, book)
        revision = save_report(self.student, task.pk, 0, amounts)
        with self.assertRaisesMessage(ValidationError, "其他页面更新"):
            save_report(self.student, task.pk, 0, {})
        key = uuid4()
        first = submit(self.student, task.pk, revision, key)
        self.assertEqual(submit(self.student, task.pk, revision, key).pk, first.pk)
        self.assertEqual(DynamicSubmission.objects.count(), 1)
        student_client = Client()
        student_client.force_login(self.student)
        locked = student_client.post(reverse("student_api:voucher-reopen", args=[book.pk, voucher["id"]]),
                                     {"expected_revision": 0}, content_type="application/json")
        self.assertEqual(locked.status_code, 409)
        self.assertEqual(locked.json()["error"]["code"], "task_locked")
        with self.assertRaises(ValidationError):
            save_report(self.student, task.pk, revision, {})
        task.refresh_from_db()
        return_to_student(self.owner, task.pk, task.revision, "请复核报表。")
        task.refresh_from_db()
        second = self.assess(task, book, {})
        task.refresh_from_db()
        self.assertEqual(second.attempt, 2)
        self.assertLess(second.score, 100)
        self.assertEqual(first.snapshot, DynamicSubmission.objects.get(pk=first.pk).snapshot)
        with self.assertRaisesMessage(ValidationError, "当前不能退回"):
            return_to_student(self.owner, task.pk, task.revision, "已达到考核次数。")

    def test_practice_highest_valid_score_and_frozen_version(self):
        case = publish_case(self.owner, self.resource.pk, self.resource.revision)
        assignment, task, book = self.assignment(case, mode="practice")
        self.source.company["name"] = "后续发布"
        self.source.save(update_fields=["company"])
        type(self.resource).objects.filter(pk=self.resource.pk).update(revision=5)
        newer = publish_case(self.owner, self.resource.pk, 5)
        self.assertNotEqual(newer.pk, case.pk)
        post_voucher(self.student, book, self.source.transactions[0], "JZ-1")
        first = self.assess(task, book)
        task.refresh_from_db()
        return_to_student(self.owner, task.pk, task.revision, "再次练习。")
        task.refresh_from_db()
        self.assess(task, book, {})
        self.assertEqual(submission_for_grade(list(task.dynamic_submissions.all()), assignment), first)
        self.client.force_login(self.owner)
        grades = self.client.get(reverse("classroom", args=[self.classroom.pk]), {"tab": "grades"})
        self.assertContains(grades, "最高有效成绩")
        self.assertContains(grades, reverse("teacher_dynamic_submission", args=[task.pk, first.attempt]))
        self.assertContains(grades, f"{first.score:.2f} 分")
        self.assertEqual(first.case_version_id, case.pk)
        self.assertEqual(book.content_snapshot.company["name"], "模拟企业")


class DynamicTrainingConcurrencyTests(TransactionTestCase):
    def test_parallel_replay_commits_one_submission(self):
        owner, _, student, _, classroom = fixture()
        resource, _ = source_case(owner)
        case = publish_case(owner, resource.pk, resource.revision)
        assignment = assign_case(owner, classroom, case, uuid4(),
                                 **{**settings(), "report_mode": "automatic", "voucher_weight": 100, "report_weight": 0})
        task = assignment.publication.tasks.get(student=student)
        initialize_student_book(student, task.pk)
        barrier = Barrier(2)
        key = uuid4()

        def run():
            close_old_connections()
            try:
                barrier.wait(timeout=5)
                return submit(student, task.pk, 0, key).pk
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            identifiers = list(pool.map(lambda _: run(), range(2)))
        self.assertEqual(identifiers[0], identifiers[1])
        self.assertEqual(task.dynamic_submissions.count(), 1)
        self.assertEqual(task.events.count(), 1)

    def test_save_and_submit_cannot_commit_mixed_report_revision(self):
        owner, _, student, _, classroom = fixture()
        resource, _ = source_case(owner)
        case = publish_case(owner, resource.pk, resource.revision)
        assignment = assign_case(owner, classroom, case, uuid4(), **settings())
        task = assignment.publication.tasks.get(student=student)
        book, _ = initialize_student_book(student, task.pk)
        post_voucher(student, book, case.content_snapshot.transactions[0], "JZ-1")
        amounts = calculated_amounts(student, book)
        first_revision = save_report(student, task.pk, 0, amounts)
        modified = {**amounts, "BS_CASH.closing": "10.00"}
        barrier = Barrier(2)
        key = uuid4()

        def run(operation):
            close_old_connections()
            try:
                barrier.wait(timeout=5)
                return operation()
            except ValidationError:
                return None
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            saver = pool.submit(run, lambda: save_report(student, task.pk, first_revision, modified))
            sender = pool.submit(run, lambda: submit(student, task.pk, first_revision, key))
            saved, sent = saver.result(), sender.result()
        self.assertNotEqual(saved is None, sent is None)
        task.refresh_from_db()
        if sent is not None:
            self.assertEqual(task.status, "submitted")
            self.assertEqual(sent.snapshot["amounts"], amounts)
        else:
            self.assertEqual(task.status, "pending")
            self.assertFalse(task.dynamic_submissions.exists())
            self.assertEqual(task.report_draft.amounts, modified)
