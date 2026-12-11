from django.apps import AppConfig


class SignaturesConfig(AppConfig):
    name = "SL_Signatures"
    default_auto_field = "django.db.models.BigAutoField"
    sl_module_definition = {
        "slug": "digital-signatures", "name": "Digital Signature",
        "category": "operations", "is_core": False,
        "description": "Document signing, signatories, providers and signing evidence.",
    }
