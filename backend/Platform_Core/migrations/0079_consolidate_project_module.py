from django.db import migrations


def consolidate_projects(apps, schema_editor):
    alias = schema_editor.connection.alias
    Module = apps.get_model("Platform_Core", "ModuleDefinition")
    PlanModule = apps.get_model("Platform_Core", "PlanModule")
    Activation = apps.get_model("Platform_Core", "TenantModuleActivation")
    Section = apps.get_model("Platform_Core", "WorkspaceMenuSection")
    Item = apps.get_model("Platform_Core", "WorkspaceMenuItem")
    legacy = Module.objects.using(alias).filter(slug="projects").first()
    if legacy is None:
        return
    canonical, _ = Module.objects.using(alias).get_or_create(
        slug="projects-tasks",
        defaults={"name": "Projects & Tasks", "category": "shared", "scope": "organization", "is_active": True},
    )
    # Preserve purchased access when only the obsolete module was selected.
    # Existing canonical activation states (including suspensions) take priority.
    for row in PlanModule.objects.using(alias).filter(module=legacy, is_enabled=True):
        current, created = PlanModule.objects.using(alias).get_or_create(
            plan_id=row.plan_id, module=canonical,
            defaults={"is_enabled": True, "usage_limit": row.usage_limit, "config": row.config},
        )
        if not created and not current.is_enabled:
            current.is_enabled = True
            current.save(using=alias, update_fields=["is_enabled", "updated_at"])
    for row in Activation.objects.using(alias).filter(module=legacy).exclude(status="disabled"):
        Activation.objects.using(alias).get_or_create(
            tenant_id=row.tenant_id, module=canonical,
            defaults={"subscription_id": row.subscription_id, "status": row.status,
                      "enabled_at": row.enabled_at, "expires_at": row.expires_at, "config": row.config},
        )
    PlanModule.objects.using(alias).filter(module=legacy).update(is_enabled=False)
    Activation.objects.using(alias).filter(module=legacy).update(status="disabled")
    Module.objects.using(alias).filter(pk=legacy.pk).update(is_active=False)
    Section.objects.using(alias).filter(module=legacy).update(is_active=False)
    Item.objects.using(alias).filter(required_module=legacy).update(is_active=False)


class Migration(migrations.Migration):
    dependencies = [("Platform_Core", "0078_tenant_document_qr_policy")]
    operations = [migrations.RunPython(consolidate_projects, migrations.RunPython.noop)]
