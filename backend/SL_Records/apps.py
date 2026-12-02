from django.apps import AppConfig


class SlRecordsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "SL_Records"
    verbose_name = "EDRMS"
    sl_module_definition = {
        "slug": "records", "name": "EDRMS", "category": "shared",
        "scope": "organization",
        "description": "Central document repository, configurable metadata, registry and records lifecycle.",
    }
