from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("Platform_Core", "0003_product_updates")]
    operations = [
        migrations.AddField(model_name="productentitlement", name="reported_release",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="reported_installations", to="Platform_Core.productrelease")),
        migrations.AddField(model_name="productentitlement", name="last_update_check_at",
            field=models.DateTimeField(blank=True, null=True)),
    ]
