"""Versioned classroom commands. Ownership and revisions are rechecked on consumption."""
import json
import logging

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import ValidationError
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from basic_accounting.case_a01 import is_a01
from basic_accounting.forms import voucher_forms
from basic_accounting.models import VoucherDraft, VoucherSubmission
from basic_accounting.services import save_workbook
from finance_roles.case_b01 import is_b01
from practice import draft_queue
from .models import Task
from .services import record_task_action, validate_task_action, visible_tasks

SALT = "teaching.task.v1"


def enqueue(task, actor, action, revision, payload, *, draft_version=None):
    if task.revision != revision or task.publication.classroom.archived_at:
        raise ValidationError("任务已更新或班级已归档，请刷新后查看。")
    if draft_version is None:
        validate_task_action(task, actor, action, payload, revision)
    else:
        current = VoucherDraft.objects.filter(task=task).values_list("version", flat=True).first() or 0
        if current != draft_version:
            raise ValidationError("草稿已更新，请刷新后查看。")
    event = dict(schema=1, task=task.pk, actor=actor.pk, action=action, revision=revision,
                 draft_version=draft_version, payload=payload)
    receipt = signing.dumps({**event, "payload": draft_queue.fingerprint(payload)}, salt=SALT)
    try:
        draft_queue.publish(event, destination=draft_queue.task_topic(), key=str(task.pk).encode())
    except Exception as exc:
        logging.getLogger(__name__).exception("Task delivery unconfirmed")
        raise ValidationError("暂未确认消息送达，请保留当前输入并核对任务状态。") from exc
    return receipt


def apply_task(message, event=None):
    if event is None:
        event = json.loads(message.value())
    if (event.get("schema") != 1 or not {"payload", "draft_version"} <= event.keys()
            or any(type(event.get(k)) is not int for k in ("task", "actor", "revision"))
            or not isinstance(event.get("action"), str)
            or (event["draft_version"] is not None and type(event["draft_version"]) is not int)
            or message.key() != str(event["task"]).encode()):
        raise draft_queue.InvalidEvent("Invalid task envelope")
    actor = get_user_model().objects.filter(pk=event["actor"], is_active=True).first()
    if actor is None:
        return False
    action, payload = event["action"], event["payload"]
    revision, version = event["revision"], event["draft_version"]
    try:
        task = visible_tasks(actor).get(pk=event["task"], publication__dynamic_assignment__isnull=True,
                                        publication__classroom__archived_at__isnull=True)
        if version is not None:
            if action not in ("save", "submit") or not is_a01(task.publication.case):
                raise draft_queue.InvalidEvent("Invalid workbook command")
            fields = draft_queue.voucher_fields(payload)
            rows = voucher_forms(fields, {}, submitting=action == "submit")
            if not all(form.is_valid() for _, form in rows) or payload != {
                source.code: form.voucher() for source, form in rows
            }:
                raise draft_queue.InvalidEvent("Invalid workbook payload")
            save_workbook(task.pk, actor, payload, revision, version, action == "submit")
        else:
            if action == "submit" and (is_a01(task.publication.case) or is_b01(task.publication.case)):
                raise draft_queue.InvalidEvent("Structured submission required")
            if not isinstance(payload, str) or len(payload) > 10000:
                raise draft_queue.InvalidEvent("Invalid task text")
            record_task_action(task.pk, actor, action, payload, revision)
    except (Task.DoesNotExist, ValidationError):
        return False
    return True


def outcome(task, event):
    revision, version = event["revision"], event["draft_version"]
    if task.revision == revision:
        if version is None:
            return "queued"
        draft = VoucherDraft.objects.filter(task=task).first()
        if (draft.version if draft else 0) == version:
            return "queued"
        if event["action"] == "save" and draft and draft.version == version + 1:
            if draft_queue.fingerprint(draft.vouchers) == event["payload"]:
                return "saved"
        return "conflict"
    expected = {"submit": "submitted", "approve": "approved", "return": "returned"}
    if task.revision != revision + 1 or expected.get(event["action"]) != task.status:
        return "conflict"
    last = task.events.order_by("-pk").first()
    if not last or last.actor_id != event["actor"] or last.status != task.status:
        return "conflict"
    payload = last.body
    if version is not None:
        payload = VoucherSubmission.objects.filter(event=last).values_list("vouchers", flat=True).first()
    return "saved" if draft_queue.fingerprint(payload) == event["payload"] else "conflict"


@login_required
@never_cache
@require_POST
def receipt(request, task_id):
    try:
        event = signing.loads(request.POST.get("ticket", ""), salt=SALT, max_age=600)
    except signing.BadSignature:
        return JsonResponse({"status": "expired"}, status=400)
    if event["actor"] != request.user.pk or event["task"] != task_id:
        raise Http404
    task = get_object_or_404(visible_tasks(request.user), pk=task_id)
    state = outcome(task, event)
    if state == "saved":
        name = "basic_accounting:edit" if event["action"] == "save" else "task"
        return JsonResponse({"status": state, "url": reverse(name, args=[task.pk])})
    return JsonResponse({"status": state}, status=202 if state == "queued" else 409)
