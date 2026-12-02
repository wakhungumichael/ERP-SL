# Copyright (c) 2026 Siakora Labs Limited. Author: Michael Wakhungu.
from django.apps import AppConfig
from django.db.utils import OperationalError, ProgrammingError


def guard_product_database(sender, using, **kwargs):
    """Reject ERP history before a standalone baseline can touch its schema."""
    from django.conf import settings
    if settings.SL_PRODUCT_PROFILE == "erp":
        return
    from django.core.management.base import CommandError
    from django.db import connections
    from django.db.migrations.recorder import MigrationRecorder
    from django.db.migrations.loader import MigrationLoader
    connection = connections[using]
    recorded = MigrationRecorder(connection).applied_migrations()
    loader = MigrationLoader(connection, ignore_no_migrations=True)
    for key in recorded:
        app, _name = key
        if (app.startswith("SL_") and app not in settings.SL_PRODUCT_APPS) or (app in settings.SL_PRODUCT_APPS and key not in loader.disk_migrations):
            raise CommandError("This database contains another product's migration history. Use a new database for a standalone product; no conversion was performed.")


def sync_modules_after_migrate(sender, **kwargs):
    from .module_registry import sync_module_definitions

    try:
        sync_module_definitions()
    except (OperationalError, ProgrammingError):
        # Some migrate phases run before the platform tables exist.
        return


class PlatformCoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "Platform_Core"
    sl_module_definition = {
        "slug": "platform-core",
        "name": "Platform Core",
        "category": "core",
        "is_core": True,
        "description": "Tenant management, user auth, roles, and workspace configuration.",
    }

    def ready(self):
        from django.db.models.signals import post_migrate, pre_migrate

        from . import audit  # noqa: F401

        audit.register_audit_signals()
        audit.register_auth_signals()
        post_migrate.connect(sync_modules_after_migrate, sender=self, dispatch_uid="platform-core-sync-modules")
        pre_migrate.connect(guard_product_database, sender=self, dispatch_uid="platform-core-product-database")
