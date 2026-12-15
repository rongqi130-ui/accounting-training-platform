"""教学演示数据编排：账号、班级、案例、任务与真实业务状态。

所有成绩、错题、凭证、账簿与报表均通过现有业务服务产生，不直接伪造计算结果。
幂等策略：固定 request_key 重放 + 状态驱动跳过；整个编排在一个事务中执行，
首次失败整体回滚，重复执行不产生重复案例、班级、任务或提交。
"""
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid5

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError

from basic_accounting.services import save_workbook
from finance_roles.case_b01 import PAYABLE, RECEIPT_REFERENCE
from finance_roles.models import Exercise
from finance_roles.services import run_action
from practice.grading import REFERENCE as A01_REFERENCE
from practice.models import PracticeAttempt
from practice.services import save_attempt, start_attempt

from ..dynamic_training import report_schema, reports_for_book, return_to_student, save_report, submit
from ..dynamic_vouchers import create_voucher, update_voucher
from ..models import (
    Case, CaseAssessment, CaseContent, CaseResource, Classroom, Enrollment, Task, Team,
)
from ..scoring_rules import default_rules
from ..services import TEACHER_GROUP, publish_tasks, record_task_action
from ..student_access import StudentBookAccess, task_is_open
from ..teaching_publish import assign_case, initialize_student_book, publish_case
from .cases import DEMO_CASES
from .golden import NAMESPACE, compare_release, convert, load_golden

STARTS_AT = datetime(2026, 1, 1, tzinfo=timezone.utc)
ENDS_AT = datetime(2099, 12, 31, tzinfo=timezone.utc)
TEACHERS = ("demo_teacher", "demo_other_teacher")
STUDENTS = tuple(f"demo_student{number:02}" for number in range(1, 13))
# 班级 -> (教师, [(小组, 学生)])。
CLASSROOMS = (
    ("会计实训一班", "demo_teacher", (("第 1 组", STUDENTS[0:3]), ("第 2 组", STUDENTS[3:6]), ("第 3 组", STUDENTS[6:9]))),
    ("会计实训二班", "demo_other_teacher", (("第 1 组", STUDENTS[9:12]),)),
)
WRONG_MEMO = "第一张凭证金额与原始单据不符，请核对后修正并重新提交。"


def key(*parts):
    return uuid5(NAMESPACE, "/".join(str(part) for part in parts))


def ensure_users(password, out):
    users = {}
    teacher_group, _ = Group.objects.get_or_create(name=TEACHER_GROUP)
    for username in (*TEACHERS, *STUDENTS):
        user, created = get_user_model().objects.get_or_create(
            username=username, defaults={"is_active": True},
        )
        if created:
            # 只给新建账号设置密码；已有用户的密码与数据一律不动。
            user.set_password(password)
            user.save(update_fields=["password"])
        if username in TEACHERS:
            user.groups.add(teacher_group)
        users[username] = user
    out(f"演示账号就绪：教师 {len(TEACHERS)} 名，学生 {len(STUDENTS)} 名（已有账号保留原密码）。")
    return users


def ensure_classrooms(users, out):
    result = {}
    for name, teacher_name, groups in CLASSROOMS:
        classroom, _ = Classroom.objects.get_or_create(name=name, teacher=users[teacher_name])
        teams = []
        for team_name, member_names in groups:
            team, _ = Team.objects.get_or_create(classroom=classroom, name=team_name)
            for member in member_names:
                Enrollment.objects.get_or_create(
                    classroom=classroom, student=users[member], defaults={"team": team},
                )
            teams.append((team, [users[member] for member in member_names]))
        result[name] = (classroom, teams)
    out(f"班级与小组就绪：{len(CLASSROOMS)} 个班级，{sum(len(groups) for _, _, groups in CLASSROOMS)} 个三人小组。")
    return result


