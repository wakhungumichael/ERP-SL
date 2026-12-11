from django.db import migrations


def configure(apps, schema_editor):
    Section = apps.get_model("Platform_Core", "WorkspaceMenuSection")
    Item = apps.get_model("Platform_Core", "WorkspaceMenuItem")
    alias = schema_editor.connection.alias
    section, _ = Section.objects.using(alias).get_or_create(key="workflows", defaults={
        "title": "Workflows", "icon": "git-branch", "sort_order": 80, "is_active": True})
    Item.objects.using(alias).update_or_create(section=section, key="digital-signatures", defaults={
        "title": "Digital signatures", "icon": "pen-line", "route_path": "/platform/signatures",
        "api_path": "/api/platform/digital-signatures/requests/", "required_module": None,
        "required_permission": "", "metadata": {"required_any_permissions": [
            "Platform_Core.request_digital_signature", "Platform_Core.apply_digital_signature"]},
        "sort_order": 15, "is_active": True})


class Migration(migrations.Migration):
    dependencies = [("Platform_Core", "0084_digitalsignaturerequest_digitalsigningpolicy")]
    operations = [migrations.RunPython(configure, migrations.RunPython.noop)]
