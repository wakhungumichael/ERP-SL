from django.db import migrations


def configure(apps, schema_editor):
    from SL_SIEM.provisioning import configure_navigation
    configure_navigation(apps, schema_editor.connection.alias)


class Migration(migrations.Migration):
    dependencies = [("SL_SIEM", "0001_initial")]
    operations = [migrations.RunPython(configure, migrations.RunPython.noop)]