def ensure_cases(teacher, out):
    versions = {code: Case.objects.get(code=code, version=1) for code in ("A01", "B01")}
    for meta in DEMO_CASES:
        resource = CaseResource.objects.filter(creator=teacher, code=meta["code"]).first()
        golden = load_golden(meta["golden"])
        if resource is None:
            data = convert(golden)
            data["company"].update(
                industry=meta["industry"], scope=meta["scope"],
                background=f"{meta['background']}来源：{golden['case_id']}《{golden['title']}》。",
            )
            resource = CaseResource.objects.create(
                creator=teacher, code=meta["code"], title=meta["title"], mode=Case.Mode.INDIVIDUAL,
                description=(f"{meta['background']}\n预计实训时长：{meta['duration']} 分钟。\n"
                             f"来源：{golden['case_id']}《{golden['title']}》，原始测试数据未改动。"),
                objectives=meta["objectives"], difficulty=meta["difficulty"], course=meta["course"],
            )
            content = CaseContent.objects.create(
                draft=resource, company=data["company"], accounts=data["accounts"],
                opening_balances=data["opening_balances"], transactions=data["transactions"],
                source_documents=data["source_documents"],
            )
            CaseAssessment.objects.create(
                content=content, reference_answers=data["reference_answers"], scoring_rules=default_rules(content),
            )
            # 发布前检查：完整性、试算平衡、标准账簿与报表全部由现有服务复算。
            version = publish_case(teacher, resource.pk, resource.revision)
            release = version.teaching_release
            out(f"已转换并发布 {meta['code']} {meta['title']}（{meta['golden']}，{len(data['transactions'])} 笔业务）。")
        else:
            release = resource.teaching_releases.order_by("-draft_revision").first()
            version = release.version
        problems = compare_release(release, golden)
        if problems:
            raise ValidationError(["演示案例金额与黄金账例预期不一致：", *problems])
        versions[meta["code"]] = version
    out("五套转换案例均通过发布前检查，冻结标准报表与黄金账例预期逐项一致。")
    return versions


# ---------------------------------------------------------------- 动态实训任务

def assign_dynamic(teacher, classroom, version, report_mode, mode, title, instructions):
    settings = {
        "title": title, "instructions": instructions, "starts_at": STARTS_AT, "ends_at": ENDS_AT,
        "mode": mode, "report_mode": report_mode, "scoring_scheme": "case",
        "voucher_weight": 100 if report_mode == "automatic" else 60,
        "report_weight": 0 if report_mode == "automatic" else 40, "attempt_limit": 3,
    }
    return assign_case(teacher, classroom, version, key("assign", classroom.pk, version.code), **settings)


def student_task(assignment, student):
    return Task.objects.get(publication=assignment.publication, student=student)


def start_book(student, task):
    book, _ = initialize_student_book(student, task.pk)
    return book


def write_entries(student, book, content, answers, *, limit=None, wrong_first=False):
    """按冻结标准答案录入凭证；wrong_first 把首凭证金额缩半（仍借贷平衡），制造可修正的错误。"""
    task = book.student_task
    if not task_is_open(task):
        return []
    written = []
    for business in content.transactions[:limit]:
        for index, entry in enumerate(answers[business["id"]]["entries"], 1):
            lines = [dict(line) for line in entry["lines"]]
            if wrong_first and not written:
                for line in lines:
                    for side in ("debit", "credit"):
                        if side in line:
                            line[side] = format(Decimal(line[side]) / 2, ".2f")
            payload = {"number": f'{business["number"]}-{index}', "date": business["date"],
                       "business_id": business["id"], "memo": entry["memo"], "lines": lines}
            create_voucher(StudentBookAccess(student), book.pk, key("voucher", book.pk, payload["number"]),
                           payload, ready=True)
            written.append(payload)
    return written


def calculated_amounts(student, book):
    _, reports = reports_for_book(student, book)
    return {f'{row["id"]}.{column}': value for report in reports.values()
            for row in report["items"] for column, value in row["amounts"].items() if value is not None}


def fill_report(student, task, amounts):
    task.refresh_from_db()
    if task.publication.dynamic_assignment.report_mode == "independent" and task_is_open(task):
        save_report(student, task.pk, task.revision, amounts)


