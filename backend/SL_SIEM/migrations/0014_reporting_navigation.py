from django.db import migrations


def register(apps, schema_editor):
    from SL_SIEM.provisioning import configure_navigation
    configure_navigation(apps, schema_editor.connection.alias)


class Migration(migrations.Migration):
    dependencies = [('SL_SIEM', '0013_security_reporting_and_governance')]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
