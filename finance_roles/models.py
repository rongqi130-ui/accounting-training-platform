from django.conf import settings
from django.db import models
from django.db.models import F, Q

from .case_b01 import OPENING_BANK, PAYABLE


class Exercise(models.Model):
    class Stage(models.TextChoices):
        READY = "ready", "待制单"
        REVIEW = "review", "待审核"
        RETURNED = "returned", "审核退回"
        PAYMENT = "payment", "待出纳付款"
        PAID = "paid", "已模拟付款"

    task = models.OneToOneField("teaching.Task", on_delete=models.PROTECT, related_name="finance_exercise")
    maker = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    cashier = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    stage = models.CharField(max_length=10, choices=Stage, default=Stage.READY)
    revision = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(~Q(maker=F("reviewer")) & ~Q(maker=F("cashier")) & ~Q(reviewer=F("cashier"))),
                name="b01_distinct_role_members",
            ),
        ]


class Handoff(models.Model):
    class Action(models.TextChoices):
        ASSIGNED = "assigned", "教师分配岗位"
        SUBMITTED = "submitted", "制单提交审核"
        RETURNED = "returned", "审核退回"
        AUTHORIZED = "authorized", "审核同意付款"
        PAID = "paid", "出纳登记模拟付款"
        SUPPLEMENTED = "supplemented", "制单补充说明并重提"

    exercise = models.ForeignKey(Exercise, on_delete=models.PROTECT, related_name="handoffs")
    action = models.CharField(max_length=16, choices=Action)
    stage = models.CharField(max_length=10, choices=Exercise.Stage)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]


class PaymentRequest(models.Model):
    handoff = models.OneToOneField(Handoff, on_delete=models.PROTECT, related_name="application")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    purpose = models.CharField(max_length=150)
    supporting_note = models.CharField(max_length=500, blank=True)


class Posting(models.Model):
    exercise = models.OneToOneField(Exercise, on_delete=models.PROTECT, related_name="posting")
    application = models.OneToOneField(PaymentRequest, on_delete=models.PROTECT)
    handoff = models.OneToOneField(Handoff, on_delete=models.PROTECT)
    receipt_reference = models.CharField(max_length=24)

    @property
    def bank_balance(self):
        return OPENING_BANK - self.application.amount

    @property
    def payable_balance(self):
        return PAYABLE - self.application.amount
