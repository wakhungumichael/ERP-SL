# Copyright (c) 2026 Siakora Labs Limited. Author: Michael Wakhungu.
"""
Django settings for SL_ERP project.
"""
import importlib.util
import os
import json
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

from .product import load_product, default_product_profile, default_product_license_required

SL_PRODUCT = load_product(os.getenv("SL_PRODUCT_PROFILE", default_product_profile()))
SL_PRODUCT_PROFILE = SL_PRODUCT["id"]
SL_PRODUCT_MODULES = SL_PRODUCT["modules"]
SL_PRODUCT_APPS = tuple(item["app"] for item in SL_PRODUCT["definitions"].values())
SL_DEPLOYMENT_ID = os.getenv("SL_DEPLOYMENT_ID", "")


def env_list(name, default):
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    return [item.strip() for item in raw_value.split(",") if item.strip()]


def env_bool(name, default=False):
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    return raw_value.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name, default):
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    return int(raw_value)


SL_PRODUCT_AUTHORITY_ENABLED = env_bool("SL_PRODUCT_AUTHORITY_ENABLED", SL_PRODUCT_PROFILE == "erp" and not (BASE_DIR / "SL_ERP/distribution.json").exists())
SL_PRODUCT_BUILDER_ENABLED = env_bool("SL_PRODUCT_BUILDER_ENABLED", False)
SL_PRODUCT_NODE = os.getenv("SL_PRODUCT_NODE", "node")
SL_PRODUCT_BUILD_ROOT = os.getenv("SL_PRODUCT_BUILD_ROOT", "")
SL_LICENSE_SIGNING_KEY = os.getenv("SL_LICENSE_SIGNING_KEY", "")
SL_LICENSE_SIGNING_KEY_FILE = os.getenv("SL_LICENSE_SIGNING_KEY_FILE", "")
SL_PRODUCT_LICENSE_REQUIRED = env_bool("SL_PRODUCT_LICENSE_REQUIRED", default_product_license_required())
SL_LICENSE_PUBLIC_KEY = os.getenv("SL_LICENSE_PUBLIC_KEY", "")
SL_LICENSE_CERTIFICATE_FILE = os.getenv("SL_LICENSE_CERTIFICATE_FILE") or str(BASE_DIR / "private_config/product.license")
SL_LICENSE_AUTHORITY_URL = os.getenv("SL_LICENSE_AUTHORITY_URL", "")
SL_LICENSE_KEY = os.getenv("SL_LICENSE_KEY", "")
SL_LICENSE_AUTO_REFRESH = env_bool("SL_LICENSE_AUTO_REFRESH", True)
SL_PRODUCT_UPDATE_CHECKS = env_bool("SL_PRODUCT_UPDATE_CHECKS", True)

SECRET_KEY = os.getenv(
    "SECRET_KEY",
    "django-insecure-replit-sl-erp-change-in-production",
)

DEBUG = env_bool("DEBUG", default=True)

# Optional public browser URL used in links sent by email when the API and UI
# are hosted on different origins (for example, Vite on :5173 in development).
ERP_FRONTEND_URL = os.getenv(
    "ERP_FRONTEND_URL",
    "http://localhost:5173" if DEBUG else "",
).rstrip("/")

ALLOWED_HOSTS = env_list(
    "ALLOWED_HOSTS",
    ["*"] if DEBUG else ["erp.siakoralabs.co.ke", "217.21.122.58", "localhost", "127.0.0.1"],
)

CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", [
    # Local development (VS Code / any machine)
    "http://localhost:3000",
    "http://localhost:5173",
    "http://localhost:8000",
    "http://localhost:8080",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:8000",
    "http://127.0.0.1:8080",
    # SL ERP production domain. Environment variables can add other domains.
    "https://erp.siakoralabs.co.ke",
    "http://erp.siakoralabs.co.ke",
])

INSTALLED_APPS = [
    "unfold",
    "unfold.contrib.filters",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "Platform_Core",
    "Platform_API",
    "SL_Budgeting",
    "SL_Weighbridge",
    "SL_HR",
    "SL_Procurement",
    "SL_CRM",
    "SL_Sales",
    "SL_Inventory",
    "SL_Ticketing",
    "SL_Projects",
    "SL_Records",
    "SL_Signatures",
    "SL_SIEM",
    "rest_framework",
    "rest_framework.authtoken",
    "django_filters",
    "corsheaders",
    "django_extensions",
]

