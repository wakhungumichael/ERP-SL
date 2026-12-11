from django.db import migrations


def register(apps, schema_editor):
    from SL_SIEM.provisioning import configure_navigation
    configure_navigation(apps, schema_editor.connection.alias)


class Migration(migrations.Migration):
    dependencies = [('SL_SIEM', '0008_endpoint_agent_version_endpoint_cluster_node_and_more')]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