def submit_task(student, task, attempt=1):
    task.refresh_from_db()
    return submit(student, task.pk, task.revision, key("submit", task.pk, attempt))


def teacher_return(teacher, task, reason=WRONG_MEMO):
    task.refresh_from_db()
    if task.status == Task.Status.SUBMITTED and not task.events.filter(status=Task.Status.RETURNED).exists():
        return_to_student(teacher, task.pk, task.revision, reason)


def scenario_correct(teacher, student, task, independent):
    """已提交待教师审阅：凭证与报表均正确，成绩由真实评分服务产生。"""
    if task.dynamic_submissions.exists():
        return
    book = start_book(student, task)
    content = book.content_snapshot
    answers = task.publication.case.content_snapshot.assessment.reference_answers
    write_entries(student, book, content, answers)
    if independent:
        fill_report(student, task, calculated_amounts(student, book))
    submit_task(student, task)


def submit_wrong(student, task):
    """首次错误提交：首凭证金额缩半（借贷仍平衡），独立编表再错一项，产生真实扣分。"""
    book = start_book(student, task)
    answers = task.publication.case.content_snapshot.assessment.reference_answers
    write_entries(student, book, book.content_snapshot, answers, wrong_first=True)
    if task.publication.dynamic_assignment.report_mode == "independent":
        amounts = calculated_amounts(student, book)
        first = sorted(amounts)[0]
        amounts[first] = format(Decimal(amounts[first]) + Decimal("0.01"), ".2f")
        fill_report(student, task, amounts)
    submit_task(student, task)
    return book


def scenario_return_and_resubmit(teacher, student, task):
    """首次提交有错 → 教师退回 → 学生修正并重新提交，保留两次历史。"""
    if task.dynamic_submissions.count() >= 2:
        return
    if not task.dynamic_submissions.exists():
        submit_wrong(student, task)
    teacher_return(teacher, task)
    book = start_book(student, task)
    content = book.content_snapshot
    answers = task.publication.case.content_snapshot.assessment.reference_answers
    task.refresh_from_db()
    task.refresh_from_db()
    if task.dynamic_submissions.count() == 1 and task_is_open(task):
        business = content.transactions[0]
        entry = answers[business["id"]]["entries"][0]
        number = f'{business["number"]}-1'
        voucher = book.vouchers.get(number=number)
        payload = {"number": number, "date": business["date"], "business_id": business["id"],
                   "memo": entry["memo"], "lines": [dict(line) for line in entry["lines"]]}
        update_voucher(StudentBookAccess(student), book.pk, voucher.pk, voucher.revision, payload, ready=True)
        fill_report(student, task, calculated_amounts(student, book))
        submit_task(student, task, attempt=2)


def scenario_returned(teacher, student, task):
    """已提交被教师退回，等待学生重做；首次提交带真实错误与扣分。"""
    if not task.dynamic_submissions.exists():
        submit_wrong(student, task)
    teacher_return(teacher, task, "请复核凭证与报表后重新提交。")


def scenario_in_progress(student, task, limit=2):
    """正在实训：已建独立账套并录入部分凭证，尚未提交。"""
    book = start_book(student, task)
    answers = task.publication.case.content_snapshot.assessment.reference_answers
    write_entries(student, book, book.content_snapshot, answers, limit=limit)


def scenario_draft(student, task):
    """草稿已保存：一张未完成凭证草稿与部分报表草稿。"""
    book = start_book(student, task)
    if not task_is_open(book.student_task):
        return
    content = book.content_snapshot
    answers = task.publication.case.content_snapshot.assessment.reference_answers
    business = content.transactions[0]
    entry = answers[business["id"]]["entries"][0]
    payload = {"number": f'{business["number"]}-1', "date": business["date"], "business_id": business["id"],
               "memo": entry["memo"], "lines": [dict(line) for line in entry["lines"]]}
    create_voucher(StudentBookAccess(student), book.pk, key("voucher", book.pk, payload["number"]),
                   payload, ready=False)
    amounts = calculated_amounts(student, book)
    if not amounts:
        # 只有未完成草稿凭证时报表列整体降级，用公开报表结构保存一份未填完的草稿。
        keys = [cell["key"] for table in report_schema(task) for row in table["rows"] for cell in row["cells"]]
        amounts = {key: "0.00" for key in keys[:3]}
    fill_report(student, task, dict(sorted(amounts.items())[:3]))


