from django.db import migrations


def update_navigation(apps, schema_editor):
    Module = apps.get_model("Platform_Core", "ModuleDefinition")
    Section = apps.get_model("Platform_Core", "WorkspaceMenuSection")
    Item = apps.get_model("Platform_Core", "WorkspaceMenuItem")
    module = Module.objects.filter(slug="records").first()
    if not module:
        return
    module.name = "EDRMS"
    module.save(update_fields=["name"])
    section = Section.objects.filter(key="records").first()
    if not section:
        return
    section.title = "EDRMS"
    section.save(update_fields=["title"])
    for order, key, title, route in [
        (0, "home", "My workspace", "/records/home"),
        (4, "governance", "Disposition & holds", "/records/governance"),
    ]:
        Item.objects.update_or_create(section=section, key=key, defaults={
            "title": title, "route_path": route, "api_path": "/api/records/documents/", "icon": "folder",
            "required_module": module, "required_permission": "SL_Records.view_document", "sort_order": order,
            "is_active": True, "metadata": {"required_any_permissions": ["SL_Records.view_document"]},
        })


class Migration(migrations.Migration):
    dependencies = [("SL_Records", "0006_documentversion_inspection")]
    operations = [migrations.RunPython(update_navigation, migrations.RunPython.noop)]
