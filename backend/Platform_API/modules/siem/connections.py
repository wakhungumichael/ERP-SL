import re
import uuid

from cryptography import x509
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from Platform_Core.credentials import encrypt_credential
from SL_SIEM.models import WazuhConnection
from SL_SIEM.providers import WazuhProvider, test_connection
from SL_SIEM.tls import validate_tls_server_name
from .views import SiemAPIView


class ConnectionInput(serializers.Serializer):
    name = serializers.CharField(max_length=80, required=False)
    deployment_type = serializers.ChoiceField(choices=["ssh_tunnel", "same_host", "custom"], required=False)
    manager_url = serializers.CharField(max_length=500)
    indexer_url = serializers.CharField(max_length=500)
    manager_tls_server_name = serializers.CharField(max_length=253, required=False, allow_blank=True, default="")
    indexer_tls_server_name = serializers.CharField(max_length=253, required=False, allow_blank=True, default="")
    manager_user = serializers.CharField(max_length=150, required=False, allow_blank=True)
    indexer_user = serializers.CharField(max_length=150, required=False, allow_blank=True)
    manager_password = serializers.CharField(max_length=4096, required=False, allow_blank=True, trim_whitespace=False, write_only=True)
    indexer_password = serializers.CharField(max_length=4096, required=False, allow_blank=True, trim_whitespace=False, write_only=True)
    index_pattern = serializers.CharField(max_length=150, default="wazuh-alerts-4.x-*")
    ca_certificate = serializers.CharField(max_length=65536, required=False, allow_blank=True, default="")
    dedicated = serializers.BooleanField(default=False)
    enabled = serializers.BooleanField(default=False)

    def validate(self, data):
        for key in ("manager_url", "indexer_url"):
            try:
                data[key] = WazuhProvider._url(data[key])
            except (ImproperlyConfigured, ValueError):
                raise ValidationError({key: "Use the HTTPS API URL without embedded credentials, query strings or fragments."}) from None
        if not re.fullmatch(r"[a-z0-9][a-z0-9._*-]{0,149}", data["index_pattern"]) or data["index_pattern"] == "_all":
            raise ValidationError({"index_pattern": "Enter the restricted alert index pattern for this organization."})
        for engine in ("manager", "indexer"):
            key = engine + "_tls_server_name"
            try:
                data[key] = validate_tls_server_name(data[engine + "_url"], data[key])
            except ValueError as error:
                raise ValidationError({key: str(error)}) from None
        if data["enabled"] and not data["dedicated"]:
            raise ValidationError({"dedicated": "Connection tests currently require a dedicated security engine environment for this organization. Shared environments need separate isolation acceptance."})
        certificate = data["ca_certificate"]
        if certificate:
            blocks = re.findall(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", certificate, flags=re.S)
            remainder = certificate
            try:
                for block in blocks:
                    x509.load_pem_x509_certificate(block.encode("ascii"))
                    remainder = remainder.replace(block, "")
                if not blocks or remainder.strip():
                    raise ValueError()
            except (ValueError, UnicodeError):
                raise ValidationError({"ca_certificate": "Supply a valid PEM CA certificate or certificate chain, without a private key."}) from None
        return data


def serialize_connection(connection):
    if connection is None:
        return {"configured": False, "id": None, "name": "", "deployment_type": "custom", "is_active": False,
            "manager_url": "", "indexer_url": "", "manager_user": "", "indexer_user": "",
            "manager_tls_server_name": "", "indexer_tls_server_name": "",
            "index_pattern": "wazuh-alerts-4.x-*", "ca_certificate": "", "dedicated": False, "enabled": False,
            "manager_password_configured": False, "indexer_password_configured": False,
            "last_test_at": None, "last_test_status": "never", "last_test_message": "No connection saved yet."}
    return {"configured": True, "id": str(connection.pk),
        **{key: getattr(connection, key) for key in ("name", "deployment_type", "is_active", "manager_url", "indexer_url", "manager_user", "indexer_user",
            "manager_tls_server_name", "indexer_tls_server_name",
            "index_pattern", "ca_certificate", "dedicated", "enabled", "last_test_at", "last_test_status", "last_test_message")},
        "manager_password_configured": bool(connection.manager_password_encrypted),
        "indexer_password_configured": bool(connection.indexer_password_encrypted)}


def requested_profile(request, tenant, *, required=False):
    profile_id = request.query_params.get("profile_id")
    profiles = WazuhConnection.objects.filter(tenant=tenant)
    if profile_id:
        return get_object_or_404(profiles, pk=profile_id)
    connection = profiles.filter(is_active=True).first()
    if required and connection is None:
        raise ValidationError({"profile_id": "Select a saved security engine profile first."})
    return connection


class WazuhConnectionProfilesAPIView(SiemAPIView):
    read_permission = "configure_wazuh"

    def get(self, request):
        profiles = WazuhConnection.objects.filter(tenant=self.tenant).order_by("-is_active", "name", "id")
        return Response({
            "active_profile_id": str(profiles.filter(is_active=True).values_list("pk", flat=True).first() or ""),
            "profiles": [{"id": str(profile.pk), "name": profile.name, "deployment_type": profile.deployment_type,
                "is_active": profile.is_active, "enabled": profile.enabled, "last_test_status": profile.last_test_status}
                for profile in profiles],
        })

    @transaction.atomic
    def post(self, request):
        class Input(serializers.Serializer):
            name = serializers.CharField(max_length=80)
            deployment_type = serializers.ChoiceField(choices=["ssh_tunnel", "same_host", "custom"])

        payload = Input(data=request.data)
        payload.is_valid(raise_exception=True)
        name = payload.validated_data["name"].strip()
        if not name:
            raise ValidationError({"name": "Enter a name for this connection profile."})
        type(self.tenant).objects.select_for_update().get(pk=self.tenant.pk)
        if WazuhConnection.objects.filter(tenant=self.tenant, name__iexact=name).exists():
            raise ValidationError({"name": "A profile with this name already exists in this organization."})
        deployment_type = payload.validated_data["deployment_type"]
        defaults = {
            "ssh_tunnel": {
                "manager_url": "https://localhost:15500", "indexer_url": "https://localhost:19200",
                "manager_tls_server_name": "localhost", "indexer_tls_server_name": "wazuh.indexer",
            },
            "same_host": {
                "manager_url": "https://single-node-wazuh.manager-1:55000",
                "indexer_url": "https://single-node-wazuh.indexer-1:9200",
                "manager_tls_server_name": "localhost", "indexer_tls_server_name": "wazuh.indexer",
            },
            "custom": {
                "manager_url": "", "indexer_url": "",
                "manager_tls_server_name": "", "indexer_tls_server_name": "",
            },
        }[deployment_type]
        existing_profile = WazuhConnection.objects.filter(tenant=self.tenant).order_by("-is_active", "name").first()
        connection = WazuhConnection.objects.create(
            tenant=self.tenant, name=name, deployment_type=deployment_type,
            is_active=not WazuhConnection.objects.filter(tenant=self.tenant, is_active=True).exists(),
            source_namespace=existing_profile.source_namespace if existing_profile else uuid.uuid4(),
            index_pattern="wazuh-alerts-4.x-*", **defaults)
        self.audit("siem.wazuh.profile_created", connection, metadata={"deployment_type": deployment_type})
        return Response(serialize_connection(connection), status=201)


class WazuhConnectionProfileActivateAPIView(SiemAPIView):
    read_permission = "configure_wazuh"

    @transaction.atomic
    def post(self, request, pk):
        type(self.tenant).objects.select_for_update().get(pk=self.tenant.pk)
        connection = get_object_or_404(WazuhConnection.objects.select_for_update(), tenant=self.tenant, pk=pk)
        WazuhConnection.objects.filter(tenant=self.tenant, is_active=True).exclude(pk=connection.pk).update(
            is_active=False, updated_at=timezone.now())
        if not connection.is_active:
            connection.is_active = True
            connection.save(update_fields=["is_active", "updated_at"])
        self.audit("siem.wazuh.profile_activated", connection)
        return Response(serialize_connection(connection))


class WazuhConnectionAPIView(SiemAPIView):
    read_permission = "configure_wazuh"

    def get(self, request):
        return Response(serialize_connection(requested_profile(request, self.tenant)))

    @transaction.atomic
    def put(self, request):
        payload = ConnectionInput(data=request.data)
        payload.is_valid(raise_exception=True)
        # Tenant lock serializes profile creation and active-profile changes.
        type(self.tenant).objects.select_for_update().get(pk=self.tenant.pk)
        connection = requested_profile(request, self.tenant)
        previous = connection
        connection = connection or WazuhConnection(tenant=self.tenant, name="Default", deployment_type="custom",
            is_active=not WazuhConnection.objects.filter(tenant=self.tenant, is_active=True).exists())
        data = payload.validated_data
        if "name" in data:
            data["name"] = data["name"].strip()
            if not data["name"]:
                raise ValidationError({"name": "Enter a name for this connection profile."})
            if WazuhConnection.objects.filter(tenant=self.tenant, name__iexact=data["name"]).exclude(pk=connection.pk).exists():
                raise ValidationError({"name": "A profile with this name already exists in this organization."})
        for engine in ("manager", "indexer"):
            password = data.pop(f"{engine}_password", "")
            saved = getattr(connection, f"{engine}_password_encrypted")
            changed = previous is not None and any(getattr(previous, f"{engine}_{field}") != data[f"{engine}_{field}"] for field in ("url", "user", "tls_server_name"))
            if saved and changed and not password:
                raise ValidationError({f"{engine}_password": "Re-enter the password when changing the API address or account. Saved passwords are never forwarded to a new address."})
            if data["enabled"] and not password and not saved:
                raise ValidationError({f"{engine}_password": "Enter this service account's password before enabling read-only connection tests."})
            if data["enabled"] and not data.get(f"{engine}_user", getattr(connection, f"{engine}_user", "")):
                raise ValidationError({f"{engine}_user": "Enter the read-only service account username before enabling connection tests."})
            if password:
                try:
                    ciphertext = encrypt_credential(password, context=f"wazuh:{self.tenant.pk}:{engine}")
                except ImproperlyConfigured as error:
                    raise ValidationError({"credential_storage": str(error)}) from None
                setattr(connection, f"{engine}_password_encrypted", ciphertext)
        for key, value in data.items():
            setattr(connection, key, value)
        connection.last_test_status = "never"
        connection.last_test_at = None
        connection.last_test_message = "Configuration saved. Run a connection test to verify access."
        connection.save()
        self.audit("siem.wazuh.configuration_saved", connection, metadata={"enabled": connection.enabled,
            "dedicated": connection.dedicated, "profile_id": str(connection.pk), "profile_name": connection.name})
        return Response(serialize_connection(connection))


class ConnectionTestThrottle(UserRateThrottle):
    rate = "5/min"


class WazuhConnectionTestAPIView(SiemAPIView):
    read_permission = "configure_wazuh"
    throttle_classes = [ConnectionTestThrottle]

    def post(self, request):
        connection = requested_profile(request, self.tenant, required=True)
        if connection is None:
            raise ValidationError("Save this organization's security engine connection first.")
        if not connection.enabled:
            raise ValidationError("Authorize read-only connection tests in the saved settings first.")
        original_updated = connection.updated_at
        result = test_connection(self.tenant, connection=connection)
        checked = timezone.now()
        # A concurrent settings change must not inherit an older test's success.
        WazuhConnection.objects.filter(pk=connection.pk, tenant=self.tenant, updated_at=original_updated).update(
            last_test_at=checked, last_test_status="success" if result["ok"] else "failed", last_test_message=result["message"])
        self.audit("siem.wazuh.connection_test", connection, note=result["message"], metadata={"ok": result["ok"]})
        return Response({**result, "checked_at": checked})
