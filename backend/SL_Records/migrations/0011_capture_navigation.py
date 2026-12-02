from django.db import migrations


def install_capture_navigation(apps, schema_editor):
    Module = apps.get_model("Platform_Core", "ModuleDefinition")
    Section = apps.get_model("Platform_Core", "WorkspaceMenuSection")
    Item = apps.get_model("Platform_Core", "WorkspaceMenuItem")
    section = Section.objects.filter(key="records").first()
    module = Module.objects.filter(slug="records").first()
    if section and module:
        Item.objects.update_or_create(section=section, key="capture", defaults={
            "title": "Scanner & OCR", "route_path": "/records/capture",
            "api_path": "/api/records/capture-health/", "icon": "folder",
            "required_module": module, "required_permission": "SL_Records.manage_record_configuration",
            "sort_order": 5, "is_active": True,
            "metadata": {"required_any_permissions": ["SL_Records.manage_record_configuration"]},
        })


class Migration(migrations.Migration):
    dependencies = [("SL_Records", "0010_captureprofile_branch")]
    operations = [migrations.RunPython(install_capture_navigation, migrations.RunPython.noop)]
