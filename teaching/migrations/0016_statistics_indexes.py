from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("teaching", "0015_rejected_message")]

    operations = [
        migrations.AddIndex(
            model_name="task",
            index=models.Index(fields=["publication", "status"], name="task_pub_status_idx"),
        ),
        migrations.AddIndex(
            model_name="taskevent",
            index=models.Index(fields=["task", "created_at", "status"], name="task_event_trend_idx"),
        ),
        migrations.AddIndex(
            model_name="dynamicsubmission",
            index=models.Index(fields=["task", "-score", "-attempt"], name="sub_task_score_idx"),
        ),
    ]
