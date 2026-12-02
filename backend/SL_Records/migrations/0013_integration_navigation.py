from django.db import migrations


def install(apps, schema_editor):
    Module = apps.get_model("Platform_Core", "ModuleDefinition")
    Section = apps.get_model("Platform_Core", "WorkspaceMenuSection")
    Item = apps.get_model("Platform_Core", "WorkspaceMenuItem")
    section = Section.objects.filter(key="records").first()
    module = Module.objects.filter(slug="records").first()
    if section and module:
        Item.objects.update_or_create(section=section, key="integrations", defaults={
            "title": "Integrations", "route_path": "/records/integrations",
            "api_path": "/api/records/microsoft/settings/", "icon": "folder",
            "required_module": module, "required_permission": "SL_Records.view_document",
            "sort_order": 6, "is_active": True,
            "metadata": {"required_any_permissions": ["SL_Records.view_document"]},
        })


class Migration(migrations.Migration):
    dependencies = [("SL_Records", "0012_document_connectors")]
    operations = [migrations.RunPython(install, migrations.RunPython.noop)]
