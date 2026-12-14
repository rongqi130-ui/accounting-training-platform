from django.core.exceptions import ValidationError
from django.db import transaction

from teaching.models import Task
from teaching.services import record_task_action, visible_tasks

from .case_a01 import is_a01
from .models import VoucherDraft, VoucherSubmission


@transaction.atomic
def save_workbook(task_id, student, vouchers, revision, draft_version, submit):
    task = visible_tasks(student).select_for_update(of=("self",)).get(pk=task_id)
    if (
        task.student_id != student.pk
        or getattr(task.publication, "dynamic_assignment", None)
        or not is_a01(task.publication.case)
        or task.status not in (Task.Status.PENDING, Task.Status.RETURNED)
    ):
        raise ValidationError("当前任务不能录入凭证。")

    draft = VoucherDraft.objects.filter(task=task).first()
    if task.revision != revision or (draft.version if draft else 0) != draft_version:
        raise ValidationError("任务或草稿已更新，请刷新后再操作。")

    if submit:
        event = record_task_action(task.pk, student, "submit", "已提交 A01 记账凭证。", revision)
        VoucherSubmission.objects.create(event=event, vouchers=vouchers)
        if draft:
            draft.delete()
    else:
        VoucherDraft.objects.update_or_create(
            task=task, defaults={"vouchers": vouchers, "version": draft_version + 1}
        )