def ensure_dynamic_tasks(users, classrooms, versions, out):
    # 动态案例只能由创建教师布置，故五项动态任务均在一班（demo_teacher）；
    # 二班（demo_other_teacher）使用内置 A01/B01 任务，避免重复建设同内容案例。
    one = classrooms["会计实训一班"][0]
    teacher = users["demo_teacher"]
    s = {name: users[name] for name in STUDENTS}
    meta = {row["code"]: row for row in DEMO_CASES}

    def instructions(code):
        return f"{meta[code]['objectives']}\n预计实训时长：{meta[code]['duration']} 分钟。"

    def scenario(code, report_mode, mode, title, students):
        assignment = assign_dynamic(teacher, one, versions[code], report_mode, mode, title, instructions(code))
        for name, action in students.items():
            task = student_task(assignment, s[name])
            if action == "correct":
                scenario_correct(teacher, s[name], task, report_mode == "independent")
            elif action == "resubmit":
                scenario_return_and_resubmit(teacher, s[name], task)
            elif action == "returned":
                scenario_returned(teacher, s[name], task)
            elif action == "draft":
                scenario_draft(s[name], task)
            else:
                scenario_in_progress(s[name], task, limit=1 if action == "started1" else 2)

    # 制造企业基础核算：学生独立编表（凭证 60% + 报表 40%）。
    # 统一用练习模式：学生提交后即可查看成绩与解析，教师退回与重新提交不受次数限制。
    scenario("DEMO-A03", "independent", "practice", "制造企业基础核算（独立编表）", {
        "demo_student01": "correct", "demo_student02": "resubmit", "demo_student03": "returned",
        "demo_student04": "started", "demo_student05": "draft",
    })
    # 商贸企业月度实训：系统自动生成报表，仅凭证计分。
    scenario("DEMO-A02", "automatic", "practice", "商贸企业月度实训（系统生成报表）", {
        "demo_student05": "correct", "demo_student06": "started",
    })
    # 月末损益结转：系统自动生成报表。
    scenario("DEMO-A04", "automatic", "practice", "月末损益结转（系统生成报表）", {
        "demo_student07": "correct", "demo_student08": "started1",
    })
    # 企业亏损专项实训：学生独立编表。
    scenario("DEMO-A06", "independent", "practice", "企业亏损专项实训（独立编表）", {
        "demo_student07": "correct", "demo_student09": "returned",
    })
    # 财务报表综合实训：系统自动生成报表。
    scenario("DEMO-A05", "automatic", "practice", "财务报表综合实训（系统生成报表）", {
        "demo_student04": "correct",
    })
    out("动态实训任务就绪：独立编表 2 项、系统生成报表 3 项，含提交、退回、重交、草稿与进行中状态。")


# ---------------------------------------------------------------- 内置 A01 / B01 任务

def a01_vouchers(*, wrong=False):
    vouchers = {}
    for code, (debit, credit, amount) in A01_REFERENCE.items():
        if wrong and code == "A01-01":
            amount = Decimal("60.00")
        vouchers[code] = {"memo": f"教学模拟业务 {code}", "debit_account": debit,
                          "credit_account": credit, "debit_amount": format(amount, ".2f")}
    return vouchers


def a01_submit(student, task, vouchers):
    task.refresh_from_db()
    if task.status not in (Task.Status.PENDING, Task.Status.RETURNED):
        return
    draft = getattr(task, "voucherdraft", None)
    save_workbook(task.pk, student, vouchers, task.revision, draft.version if draft else 0, True)


def a01_first_submit(student, task, vouchers):
    """只在任务尚无任何事件时提交，重复初始化不得改动已退回或已通过状态。"""
    task.refresh_from_db()
    if task.events.exists():
        return
    a01_submit(student, task, vouchers)


