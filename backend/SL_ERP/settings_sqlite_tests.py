# Copyright (c) 2026 Siakora Labs Limited. Author: Michael Wakhungu.
from .settings import *  # noqa: F401,F403


DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "test_db.sqlite3",  # noqa: F405
    }
}

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.MD5PasswordHasher",
]

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

# Tests opt into scanner behavior explicitly; never contact an operator's daemon.
RECORDS_CLAMD_HOST = ""
RECORDS_MALWARE_SCANNER = ""
RECORDS_REQUIRE_MALWARE_SCAN = False
RECORDS_REQUIRE_VALID_SIGNATURE = False
RECORDS_SIGNATURE_TRUST_ROOTS = []
