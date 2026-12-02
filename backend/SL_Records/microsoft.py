"""Delegated Microsoft 365 access; tokens never leave the backend."""
import json
import secrets
from urllib.parse import urlparse

import msal
import requests
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from rest_framework.exceptions import ValidationError
from .connectors import digest

LIMIT = 20 * 1024 * 1024


def cipher():
    try:
        return Fernet(settings.RECORDS_CONNECTOR_KEY.encode())
    except (ValueError, AttributeError):
        raise ValidationError("The server operator must configure RECORDS_CONNECTOR_KEY before Microsoft 365 can connect.")


def seal(value):
    return cipher().encrypt(json.dumps(value).encode()).decode()


def unseal(value):
    try:
        return json.loads(cipher().decrypt(value.encode())) if value else {}
    except (InvalidToken, ValueError):
        raise ValidationError("The saved Microsoft connection cannot be read. Reconnect after checking the server encryption key.")


def configuration(tenant):
    from .models import MicrosoftConnection
    config = MicrosoftConnection.objects.filter(tenant=tenant).first()
    if not config or not (config.outlook_enabled or config.office_enabled):
        raise ValidationError("Microsoft 365 has not been enabled for this organization.")
    return config


def fingerprint(config):
    return digest(f"{config.directory_id}:{config.client_id}:{config.outlook_enabled}:{config.office_enabled}")


def scopes(config):
    return (["Mail.Read"] if config.outlook_enabled else []) + (["Files.ReadWrite"] if config.office_enabled else [])


def application(config, identity):
    secret = settings.RECORDS_MICROSOFT_SECRETS.get(config.tenant.code)
    if not secret:
        raise ValidationError("The operator has not supplied this organization's Microsoft client secret.")
    cache = msal.SerializableTokenCache()
    if identity.encrypted_cache:
        cache.deserialize(unseal(identity.encrypted_cache))
    try:
        app = msal.ConfidentialClientApplication(str(config.client_id), client_credential=secret,
            authority=f"https://login.microsoftonline.com/{config.directory_id}", token_cache=cache,
            timeout=20, enable_pii_log=False)
    except (requests.RequestException, ValueError):
        raise ValidationError("Microsoft authentication setup could not be loaded. Check directory/application configuration and connectivity.")
    return app, cache


def token(identity):
    config = configuration(identity.tenant)
    if identity.config_fingerprint != fingerprint(config):
        raise ValidationError("Microsoft settings changed. Reconnect your account.")
    app, cache = application(config, identity)
    accounts = app.get_accounts()
    result = app.acquire_token_silent(scopes(config), account=accounts[0]) if accounts else None
    if not result or "access_token" not in result:
        raise ValidationError("Connect or reconnect your Microsoft 365 account first.")
    identity.encrypted_cache = seal(cache.serialize())
    identity.save(update_fields=["encrypted_cache"])
    return result["access_token"]


def read_bounded(response, maximum=LIMIT):
    if response.status_code >= 400:
        code = response.status_code
        response.close()
        raise ValidationError(f"Microsoft returned HTTP {code}. Check account access, consent and service availability.")
    if not 200 <= response.status_code < 300:
        response.close()
        raise ValidationError("Microsoft returned an unexpected redirect.")
    body = bytearray()
    try:
        for chunk in response.iter_content(65536):
            body.extend(chunk)
            if len(body) > maximum:
                raise ValidationError("The Microsoft response exceeds the interactive size limit.")
        return bytes(body)
    finally:
        response.close()


def trusted_office_url(value):
    try:
        parsed = urlparse(value)
        host = (parsed.hostname or "").lower()
        return parsed.scheme == "https" and not parsed.username and not parsed.password and parsed.port in (None, 443) and (
            host.endswith(".sharepoint.com") or host in {"onedrive.live.com", "1drv.ms"})
    except ValueError:
        return False


def graph(identity, path, method="GET", body=None, *, binary=False, download=False):
    if not path.startswith("/me/") or ".." in path:
        raise ValidationError("Unsupported Microsoft request path.")
    try:
        response = requests.request(method, "https://graph.microsoft.com/v1.0" + path,
            headers={"Authorization": "Bearer " + token(identity), "Content-Type": "application/octet-stream" if body is not None else "application/json",
                     "Prefer": 'IdType="ImmutableId"'}, data=body, timeout=(10, 60), stream=True, allow_redirects=False)
        if method == "DELETE" and response.status_code == 404:
            response.close()
            return {}  # A manually removed working copy is already cleaned up.
        if download and response.status_code == 302:
            location = response.headers.get("Location", "")
            response.close()
            if not trusted_office_url(location):
                raise ValidationError("Microsoft returned an unapproved download host.")
            # Preauthenticated URL: never forward Graph's bearer token.
            response = requests.get(location, timeout=(10, 60), stream=True, allow_redirects=False)
        result = read_bounded(response, LIMIT if binary else 2 * 1024 * 1024)
        return result if binary else json.loads(result) if result else {}
    except (requests.RequestException, ValueError):
        raise ValidationError("Microsoft 365 could not be reached or its response could not be read. Try again.")


def begin(identity):
    from django.utils import timezone
    config = configuration(identity.tenant)
    # A reconnect starts clean, including after server encryption-key rotation.
    identity.encrypted_cache = ""
    app, _ = application(config, identity)
    public = settings.RECORDS_PUBLIC_URL
    parsed = urlparse(public)
    if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"}):
        raise ValidationError("The operator must configure an HTTPS public URL.")
    flow = app.initiate_auth_code_flow(scopes(config), redirect_uri=public + "/api/records/microsoft/callback/",
        state=secrets.token_urlsafe(40), response_mode="form_post", prompt="select_account")
    identity.encrypted_flow = seal(flow)
    identity.flow_state_hash = digest(flow["state"])
    identity.flow_created_at = timezone.now()
    identity.config_fingerprint = fingerprint(config)
    identity.save()
    return flow["auth_uri"]