if SL_PRODUCT_PROFILE != "erp":
    INSTALLED_APPS = [app for app in INSTALLED_APPS if not app.startswith("SL_") or app in SL_PRODUCT_APPS]
    # Fresh standalone databases have their own checked-in baseline. Never
    # replace the full ERP migration graph or fake-apply this to an ERP database.
    MIGRATION_MODULES = {app: f"product_migrations.{SL_PRODUCT['migration_family']}.{app}" for app in SL_PRODUCT_APPS}
    # SIEM has an independent migration graph; only Platform Core reuses the
    # established standalone baseline. Existing ERP migrations remain intact.
    if "SL_SIEM" in SL_PRODUCT_APPS:
        MIGRATION_MODULES["SL_SIEM"] = "SL_SIEM.migrations"

# Conditionally add rangefilter if available
try:
    import rangefilter
    INSTALLED_APPS.append("rangefilter")
except ImportError:
    pass

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "Platform_Core.product_licensing.ProductLicenseMiddleware",
    "Platform_Core.middleware.AuditRequestMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

if importlib.util.find_spec("whitenoise") is not None:
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")

ROOT_URLCONF = "SL_ERP.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "SL_ERP.wsgi.application"

# ── Database ──────────────────────────────────────────────────────────────────
# Uses DATABASE_URL from Replit environment if available
_database_url = os.getenv("DATABASE_URL")
if _database_url:
    DATABASES = {
        "default": dj_database_url.parse(_database_url, conn_max_age=600)
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": os.getenv("DB_ENGINE", "django.db.backends.postgresql"),
            "NAME": os.getenv("DB_NAME", "sl_erp"),
            "USER": os.getenv("DB_USER", "slabs"),
            "PASSWORD": os.getenv("DB_PASSWORD", "slabs321"),
            "HOST": os.getenv("DB_HOST", "localhost"),
            "PORT": os.getenv("DB_PORT", "5432"),
        }
    }

# ── Password validation ───────────────────────────────────────────────────────
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ── Internationalization ──────────────────────────────────────────────────────
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Africa/Nairobi"
USE_I18N = True
USE_TZ = True

# ── Static & media files ──────────────────────────────────────────────────────
STATIC_URL = os.getenv("STATIC_URL", "/static/")
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_STORAGE = "whitenoise.storage.CompressedManifestStaticFilesStorage"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
RECORDS_STORAGE_ROOT = Path(os.getenv("RECORDS_STORAGE_ROOT", str(BASE_DIR / "private_records")))

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ── REST Framework ────────────────────────────────────────────────────────────
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework.authentication.SessionAuthentication",
        "rest_framework.authentication.BasicAuthentication",
        "rest_framework.authentication.TokenAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": env_int("API_PAGE_SIZE", 50),
}

# ── CORS ──────────────────────────────────────────────────────────────────────
CORS_ALLOW_ALL_ORIGINS = env_bool("CORS_ALLOW_ALL_ORIGINS", default=DEBUG)
CORS_ALLOW_CREDENTIALS = True
CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS", [])

USE_X_FORWARDED_HOST = env_bool("USE_X_FORWARDED_HOST", default=not DEBUG)
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", default=False)
SESSION_COOKIE_SECURE = env_bool("SESSION_COOKIE_SECURE", default=not DEBUG)
CSRF_COOKIE_SECURE = env_bool("CSRF_COOKIE_SECURE", default=not DEBUG)

# ── Indicator / weighbridge hardware settings ─────────────────────────────────
INDICATOR_API_BASE_URL = os.getenv(
    'INDICATOR_API_BASE_URL',
    'https://ws.metrixws.co.ke',
)
INDICATOR_API_ID = os.getenv('INDICATOR_API_ID', '1')
INDICATOR_REQUEST_TIMEOUT = env_int('INDICATOR_REQUEST_TIMEOUT', 5)
INDICATOR_STABLE_WEIGHT_URL = os.getenv(
    'INDICATOR_STABLE_WEIGHT_URL',
    f"{INDICATOR_API_BASE_URL.rstrip('/')}/live_weight",
)
INDICATOR_LIVE_WEIGHT_URL = os.getenv(
    'INDICATOR_LIVE_WEIGHT_URL',
    f"{INDICATOR_API_BASE_URL.rstrip('/')}/live_weight",
)
INDICATOR_LIVE_WEIGHT_STREAM_URL = os.getenv(
    'INDICATOR_LIVE_WEIGHT_STREAM_URL',
    f"{INDICATOR_API_BASE_URL.rstrip('/')}/api/indicators/{INDICATOR_API_ID}/live_weight_stream/",
)

