from datetime import date
from django.db import migrations


def seed(apps, schema_editor):
    alias = schema_editor.connection.alias
    Provider = apps.get_model("SL_Signatures", "Provider")
    # Directory evidence verified against the regulator; no API integrations implied.
    source = "https://www.ca.go.ke/index.php/license-application-forms-fees"
    directory = [
        ("geda", "GEDA Limited", "TL/E-CSP/00001"),
        ("tendaworld", "Tendaworld Limited", "TL/E-CSP/00791"),
        ("emudhra", "eMudhra Technologies Limited", "TL/E-CSP/00007"),
        ("icta", "Information and Communication Technology Authority (ICTA)", "TL/E-CSP/00002"),
        ("sinam", "Sinam Solutions Limited", "TL/E-CSP/00013"),
        ("rcfi", "Reprodrive Centre for Innovation Limited (RCFI)", "TL/E-CSP/00014"),
        ("centric", "Centric Limited", "TLP/E-CSP/00015"),
    ]
    for code, name, reference in directory:
        Provider.objects.using(alias).get_or_create(code=code, defaults={"name": name,
            "accreditation": "accredited", "accreditation_reference": reference,
            "verified_on": date(2026, 12, 5), "verification_source": source, "active": False})
    Package = apps.get_model("SL_Signatures", "Package")
    for code, name, amount, included in [("starter", "Starter", 1500, 20), ("business", "Business", 5000, 100),
        ("professional", "Professional", 12000, 300), ("enterprise", "Enterprise", None, None)]:
        Package.objects.using(alias).get_or_create(code=code, defaults={"name": name,
            "monthly_fee": amount, "included_transactions": included})
    Section = apps.get_model("Platform_Core", "WorkspaceMenuSection")
    Item = apps.get_model("Platform_Core", "WorkspaceMenuItem")
    Module = apps.get_model("Platform_Core", "ModuleDefinition")
    module, _ = Module.objects.using(alias).get_or_create(slug="digital-signatures", defaults={
        "name": "Digital Signature", "is_core": False})
    section, _ = Section.objects.using(alias).get_or_create(key="workflows", defaults={
        "title": "Workflows", "icon": "git-branch", "sort_order": 80, "is_active": True})
    Item.objects.using(alias).get_or_create(section=section, key="signing-engine", defaults={
        "title": "Document signing", "icon": "pen-line", "route_path": "/signing",
        "api_path": "/api/signing/v1/overview/", "required_permission": "SL_Signatures.signature_view",
        "required_module": module, "sort_order": 16, "is_active": True})


class Migration(migrations.Migration):
    dependencies = [("SL_Signatures", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
