from django.db import models


class VoucherDraft(models.Model):
    task = models.OneToOneField("teaching.Task", on_delete=models.CASCADE)
    vouchers = models.JSONField()
    version = models.PositiveIntegerField(default=1)


class VoucherSubmission(models.Model):
    event = models.OneToOneField(
        "teaching.TaskEvent", on_delete=models.PROTECT, related_name="voucher_submission"
    )
    vouchers = models.JSONField()
