from django.apps import AppConfig


class SLSiemConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "SL_SIEM"
    verbose_name = "SL SIEM"
    sl_module_definition = {
        "slug": "siem", "name": "SL SIEM", "category": "shared",
        "description": "Security monitoring, investigations and synthetic training.",
    }
