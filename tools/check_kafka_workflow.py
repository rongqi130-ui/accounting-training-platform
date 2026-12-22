"""Local-only integration test against a new MySQL schema and isolated Kafka topics."""
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import time
from uuid import uuid4

import pymysql

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))


def expect(condition, message):
    if not condition:
        raise RuntimeError(message)


def workflow(env):
    import django
    django.setup()
    from django.contrib.auth.models import User, Group
    from django.core.management import call_command
    from django.db import connections
    from django.test import Client
    from django.urls import reverse
    from basic_accounting.models import VoucherDraft, VoucherSubmission
    from practice.services import start_attempt
    from teaching.models import Case, Classroom, Enrollment, Task
    from teaching.services import publish_tasks, TEACHER_GROUP

    from confluent_kafka.admin import AdminClient
    from practice.draft_queue import topic, task_topic
    from teaching.management.commands.kafka_consumer import ensure_topic

    call_command("migrate", interactive=False, verbosity=0)
    admin = AdminClient({"bootstrap.servers": env["ACCOUNTING_KAFKA_SERVERS"]})
    for target in (topic(), task_topic()):
        ensure_topic(admin, target)
    # Reuse isolated topics on Windows. Skip prior runs only in the test group.
    from confluent_kafka import Consumer, TopicPartition
    targets = (topic(), task_topic())
    expect(all(t.startswith("accounting.workflowcheck.") for t in targets), "Unexpected test namespace")
    reset = Consumer({"bootstrap.servers": env["ACCOUNTING_KAFKA_SERVERS"],
                      "group.id": topic() + ".writer", "enable.auto.commit": False})
    try:
        parts = [TopicPartition(t, 0) for t in targets]
        for part in parts:
            part.offset = reset.get_watermark_offsets(part, timeout=10)[1]
        reset.assign(parts)
        committed = reset.commit(offsets=parts, asynchronous=False)
        if any(r.error for r in committed):
            # A freshly formatted broker may not own the group coordinator yet.
            for _ in range(20):
                time.sleep(0.5)
                committed = reset.commit(offsets=parts, asynchronous=False)
                if all(not r.error for r in committed):
                    break
        expect(all(not r.error for r in committed), "Cannot initialize test offsets")
    finally:
        reset.close()
    teacher = User.objects.create_user("workflow_teacher")
    teacher.groups.add(Group.objects.get_or_create(name=TEACHER_GROUP)[0])
    student = User.objects.create_user("workflow_student")
    room = Classroom.objects.create(teacher=teacher, name="Kafka integration")
    Enrollment.objects.create(student=student, classroom=room)
    case = Case.objects.get(code="A01", version=1)
    publish_tasks(room, case, uuid4())
    task = Task.objects.get(student=student)
    attempt = start_attempt(student, case)
    client = Client(enforce_csrf_checks=True, HTTP_HOST="127.0.0.1")

    def login(actor):
        client.force_login(actor)
        client.get(reverse("dashboard"))

    def post(url, data):
        return client.post(url, data, HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)

    login(student)
    auto = reverse("practice:autosave", args=[attempt.pk])
    check = reverse("practice:autosave_status", args=[attempt.pk])
    edit = reverse("basic_accounting:edit", args=[task.pk])
    detail = reverse("task", args=[task.pk])
    receipt = reverse("task_receipt", args=[task.pk])
    data = {"revision": 0, "A01-01-memo": "Kafka 草稿", "A01-01-debit_amount": "12.5"}
    first = post(auto, data)
    expect(first.status_code == 202, "Draft was not queued")
    token = first.json()["ticket"]
    expect(post(auto, data).status_code == 202, "Duplicate delivery test failed")
    expect(post(check, {"ticket": token}).status_code == 202, "Draft written before consumer started")
    worker = subprocess.Popen([sys.executable, "-u", str(BASE / "manage.py"), "kafka_consumer"],
                              env=env, cwd=BASE, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)

    def wait(url, ticket):
        until = time.monotonic() + 30
        while time.monotonic() < until:
            expect(worker.poll() is None, "Consumer exited")
            result = post(url, {"ticket": ticket})
            if result.status_code == 200 and result.json()["status"] == "saved":
                return
            expect(result.status_code == 202, f"Unexpected receipt: {result.status_code}")
            time.sleep(0.25)
        raise TimeoutError("Consumer did not confirm the write")

    def action(url, payload, repeat=False):
        result = post(url, payload)
        expect(result.status_code == 202, f"Not queued: {url} ({result.status_code})")
        ticket = re.search(rb'data-ticket="([^"]+)"', result.content).group(1).decode()
        if repeat:
            from practice import draft_queue
            # Replay the same command, including both optimistic versions.
            draft_queue.publish(repeat, destination=draft_queue.task_topic(), key=str(task.pk).encode())
        status_url = re.search(rb'data-check="([^"]+)"', result.content).group(1).decode()
        wait(status_url, ticket)

    try:
        wait(check, token)
        attempt.refresh_from_db()
        expect(attempt.revision == 1 and attempt.vouchers["A01-01"]["debit_amount"] == "12.50",
               "Unexpected draft after replay")
        print("Kafka -> MySQL: practice autosave and duplicate delivery OK.", flush=True)
        form = {"action": "save", "revision": 0, "draft_version": 0}
        for n, (debit, credit) in enumerate([("6602", "1002"), ("1002", "6001"), ("1001", "1002")], 1):
            values = dict(memo="测试凭证", debit_account=debit, credit_account=credit,
                          debit_amount="100.00", credit_amount="100.00")
            form.update({f"A01-0{n}-{key}": val for key, val in values.items()})
        action(reverse("practice:edit", args=[attempt.pk]), dict(form, revision=1, action="submit"))
        attempt.refresh_from_db()
        expect(attempt.completed_at and attempt.score is not None and attempt.revision == 2, "Practice grade")
        print("Kafka -> MySQL: practice final grading OK.", flush=True)
        action(edit, form)
        draft = VoucherDraft.objects.get(task=task)
        expect(draft.version == 1, "Voucher draft version")
        form.update(action="submit", draft_version=1)
        replay = dict(schema=1, task=task.pk, actor=student.pk, action="submit", revision=0,
                      draft_version=1, payload=draft.vouchers)
        action(edit, form, replay)
        login(teacher)
        action(detail, {"action": "return", "revision": 1, "body": "复核摘要"})
        login(student)
        form.update(revision=2, draft_version=0)
        form["A01-01-memo"] = "已复核"
        action(edit, form)
        login(teacher)
        action(detail, {"action": "approve", "revision": 3, "body": "通过"})
        task.refresh_from_db()
        expect(task.revision == 4 and task.status == Task.Status.APPROVED and task.events.count() == 4,
               "Task history mismatch")
        expect(VoucherSubmission.objects.filter(event__task=task).count() == 2, "Submission replayed")
        expect(not VoucherDraft.objects.filter(task=task).exists(), "Stale draft after submission")
        print("Kafka -> MySQL: A01 draft, submit, replay, return, resubmit, approve OK.", flush=True)
        from teaching.models import Team
        from finance_roles.models import Posting
        team = Team.objects.create(classroom=room, name="Queue group")
        Enrollment.objects.filter(student=student, classroom=room).update(team=team)
        reviewer, cashier = [User.objects.create_user(name) for name in ("reviewer", "cashier")]
        for member in (reviewer, cashier):
            Enrollment.objects.create(student=member, classroom=room, team=team)
        publish_tasks(room, Case.objects.get(code="B01"), uuid4())
        role_task = Task.objects.get(team=team)
        bench = reverse("finance_roles:workbench", args=[role_task.pk])
        action(bench, dict(action="assign", revision=0, maker=student.pk,
                           reviewer=reviewer.pk, cashier=cashier.pk))
        login(student)
        action(bench, dict(action="apply", revision=1, amount="1200.00", purpose="测试", supporting_note="附件"))
        login(reviewer)
        action(bench, dict(action="authorize", revision=2, note="核对"))
        login(cashier)
        action(bench, dict(action="pay", revision=3, receipt_reference="B01-02"))
        action(bench, dict(action="pay", revision=3, receipt_reference="B01-02"))
        expect(Posting.objects.filter(exercise__task=role_task).count() == 1, "Duplicate payment")
        print("Kafka -> MySQL: B01 assignment, application, review and payment replay OK.", flush=True)
        from teaching.test_accounting_books import source_case
        from teaching.test_teaching_publish import settings as assignment_settings
        from teaching.test_dynamic_training import calculated_amounts, post_voucher
        from teaching.teaching_publish import assign_case, initialize_student_book, publish_case
        from teaching.dynamic_training import save_report
        resource, source = source_case(teacher, code="QUEUE-01")
        published = publish_case(teacher, resource.pk, resource.revision)
        assignment = assign_case(teacher, room, published, uuid4(), attempt_limit=2, **assignment_settings())
        dynamic = assignment.publication.tasks.get(student=student)
        book, _ = initialize_student_book(student, dynamic.pk)
        post_voucher(student, book, source.transactions[0], "JZ-1")
        dynamic.refresh_from_db()
        revision = save_report(student, dynamic.pk, dynamic.revision, calculated_amounts(student, book))
        login(student)
        submission = dict(revision=revision, request_key=str(uuid4()))
        action(reverse("student_submit_task", args=[dynamic.pk]), submission)
        action(reverse("student_submit_task", args=[dynamic.pk]), submission)
        dynamic.refresh_from_db()
        expect(dynamic.dynamic_submissions.get().score == 100, "Dynamic grade or replay mismatch")
        login(teacher)
        action(reverse("teacher_return_dynamic_task", args=[dynamic.pk]),
               dict(revision=dynamic.revision, reason="复核"))
        dynamic.refresh_from_db()
        expect(dynamic.status == Task.Status.RETURNED, "Dynamic return")
        print("Kafka -> MySQL: dynamic grade 100, replay and return OK.", flush=True)
    finally:
        if worker.poll() is None:
            try:
                worker.send_signal(signal.CTRL_BREAK_EVENT)
                worker.wait(timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                worker.terminate()
                worker.wait(timeout=5)
        connections.close_all()


def main():
    name = "check" + secrets.token_hex(8)
    password = secrets.token_urlsafe(27)
    db_port = os.environ.get("CHECK_MYSQL_PORT", "13326")
    db_root_password = os.environ.get("CHECK_MYSQL_ROOT_PASSWORD") or (
        BASE / ".local-state/mysql02/pw").read_text().strip()
    os.environ.update(ACCOUNTING_MYSQL_DATABASE=name, ACCOUNTING_MYSQL_USER=name,
                      ACCOUNTING_MYSQL_PASSWORD=password, ACCOUNTING_KAFKA_NAMESPACE="workflowcheck",
                      ACCOUNTING_DRAFT_KAFKA="1", DJANGO_SETTINGS_MODULE="platform_config.settings_mysql",
                      ACCOUNTING_MYSQL_HOST="127.0.0.1", ACCOUNTING_MYSQL_PORT=db_port,
                      ACCOUNTING_KAFKA_SERVERS=os.environ.get("CHECK_KAFKA_SERVERS", "127.0.0.1:9092"))
    root = pymysql.connect(host="127.0.0.1", port=int(db_port), user="root", autocommit=True,
                           password=db_root_password)
    with root, root.cursor() as cursor:
        cursor.execute(f"CREATE DATABASE `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin")
        try:
            cursor.execute(f"CREATE USER '{name}'@'localhost' IDENTIFIED WITH mysql_native_password BY %s", (password,))
            try:
                cursor.execute(f"GRANT ALL ON `{name}`.* TO '{name}'@'localhost'")
                workflow(os.environ.copy())
            finally:
                cursor.execute(f"DROP USER '{name}'@'localhost'")
        finally:
            cursor.execute(f"DROP DATABASE `{name}`")


if __name__ == "__main__":
    main()
