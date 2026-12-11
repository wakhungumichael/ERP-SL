"""Encrypted integration credentials bound to an organization and purpose.

An optional dedicated key separates credential backups from the application
secret. Otherwise the deployment's existing SECRET_KEY is used with a distinct
derivation purpose. Neither key nor plaintext is stored in the database.
"""
import base64
import hashlib
import json
import os

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def _cipher():
    key = os.getenv("PLATFORM_CREDENTIAL_KEY")
    if not key:
        secret = settings.SECRET_KEY
        if not settings.DEBUG and (not secret or secret.startswith("django-insecure-")):
            raise ImproperlyConfigured("Configure a secure deployment SECRET_KEY or PLATFORM_CREDENTIAL_KEY before saving credentials.")
        key = base64.urlsafe_b64encode(hashlib.sha256(("sl-platform-credentials-v1:" + secret).encode()).digest())
    try:
        return Fernet(key.encode() if isinstance(key, str) else key)
    except (ValueError, TypeError):
        raise ImproperlyConfigured("PLATFORM_CREDENTIAL_KEY must be a valid Fernet key.") from None


def encrypt_credential(value, *, context):
    return _cipher().encrypt(json.dumps({"context": context, "value": value}).encode()).decode()


def decrypt_credential(ciphertext, *, context):
    try:
        data = json.loads(_cipher().decrypt(ciphertext.encode()))
        if data["context"] != context or not isinstance(data["value"], str):
            raise ValueError()
        return data["value"]
    except (InvalidToken, ValueError, TypeError, KeyError):
        raise ImproperlyConfigured("Saved credentials could not be opened for this organization. Re-enter the credentials or restore the original deployment key.") from None
