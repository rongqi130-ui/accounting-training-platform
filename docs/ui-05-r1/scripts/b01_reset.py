"""把隔离库里的 B01 任务重置到可重新分配岗位的状态（仅用于本地证据库）。"""
import django

django.setup()

from finance_roles.models import Exercise, Handoff, PaymentRequest, Posting  # noqa: E402
from teaching.models import Task  # noqa: E402

task_id = int(__import__("sys").argv[1]) if len(__import__("sys").argv) > 1 else 7
task = Task.objects.get(pk=task_id)
exercises = Exercise.objects.filter(task=task)
Posting.objects.filter(exercise__in=exercises).delete()
PaymentRequest.objects.filter(handoff__exercise__in=exercises).delete()
Handoff.objects.filter(exercise__in=exercises).delete()
exercises.delete()
Task.objects.filter(pk=task.pk).update(status=Task.Status.PENDING)
print(f"reset task {task.pk} status={task.status} exercises={exercises.count()}")
