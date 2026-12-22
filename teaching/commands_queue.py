"""Versioned commands for independent practice, B01 and dynamic assessments."""
from uuid import UUID, uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from practice import draft_queue
from practice.services import DraftConflict
from .models import CommandReceipt

SALT = "teaching.command.v2"


def queue(request, kind, pk, action, data, back, success=None):
    target = draft_queue.topic() if kind == "practice" else draft_queue.task_topic()
    event = dict(schema=2, command=str(uuid4()), actor=request.user.pk, kind=kind,
                 pk=pk, action=action, data=data)
    ticket = signing.dumps([event["command"], request.user.pk, success or back], salt=SALT)
    try:
        draft_queue.publish(event, destination=target, key=str(pk).encode())
    except Exception as exc:
        raise ValidationError("消息送达未确认，请核对最新记录后再操作。") from exc
    return render(request, "teaching/command_wait.html", {
        "queue_ticket": ticket, "queue_check": reverse("command_receipt"), "queue_back": back,
    }, status=202)


@login_required
@never_cache
@require_POST
def receipt(request):
    try:
        command, actor, url = signing.loads(request.POST.get("ticket", ""), salt=SALT, max_age=600)
        if actor != request.user.pk:
            raise signing.BadSignature()
    except signing.BadSignature:
        return JsonResponse({"status": "expired"}, status=400)
    row = CommandReceipt.objects.filter(command_id=command, actor_id=actor).only("error").first()
    if not row:
        return JsonResponse({"status": "queued"}, status=202)
    if row.error:
        return JsonResponse({"status": "conflict", "message": row.error}, status=409)
    return JsonResponse({"status": "saved", "url": url})


def execute(actor, kind, pk, action, data):
    if kind == "practice":
        from practice.access import can_practice
        from practice.services import owned_attempts, save_attempt
        from basic_accounting.forms import voucher_forms
        from practice.views import vouchers_from
        if not can_practice(actor):
            raise PermissionDenied
        # owned_attempts joins the shared Case for display. Lock only the
        # student's attempt: locking the joined Case would serialize unrelated
        # students working on the same exercise in MySQL.
        attempt = owned_attempts(actor).select_related(None).only(
            "revision", "completed_at").select_for_update(of=("self",)).get(pk=pk)
        if attempt.completed_at or attempt.revision != data["revision"]:
            raise DraftConflict
        fields = draft_queue.voucher_fields(data["vouchers"])
        rows = voucher_forms(fields, {}, submitting=action == "submit")
        if not all(form.is_valid() for _, form in rows) or vouchers_from(rows) != data["vouchers"]:
            raise ValidationError("凭证内容无效，请重新核对。")
        save_attempt(pk, actor, data["vouchers"], data["revision"], submit=action == "submit")
    elif kind == "roles":
        from finance_roles.forms import ApplicationForm, AssignmentForm, NoteForm, ReceiptForm
        from finance_roles.services import run_action, workbench_tasks
        task = workbench_tasks(actor).get(pk=pk, publication__classroom__archived_at__isnull=True)
        if action == "assign":
            form = AssignmentForm(task, data)
        else:
            form = {"apply": ApplicationForm, "pay": ReceiptForm}.get(action, NoteForm)(data)
        if not form.is_valid():
            raise ValidationError("分岗表单已失效，请重新核对岗位及申请内容。")
        run_action(pk, actor, action, form.cleaned_data)
    else:
        from .dynamic_training import submit, return_to_student
        if action == "submit":
            submit(actor, pk, data["revision"], UUID(data["request_key"]))
        else:
            return_to_student(actor, pk, data["revision"], data["reason"])


@transaction.atomic
def apply_command(message, event):
    kind, pk, action = event.get("kind"), event.get("pk"), event.get("action")
    actions = {"practice": ("submit", "save"), "dynamic": ("submit", "return"),
               "roles": ("assign", "apply", "authorize", "return", "pay", "supplement")}
    target = draft_queue.topic() if kind == "practice" else draft_queue.task_topic()
    if (message.topic() != target or message.key() != str(pk).encode()
            or not isinstance(kind, str) or action not in actions.get(kind, ())
            or type(pk) is not int or not 0 < pk <= 2**63 - 1
            or type(event.get("actor")) is not int or not 0 < event["actor"] <= 2**63 - 1
            or not isinstance(event.get("data"), dict)):
        raise draft_queue.InvalidEvent("Invalid command")
    data = event["data"]
    try:
        command_id = UUID(event["command"])
        if kind == "dynamic" and action == "submit":
            UUID(data["request_key"])
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        raise draft_queue.InvalidEvent("Invalid command identifier") from exc
    if kind != "roles" and (type(data.get("revision")) is not int or data["revision"] < 0):
        raise draft_queue.InvalidEvent("Invalid revision")
    if kind == "dynamic" and action == "return" and not isinstance(data.get("reason"), str):
        raise draft_queue.InvalidEvent("Invalid return reason")
    if kind == "practice":
        # Prove malformed nested input before creating a receipt or entering
        # business code; unexpected internal exceptions must still roll back.
        draft_queue.voucher_fields(data.get("vouchers"))
    if kind == "roles" and any(
        value is not None and type(value) not in (str, int) for value in data.values()
    ):
        raise draft_queue.InvalidEvent("Invalid role command data")
    digest = draft_queue.fingerprint(event)
    row, created = CommandReceipt.objects.get_or_create(
        command_id=command_id, defaults={"actor_id": event["actor"], "payload_fingerprint": digest})
    if not created:
        if row.actor_id != event["actor"] or (row.payload_fingerprint and row.payload_fingerprint != digest):
            raise draft_queue.InvalidEvent("Command identifier reused with different content")
        # Older receipts predate fingerprints. Keep their original deduplication
        # semantics for the recorded actor; there is no trustworthy payload to backfill.
        return False
    try:
        with transaction.atomic():
            actor = get_user_model().objects.get(pk=row.actor_id, is_active=True)
            execute(actor, kind, pk, action, event["data"])
    except ValidationError as exc:
        row.error = " ".join(exc.messages)
    except (PermissionDenied, ObjectDoesNotExist, DraftConflict):
        row.error = "记录已更新或当前账号无法操作，请返回核对。"
    if row.error:
        row.save(update_fields=["error"])
        return False
    return True