# ── Platform settings ─────────────────────────────────────────────────────────
PLATFORM_NAME = os.getenv("PLATFORM_NAME", "SL-ERP Platform")
PLATFORM_CODE = os.getenv("PLATFORM_CODE", "sl-erp")
DEFAULT_TENANT_CODE = os.getenv("DEFAULT_TENANT_CODE", "default")
ENABLED_PLATFORM_MODULES = env_list(
    "ENABLED_PLATFORM_MODULES",
    ["core", "users", "commercial-weighbridge", "payments", "accounting"],
)

# ── Email ─────────────────────────────────────────────────────────────────────
# Prints emails to the console in development.
# Override EMAIL_BACKEND, EMAIL_HOST, EMAIL_PORT, etc. in production via env vars.
EMAIL_BACKEND    = os.environ.get("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST       = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT       = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_USE_TLS    = os.environ.get("EMAIL_USE_TLS", "True") == "True"
EMAIL_HOST_USER  = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "noreply@siakralabs.co.ke")

# ── Celery ────────────────────────────────────────────────────────────────────
# Broker: defaults to Redis on localhost; override via CELERY_BROKER_URL env var.
# The in-process APScheduler-style thread (SL_Weighbridge.apps) handles the sweep
# even when no external Celery worker is running, so the broker is optional.
CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")
CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/0")
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_TRACK_STARTED = True

# Periodic tasks (Celery beat).
# The sweep task is also executed by the in-process background thread so events
# are promoted to discrepancies even without a Celery worker or Redis.
from celery.schedules import crontab  # noqa: E402
CELERY_BEAT_SCHEDULE = {
    "sweep-signing-jobs": {"task": "SL_Signatures.tasks.sweep_signing_jobs", "schedule": crontab(minute="*")},
    "check-product-updates": {"task": "Platform_Core.tasks.check_product_updates", "schedule": crontab(minute="15")},
    "refresh-product-license": {"task": "Platform_Core.tasks.refresh_product_license", "schedule": crontab(minute="0")},
    "sweep-overweight-discrepancies": {
        "task": "SL_Weighbridge.tasks.sweep_overweight_discrepancies",
        # Every 10 minutes
        "schedule": crontab(minute="*/10"),
    },
    "send-project-reminders": {
        "task": "SL_Projects.tasks.send_project_reminders",
        # One daily in-app reminder sweep after the working day begins.
        "schedule": crontab(hour="8", minute="0"),
    },
    "index-records": {"task": "SL_Records.tasks.index_records", "schedule": crontab(minute="*/5")},
    "send-records-reminders": {"task": "SL_Records.tasks.send_records_reminders", "schedule": crontab(hour="8", minute="15")},
}
CELERY_BEAT_SCHEDULE = {key: value for key, value in CELERY_BEAT_SCHEDULE.items()
                        if value["task"].split(".")[0] in SL_PRODUCT_APPS}

SIGNING_CREDENTIAL_KEY = os.getenv("SIGNING_CREDENTIAL_KEY", "")
SIGNING_WEBHOOK_ALLOWED_HOSTS = env_list("SIGNING_WEBHOOK_ALLOWED_HOSTS", [])
SIGNING_MESSAGING_ALLOWED_HOSTS = env_list("SIGNING_MESSAGING_ALLOWED_HOSTS", [])
SIGNING_STORAGE_ROOT = os.getenv("SIGNING_STORAGE_ROOT", str(BASE_DIR / "private_records"))
SIGNING_STORAGE_ALIAS = os.getenv("SIGNING_STORAGE_ALIAS", "")
SIGNING_LIBREOFFICE_PATH = os.getenv("SIGNING_LIBREOFFICE_PATH", "")
SIGNING_SELF_REGISTRATION = env_bool("SIGNING_SELF_REGISTRATION", SL_PRODUCT_PROFILE == "signatures")
SIGNING_TRIAL_PACKAGE_CODE = os.getenv("SIGNING_TRIAL_PACKAGE_CODE", "starter")

# ── Logging ───────────────────────────────────────────────────────────────────
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {"class": "logging.StreamHandler"},
    },
    "root": {
        "handlers": ["console"],
        "level": "WARNING",
    },
    "loggers": {
        "django": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}

