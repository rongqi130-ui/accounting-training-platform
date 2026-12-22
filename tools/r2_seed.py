"""Create synthetic R2-NGINX verification data in an isolated MySQL database."""
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "platform_config.settings_mysql")
BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))


def main():
    fixture_path = Path(sys.argv[1])
    import django
    django.setup()
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Group
    from basic_accounting.case_a01 import SOURCES as A01_SOURCES
    from practice.services import start_attempt
    from teaching.accounting_books import initialize_book
    from teaching.dynamic_vouchers import create_voucher
    from teaching.models import Case, Classroom, Enrollment, Task
    from teaching.services import TEACHER_GROUP
    from teaching.teaching_publish import assign_case, initialize_student_book, publish_case
    from teaching.test_accounting_books import source_case
    from teaching.test_dynamic_training import post_voucher
    from teaching.test_dynamic_vouchers import payload_for
    from teaching.test_teaching_publish import settings as assignment_settings

    password = "R2Pass!234567"
    users = {}
    for name, role in (("r2_teacher", "teacher"), ("r2_student_a", "student"),
                       ("r2_student_b", "student"), ("r2_practice", "student"),
                       ("r2_kafka", "student")):
        user = get_user_model().objects.create_user(name, password=password)
        if role == "teacher":
            user.groups.add(Group.objects.get_or_create(name=TEACHER_GROUP)[0])
        users[name] = user
    teacher = users["r2_teacher"]
    student_a, student_b = users["r2_student_a"], users["r2_student_b"]

    resource, source = source_case(teacher, "R2-CASE")
    case = publish_case(teacher, resource.pk, resource.revision)
    classroom = Classroom.objects.create(teacher=teacher, name="R2 合成班")
    for student in (student_a, student_b):
        Enrollment.objects.create(classroom=classroom, student=student)
    assignment = assign_case(teacher, classroom, case, uuid4(), **assignment_settings())
    task_a = assignment.publication.tasks.get(student=student_a)
    task_b = assignment.publication.tasks.get(student=student_b)
    book_a, _ = initialize_student_book(student_a, task_a.pk)
    book_b, _ = initialize_student_book(student_b, task_b.pk)
    voucher_a = post_voucher(student_a, book_a, source.transactions[0], "JZ-A1")
    voucher_b = post_voucher(student_b, book_b, source.transactions[0], "JZ-B1")

    book1 = initialize_book(teacher, resource.pk, uuid4(), draft_revision=resource.revision)
    book2 = initialize_book(teacher, resource.pk, uuid4(), draft_revision=resource.revision)
    book3 = initialize_book(teacher, resource.pk, uuid4(), draft_revision=resource.revision)

    def make(book, number, *, ready=True, memo="合成凭证"):
        body = payload_for(source, number=number, memo=memo)
        return create_voucher(teacher, book.pk, uuid4(), body, ready=ready)

    v1 = make(book1, "DZ-001", memo="并发凭证1")
    v2 = make(book1, "DZ-002", memo="并发凭证2")
    v3 = make(book1, "DZ-003", memo="同凭证竞争")
    v_parallel = make(book1, "DZ-004", memo="跨账套并行")
    v_hold = make(book3, "DZ-101", memo="进程崩溃锁释放")
    v_b2 = make(book2, "DZ-201", memo="第二账套")
    draft = make(book1, "DZ-005", ready=False, memo="草稿初始")
    draft2 = make(book1, "DZ-006", ready=False, memo="删除与修改草稿")
    deadlock_vouchers = [make(book1, f"DZ-{index:03d}", memo=f"死锁行{index}")
                         for index in range(20, 60)]

    practice_case, _ = Case.objects.get_or_create(code="A01", version=1, defaults={
        "title": "A01 基础练习", "instructions": "", "mode": Case.Mode.INDIVIDUAL,
    })
    attempt_autosave = start_attempt(users["r2_practice"], practice_case)
    attempt_kafka = start_attempt(users["r2_kafka"], practice_case)

    fixture = {
        "password": password,
        "users": {name: user.pk for name, user in users.items()},
        "resource": resource.pk,
        "case": case.pk,
        "classroom": classroom.pk,
        "books": {
            "teacher1": str(book1.pk), "teacher2": str(book2.pk), "teacher3": str(book3.pk),
            "student_a": str(book_a.pk), "student_b": str(book_b.pk),
        },
        "tasks": {"student_a": task_a.pk, "student_b": task_b.pk,
                  "student_a_revision": task_a.revision, "student_b_revision": task_b.revision},
        "vouchers": {
            "v1": {"id": str(v1["id"]), "revision": v1["revision"]},
            "v2": {"id": str(v2["id"]), "revision": v2["revision"]},
            "v3": {"id": str(v3["id"]), "revision": v3["revision"]},
            "v_parallel": {"id": str(v_parallel["id"]), "revision": v_parallel["revision"]},
            "v_b2": {"id": str(v_b2["id"]), "revision": v_b2["revision"]},
            "v_hold": {"id": str(v_hold["id"]), "revision": v_hold["revision"]},
            "draft": {"id": str(draft["id"]), "revision": draft["revision"]},
            "draft2": {"id": str(draft2["id"]), "revision": draft2["revision"]},
            "deadlock": {"id": str(deadlock_vouchers[-1]["id"]), "revision": deadlock_vouchers[-1]["revision"]},
            "student_a": {"id": str(voucher_a["id"]), "revision": voucher_a["revision"]},
            "student_b": {"id": str(voucher_b["id"]), "revision": voucher_b["revision"]},
        },
        "source": {
            "business_id": source.transactions[0]["id"],
            "document_id": source.source_documents[0]["id"],
            "debit_account": source.accounts[0]["code"],
            "credit_account": source.accounts[1]["code"],
            "debit_account_alt": source.accounts[0]["code"],
        },
        "practice": {
            "case": practice_case.pk,
            "attempt_autosave": attempt_autosave.pk,
            "attempt_kafka": attempt_kafka.pk,
            "source_codes": [item.code for item in A01_SOURCES],
        },
    }
    fixture_path.write_text(json.dumps(fixture, ensure_ascii=False, indent=2), encoding="utf-8")
    print("seeded", fixture_path)


if __name__ == "__main__":
    main()
