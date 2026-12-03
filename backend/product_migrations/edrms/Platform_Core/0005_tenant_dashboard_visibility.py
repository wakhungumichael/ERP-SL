from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('Platform_Core', '0004_product_installation_reports')]
    operations = [migrations.AddField(model_name='tenantsettings', name='show_dashboard', field=models.BooleanField(default=True))]
