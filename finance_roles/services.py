from django.core.exceptions import ValidationError
from django.db import transaction

from teaching.models import Enrollment, Task
from teaching.services import record_task_action, visible_tasks

from .case_b01 import PAYABLE, RECEIPT_REFERENCE
from .models import Exercise, Handoff, PaymentRequest, Posting

ROLES = {"maker": "制单", "reviewer": "审核", "cashier": "出纳"}


def workbench_tasks(actor):
    return visible_tasks(actor).filter(
        publication__case__code="B01", publication__case__version=1,
        publication__case__mode="team", team__isnull=False,
    )


def available_actions(task, exercise, actor):
    if actor.pk == task.publication.classroom.teacher_id:
        if task.status in (Task.Status.PENDING, Task.Status.RETURNED) and (
            exercise is None or exercise.stage == Exercise.Stage.READY
        ):
            return ("assign",)
        return ()
    if exercise is None:
        return ()
    if actor.pk == exercise.maker_id:
        if exercise.stage in (Exercise.Stage.READY, Exercise.Stage.RETURNED):
            return ("apply",)
        if exercise.stage == Exercise.Stage.PAID and task.status == Task.Status.RETURNED:
            return ("supplement",)
    if actor.pk == exercise.reviewer_id and exercise.stage == Exercise.Stage.REVIEW:
        return ("authorize", "return")
    if actor.pk == exercise.cashier_id and exercise.stage == Exercise.Stage.PAYMENT:
        return ("pay",)
    return ()


def latest_application(exercise):
    return PaymentRequest.objects.filter(handoff__exercise=exercise).order_by("-pk").first()


def save_assignment(task, exercise, actor, values):
    roles = {name: values[name] for name in ROLES}
    members = {member.pk for member in roles.values()}
    active_members = Enrollment.objects.filter(
        classroom=task.publication.classroom, team=task.team,
        student_id__in=members, student__is_active=True,
    )
    if len(members) != len(ROLES) or active_members.count() != len(ROLES):
        raise ValidationError("三个岗位必须由不同的本组学生担任。")
    if exercise is None:
        exercise = Exercise.objects.create(task=task, **roles)
    else:
        for role, member in roles.items():
            setattr(exercise, role, member)
        exercise.save(update_fields=list(roles))
    note = "，".join(f"{label}：{roles[role].get_username()}" for role, label in ROLES.items())
    record_handoff(exercise, actor, Handoff.Action.ASSIGNED, Exercise.Stage.READY, note)


def record_handoff(exercise, actor, action, stage, note=""):
    exercise.stage = stage
    exercise.revision += 1
    exercise.save(update_fields=["stage", "revision"])
    return exercise.handoffs.create(actor=actor, action=action, stage=stage, note=note)


@transaction.atomic
def run_action(task_id, actor, action, values):
    task = workbench_tasks(actor).select_for_update(of=("self",)).get(pk=task_id)
    exercise = Exercise.objects.filter(task=task).first()
    if (action == "pay" and exercise and exercise.cashier_id == actor.pk
            and exercise.stage == Exercise.Stage.PAID):
        return "该笔模拟付款已登记，可在账务结果中查看。"
    if action not in available_actions(task, exercise, actor):
        raise ValidationError("当前岗位或流程状态不能执行此操作。")
    if values["revision"] != (exercise.revision if exercise else 0):
        raise ValidationError("岗位或流程已更新，请刷新后再操作。")
    if action == "assign":
        save_assignment(task, exercise, actor, values)
        return "岗位已保存。"

    kind, stage = Handoff.Action, Exercise.Stage
    if action == "apply":
        if values["amount"] != PAYABLE:
            raise ValidationError("付款金额须与本案例的应付账款一致。")
        handoff = record_handoff(exercise, actor, kind.SUBMITTED, stage.REVIEW, "提交模拟付款申请。")
        PaymentRequest.objects.create(
            handoff=handoff, amount=values["amount"], purpose=values["purpose"],
            supporting_note=values["supporting_note"],
        )
        return "付款申请已提交审核。"

    if action == "supplement":
        if not values["note"]:
            raise ValidationError("请填写退回后的补充说明。")
        record_task_action(task.pk, actor, "submit", values["note"], task.revision)
        record_handoff(exercise, actor, kind.SUPPLEMENTED, stage.PAID, values["note"])
        return "补充说明已提交教师评阅。"

    application = latest_application(exercise)
    if action == "return":
        if not values["note"]:
            raise ValidationError("请填写审核退回理由。")
        record_handoff(exercise, actor, kind.RETURNED, stage.RETURNED, values["note"])
        return "已退回制单岗修改。"

    if action == "authorize":
        if not application or not application.supporting_note:
            raise ValidationError("模拟附件说明缺失，请填写理由并退回制单岗。")
        record_handoff(exercise, actor, kind.AUTHORIZED, stage.PAYMENT, values["note"])
        return "审核已通过，等待出纳登记回执。"

    if not application or values["receipt_reference"] != RECEIPT_REFERENCE:
        raise ValidationError("请核对模拟付款申请和回执编号。")
    handoff = record_handoff(exercise, actor, kind.PAID, stage.PAID, values["receipt_reference"])
    Posting.objects.create(
        exercise=exercise, application=application, handoff=handoff,
        receipt_reference=values["receipt_reference"],
    )
    record_task_action(task.pk, actor, "submit", "B01 模拟付款已登记，提交教师评阅。", task.revision)
    return "模拟付款已登记，账务结果已生成。"
