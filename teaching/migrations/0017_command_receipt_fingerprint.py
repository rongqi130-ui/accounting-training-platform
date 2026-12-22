from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("teaching", "0016_statistics_indexes")]
    operations = [
        migrations.AddField(
            model_name="commandreceipt",
            name="payload_fingerprint",
            field=models.CharField(max_length=64, blank=True, default=""),
        ),
    ]
