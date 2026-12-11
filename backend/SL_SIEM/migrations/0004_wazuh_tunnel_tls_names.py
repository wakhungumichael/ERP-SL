from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('SL_SIEM', '0003_wazuhconnection')]

    operations = [
        migrations.AddField(model_name='wazuhconnection', name='manager_tls_server_name',
            field=models.CharField(blank=True, default='', max_length=253)),
        migrations.AddField(model_name='wazuhconnection', name='indexer_tls_server_name',
            field=models.CharField(blank=True, default='', max_length=253)),
    ]
