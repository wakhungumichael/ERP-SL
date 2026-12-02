from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("Platform_Core", "0002_product_distribution_control")]
    operations = [
        migrations.AddField(model_name="productrelease", name="release_notes", field=models.TextField(blank=True)),
        migrations.AddField(model_name="productrelease", name="published_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.CreateModel(name="ProductUpdateState", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("checked_at", models.DateTimeField(blank=True, null=True)),
            ("available", models.JSONField(default=dict)),
            ("error", models.CharField(blank=True, max_length=250)),
            ("approved_release", models.UUIDField(blank=True, null=True)),
            ("approved_at", models.DateTimeField(blank=True, null=True)),
        ]),
    ]