def a01_resubmit(student, task, vouchers):
    """仅在首次提交被退回且尚未重新提交时补交第二次。"""
    task.refresh_from_db()
    if task.status != Task.Status.RETURNED:
        return
    if task.events.filter(status=Task.Status.SUBMITTED).count() != 1:
        return
    a01_submit(student, task, vouchers)


def a01_return(teacher, task):
    task.refresh_from_db()
    if task.status == Task.Status.SUBMITTED and not task.events.filter(status=Task.Status.RETURNED).exists():
        record_task_action(task.pk, teacher, "return", "A01-01 金额与原始单据不符，请修正后重新提交。", task.revision)


def a01_approve(teacher, task):
    task.refresh_from_db()
    if task.status == Task.Status.SUBMITTED:
        record_task_action(task.pk, teacher, "approve", "凭证、账簿与报表一致，予以通过。", task.revision)


def a01_draft(student, task):
    task.refresh_from_db()
    if task.status not in (Task.Status.PENDING, Task.Status.RETURNED):
        return
    draft = getattr(task, "voucherdraft", None)
    if draft is not None and draft.version > 0:
        return
    save_workbook(task.pk, student, a01_vouchers(), task.revision, draft.version if draft else 0, False)


def b01_action(task, actor, action, **values):
    exercise = Exercise.objects.filter(task=task).first()
    run_action(task.pk, actor, action, {"revision": exercise.revision if exercise else 0, **values})


def b01_assign(task, teacher, members):
    if Exercise.objects.filter(task=task).exists():
        return
    b01_action(task, teacher, "assign", maker=members[0], reviewer=members[1], cashier=members[2])


def b01_apply(task, maker):
    b01_action(task, maker, "apply", amount=PAYABLE, purpose="支付模拟应付账款（教学演示）",
               supporting_note="附 B01-01 付款申请与 B01-02 模拟回执，均为教学模拟单据。")


def b01_scenario(task, teacher, members, target):
    """按分岗状态机推进到目标状态；重复执行时已完成步骤自动跳过。"""
    maker, reviewer, cashier = members
    b01_assign(task, teacher, members)
    if target == "assigned":
        return
    exercise = Exercise.objects.get(task=task)
    if exercise.stage == Exercise.Stage.READY:
        b01_apply(task, maker)
        exercise.refresh_from_db()
    if target == "review":
        return
    if exercise.stage == Exercise.Stage.REVIEW and target == "submitted_with_return" \
            and not exercise.handoffs.filter(action="returned").exists():
        b01_action(task, reviewer, "return", note="请补充付款依据说明后重新申请。")
        exercise.refresh_from_db()
    if exercise.stage == Exercise.Stage.RETURNED:
        b01_apply(task, maker)
        exercise.refresh_from_db()
    if exercise.stage == Exercise.Stage.REVIEW:
        b01_action(task, reviewer, "authorize", note="单据齐全，同意付款。")
        exercise.refresh_from_db()
    if exercise.stage == Exercise.Stage.PAYMENT:
        b01_action(task, cashier, "pay", receipt_reference=RECEIPT_REFERENCE)
    if target == "approved":
        a01_approve(teacher, task)