# Records inspection is local and opt-in. Required checks fail closed if not configured.
# SQLite is a local development option. Acquire write transactions up front on
# supported Django versions so concurrent audit/notification requests cannot
# cause a read-to-write lock upgrade failure during a records approval.
if DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3":
    import django as _records_django
    _sqlite_options = DATABASES["default"].setdefault("OPTIONS", {})
    _sqlite_options.setdefault("timeout", 30)
    if _records_django.VERSION >= (5, 1):
        _sqlite_options.setdefault("transaction_mode", "IMMEDIATE")

RECORDS_MALWARE_SCANNER = os.getenv("RECORDS_MALWARE_SCANNER", "")
RECORDS_CLAMD_HOST = os.getenv("RECORDS_CLAMD_HOST", "")
RECORDS_CLAMD_PORT = int(os.getenv("RECORDS_CLAMD_PORT", "3310"))
RECORDS_REQUIRE_MALWARE_SCAN = env_bool("RECORDS_REQUIRE_MALWARE_SCAN", False)
RECORDS_SIGNATURE_TRUST_ROOTS = env_list("RECORDS_SIGNATURE_TRUST_ROOTS", [])
DOCUMENT_SIGNATURE_TRUST_ROOTS = env_list("DOCUMENT_SIGNATURE_TRUST_ROOTS", RECORDS_SIGNATURE_TRUST_ROOTS)
# Profiles contain operator-managed paths and environment variable names only.
# Never serialize this registry or include keys/passwords in product exports.
DIGITAL_SIGNATURE_PROFILES = json.loads(os.getenv("DIGITAL_SIGNATURE_PROFILES", "{}"))
DIGITAL_SIGNATURE_STORAGE_ROOT = Path(os.getenv("DIGITAL_SIGNATURE_STORAGE_ROOT", str(BASE_DIR / "private_records")))
RECORDS_REQUIRE_VALID_SIGNATURE = env_bool("RECORDS_REQUIRE_VALID_SIGNATURE", False)

# Use a private Django storage backend; object locking is configured/enforced by
# the chosen storage service, never inferred from the records lifecycle state.
RECORDS_STORAGE_CLASS = os.getenv("RECORDS_STORAGE_CLASS", "django.core.files.storage.FileSystemStorage")
import json as _records_json
RECORDS_STORAGE_OPTIONS = _records_json.loads(os.getenv("RECORDS_STORAGE_OPTIONS", "{}"))
RECORDS_SCAN_SOURCES = _records_json.loads(os.getenv("RECORDS_SCAN_SOURCES", "{}"))
RECORDS_TESSERACT_COMMAND = os.getenv("RECORDS_TESSERACT_COMMAND", "tesseract")
RECORDS_PDFTOPPM_COMMAND = os.getenv("RECORDS_PDFTOPPM_COMMAND", "pdftoppm")
RECORDS_OFFICE_CONVERTER = os.getenv("RECORDS_OFFICE_CONVERTER", "soffice")
RECORDS_PUBLIC_URL = os.getenv("RECORDS_PUBLIC_URL", "http://127.0.0.1:5173").rstrip("/")
RECORDS_CONNECTOR_KEY = os.getenv("RECORDS_CONNECTOR_KEY", "")
RECORDS_MICROSOFT_SECRETS = _records_json.loads(os.getenv("RECORDS_MICROSOFT_SECRETS", "{}"))
# Operator-managed Office deployment; editing is opt-in after applying the
# session migration and validating HTTPS retrieval and save callbacks.
RECORDS_ONLYOFFICE_URL = os.getenv("RECORDS_ONLYOFFICE_URL", "").rstrip("/")
RECORDS_ONLYOFFICE_JWT_SECRET = os.getenv("RECORDS_ONLYOFFICE_JWT_SECRET", "")
# Optional private CA, for an operator-managed document server certificate.
RECORDS_ONLYOFFICE_CA_CERT = os.getenv("RECORDS_ONLYOFFICE_CA_CERT", "")
RECORDS_ONLYOFFICE_EDITING_ENABLED = env_bool("RECORDS_ONLYOFFICE_EDITING_ENABLED", False)
RECORDS_ONLYOFFICE_ERP_ORIGIN = os.getenv("RECORDS_ONLYOFFICE_ERP_ORIGIN", RECORDS_PUBLIC_URL).rstrip("/")
