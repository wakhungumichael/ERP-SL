from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("SL_Records", "0014_scan_job_context")]
    operations = [
        migrations.AddField(model_name="scannerstation", name="connection_type", field=models.CharField(blank=True, max_length=16)),
        migrations.AddField(model_name="scannerstation", name="adapter", field=models.CharField(blank=True, max_length=16)),
        migrations.AddField(model_name="scannerstation", name="device", field=models.CharField(blank=True, max_length=500)),
    ]