def ensure_builtin_tasks(users, classrooms, versions, out):
    teacher, other = users["demo_teacher"], users["demo_other_teacher"]
    s = {name: users[name] for name in STUDENTS}
    one, one_teams = classrooms["会计实训一班"]
    two, two_teams = classrooms["会计实训二班"]

    # T1：内置 A01 个人任务，覆盖提交、退回、重交、通过与草稿。
    publish_tasks(one, versions["A01"], key("builtin", one.pk, "A01"))
    publish_tasks(two, versions["A01"], key("builtin", two.pk, "A01"))
    tasks = {name: Task.objects.get(publication__classroom=one, publication__case=versions["A01"], student=s[name])
             for name in STUDENTS[:9]}
    a01_first_submit(s["demo_student01"], tasks["demo_student01"], a01_vouchers())
    a01_first_submit(s["demo_student02"], tasks["demo_student02"], a01_vouchers(wrong=True))
    a01_return(teacher, tasks["demo_student02"])
    a01_resubmit(s["demo_student02"], tasks["demo_student02"], a01_vouchers())
    a01_first_submit(s["demo_student03"], tasks["demo_student03"], a01_vouchers(wrong=True))
    a01_return(teacher, tasks["demo_student03"])
    a01_first_submit(s["demo_student04"], tasks["demo_student04"], a01_vouchers())
    a01_approve(teacher, tasks["demo_student04"])
    a01_draft(s["demo_student05"], tasks["demo_student05"])
    # 二班 A01：已提交待审阅、草稿已保存、尚未开始。
    second = {name: Task.objects.get(publication__classroom=two, publication__case=versions["A01"], student=s[name])
              for name in STUDENTS[9:]}
    a01_first_submit(s["demo_student10"], second["demo_student10"], a01_vouchers())
    a01_draft(s["demo_student11"], second["demo_student11"])

    # T2 / T7：内置 B01 小组任务，覆盖通过、审核退回留痕、待审核与待制单。
    publish_tasks(one, versions["B01"], key("builtin", one.pk, "B01"))
    publish_tasks(two, versions["B01"], key("builtin", two.pk, "B01"))
    for classroom, teams, owner, targets in (
        (one, one_teams, teacher, ("approved", "submitted_with_return", "assigned")),
        (two, two_teams, other, ("review",)),
    ):
        for (team, members), target in zip(teams, targets):
            task = Task.objects.get(publication__classroom=classroom, publication__case=versions["B01"], team=team)
            b01_scenario(task, owner, members, target)
    out("内置任务就绪：A01 个人任务 2 个班级状态全覆盖，B01 小组任务含分岗留痕与教师审阅。")


# ---------------------------------------------------------------- 自主实训成绩与错题

def ensure_practice(users, versions, out):
    case = versions["A01"]
    s = {name: users[name] for name in STUDENTS}

    def completed(student):
        return PracticeAttempt.objects.filter(student=student, completed_at__isnull=False).count()

    def finish(student, vouchers):
        attempt = start_attempt(student, case)
        save_attempt(attempt.pk, student, vouchers, attempt.revision, submit=True)

    # demo_student01：先有一次带错题的成绩，再练一次满分，形成历史成绩与错题记录。
    if completed(s["demo_student01"]) < 1:
        finish(s["demo_student01"], a01_vouchers(wrong=True))
    if completed(s["demo_student01"]) < 2:
        finish(s["demo_student01"], a01_vouchers())
    # demo_student02：一次带错题的已完成成绩。
    if completed(s["demo_student02"]) < 1:
        finish(s["demo_student02"], a01_vouchers(wrong=True))
    # demo_student10（二班）：一次带错题的已完成成绩，便于二班学生体验成绩与错题复盘。
    if completed(s["demo_student10"]) < 1:
        finish(s["demo_student10"], a01_vouchers(wrong=True))
    # demo_student03：进行中的自主实训草稿。
    attempt = start_attempt(s["demo_student03"], case)
    if attempt.completed_at is None and attempt.revision == 0:
        save_attempt(attempt.pk, s["demo_student03"], a01_vouchers(), attempt.revision, submit=False)
    out("自主实训就绪：历史成绩、错题记录与进行中草稿均由真实评分服务生成。")


def provision(password, out=print):
    users = ensure_users(password, out)
    classrooms = ensure_classrooms(users, out)
    versions = ensure_cases(users["demo_teacher"], out)
    ensure_builtin_tasks(users, classrooms, versions, out)
    ensure_dynamic_tasks(users, classrooms, versions, out)
    ensure_practice(users, versions, out)
    return {
        "teachers": len(TEACHERS), "students": len(STUDENTS), "classrooms": len(CLASSROOMS),
        "teams": Team.objects.count(), "cases": len(versions),
        "tasks": Task.objects.count(),
        "dynamic_submissions": sum(task.dynamic_submissions.count() for task in Task.objects.all()),
    }
