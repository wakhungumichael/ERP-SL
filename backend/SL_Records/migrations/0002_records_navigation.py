from django.db import migrations


def install_navigation(apps, schema_editor):
    Module = apps.get_model("Platform_Core", "ModuleDefinition")
    Section = apps.get_model("Platform_Core", "WorkspaceMenuSection")
    Item = apps.get_model("Platform_Core", "WorkspaceMenuItem")
    module, _ = Module.objects.update_or_create(slug="records", defaults={
        "name": "Documents & Records", "category": "shared", "scope": "organization",
        "description": "Central document repository, metadata, registry and records lifecycle.", "is_active": True,
    })
    section, _ = Section.objects.update_or_create(key="records", defaults={"title": "Documents & Records", "icon": "folder", "module": module, "sort_order": 59, "is_active": True})
    for order, key, title, route, permission in [
        (1, "repository", "Document repository", "/records", "view_document"),
        (2, "registry", "Digital registry", "/records/registry", "view_document"),
        (3, "configuration", "Records configuration", "/records/configuration", "manage_record_configuration"),
    ]:
        Item.objects.update_or_create(section=section, key=key, defaults={
            "title": title, "route_path": route, "api_path": "/api/records/documents/", "icon": "folder",
            "required_module": module, "required_permission": f"SL_Records.{permission}", "sort_order": order,
            "is_active": True, "metadata": {"required_any_permissions": [f"SL_Records.{permission}"]},
        })


class Migration(migrations.Migration):
    dependencies = [("SL_Records", "0001_initial")]
    operations = [migrations.RunPython(install_navigation, migrations.RunPython.noop)]
