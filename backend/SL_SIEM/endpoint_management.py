"""Explicit security engine writes, isolated from the read-only ingestion identity.

No retries for remote mutations: a lost response may follow a successful write.
Persist the intent first and retain uncertain outcomes for administrator review.
"""
import base64
import hashlib
import json
import re
import tempfile
import time
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

import requests
import binascii
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from Platform_API.modules.mixins import has_active_permission
from Platform_Core.audit import log_business_event
from Platform_Core.credentials import decrypt_credential, encrypt_credential
from Platform_Core.models import OrganizationMembership
from Platform_Core.platform import get_active_tenant_module_slugs
from .models import (Endpoint, EndpointGroup, WazuhConnection, WazuhManagementProfile,
    WazuhManagementOperation, WazuhSyncSchedule)
from .providers import WazuhProvider
from .tls import VerifiedTLSAdapter, validate_tls_server_name

ACTION_PERMISSIONS = {'create_group': 'create_wazuh_group', 'assign_group': 'assign_wazuh_group',
    'enroll_agent': 'enroll_wazuh_agent'}


def fingerprint(connection):
    values = [str(connection.source_namespace), connection.manager_url, connection.manager_tls_server_name,
        connection.ca_certificate, connection.dedicated]
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def credential_context(connection):
    return f'wazuh-management:{connection.tenant_id}:{connection.pk}'


def require_access(tenant, actor, action):
    selected = OrganizationMembership.objects.select_related('tenant', 'user').filter(user=actor, is_active=True).order_by('-is_default', 'tenant__name').first()
    activation = tenant.module_activations.filter(module__slug='siem', module__is_active=True,
        status__in=['enabled', 'trial']).first()
    if (not selected or selected.tenant_id != tenant.pk or not selected.user.is_active
            or not selected.tenant.is_active or selected.tenant.status != 'active' or 'siem' not in get_active_tenant_module_slugs(selected.tenant)
            or not activation or activation.expires_at and activation.expires_at <= timezone.now()
            or not has_active_permission(actor, 'SL_SIEM.view_endpoint')
            or not has_active_permission(actor, 'SL_SIEM.' + ACTION_PERMISSIONS[action])):
        raise PermissionDenied('The selected organization and role do not allow this security engine management action.')


def validate_profile(connection, profile):
    if (not connection.is_active or not connection.enabled or not connection.dedicated
            or not profile.enabled or not profile.username or not profile.password_encrypted
            or profile.username == connection.manager_user or profile.route_sha256 != fingerprint(connection)):
        raise ValidationError('Enable a separate management account for this dedicated security engine source. Reconfirm settings after an API route or certificate change.')


def validate_target(profile, action, target):
    if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{1,58}-', profile.group_prefix)
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{1,58}-', profile.agent_prefix)):
        raise ValidationError('Configure valid organization prefixes before using management actions.')
    if action in ('create_group', 'assign_group'):
        group = target.get('group', '')
        if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', group)
                or not group.startswith(profile.group_prefix) or group == profile.group_prefix):
            raise ValidationError('Choose a group name inside the configured ERP group prefix.')
    if action == 'enroll_agent':
        name = target.get('name', '')
        if (not profile.enrollment_enabled or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', name)
                or not name.startswith(profile.agent_prefix) or name == profile.agent_prefix):
            raise ValidationError('Enable enrollment and choose an agent name inside the configured ERP agent prefix.')


class RemoteRejected(Exception):
    pass


class RemoteUnknown(Exception):
    pass


class ManagerClient:
    def __init__(self, connection, profile, bundle):
        self.url = WazuhProvider._url(connection.manager_url)
        tls_name = validate_tls_server_name(self.url, connection.manager_tls_server_name)
        self.session = requests.Session()
        self.session.trust_env = False
        self.verify = str(bundle) if bundle else True
        self.session.mount(self.url + '/', VerifiedTLSAdapter(trust_bundle=str(bundle) if bundle else None, server_name=tls_name))
        self.credentials = (profile.username, decrypt_credential(profile.password_encrypted,
            context=credential_context(connection)))
        self.token = None

    def close(self):
        self.credentials, self.token = None, None
        self.session.close()

    def request(self, method, path, **kwargs):
        """Fixed API paths only, bounded streamed JSON and no redirects/retries."""
        started = time.monotonic()
        try:
            with self.session.request(method, self.url + path, timeout=(5, 20), stream=True,
                    allow_redirects=False, verify=self.verify, **kwargs) as response:
                if response.status_code in (400, 401, 403, 404, 409):
                    raise RemoteRejected(f'Manager rejected the request (HTTP {response.status_code}). Check the account scope and requested values.')
                if response.status_code not in (200, 201):
                    raise RemoteUnknown('The Manager did not confirm the outcome. Check security engine before creating another request.')
                content = bytearray()
                for chunk in response.iter_content(16384):
                    content.extend(chunk)
                    if len(content) > 262144 or time.monotonic() - started > 30:
                        raise RemoteUnknown('The Manager response exceeded the action limit. Check security engine before retrying.')
                value = json.loads(content)
                if not isinstance(value, dict):
                    raise ValueError()
                if value.get('error', 0) or value.get('data', {}).get('total_failed_items', 0):
                    raise RemoteRejected('The Manager reported a failed action. No local success was recorded.')
                return value
        except (requests.RequestException, ValueError, TypeError, AttributeError):
            raise RemoteUnknown('The Manager response was lost or invalid. Check security engine before creating another request.') from None

    def login(self):
        value = self.request('POST', '/security/user/authenticate', params={'raw': 'false'}, auth=self.credentials)
        self.credentials = None
        token = value.get('data', {}).get('token')
        if not isinstance(token, str) or not 1 <= len(token) <= 16384:
            raise RemoteRejected('The management account could not authenticate.')
        self.token = token

    def call(self, method, path, **kwargs):
        return self.request(method, path, headers={'Authorization': 'Bearer ' + self.token}, **kwargs)

    def group_exists(self, name):
        result = self.call('GET', '/groups', params={'groups_list': name, 'limit': 1})
        data = result.get('data', {})
        rows = data.get('affected_items')
        if not isinstance(rows, list) or len(rows) != 1 or rows[0].get('name') != name or data.get('total_affected_items') != 1:
            raise RemoteRejected('The exact target group was not confirmed in this security engine source.')

    def agent_matches(self, endpoint):
        if not re.fullmatch(r'[0-9]{3,8}', endpoint.agent_id) or endpoint.agent_id == '000':
            raise RemoteRejected('Select an enrolled endpoint agent; the Manager cannot be assigned.')
        result = self.call('GET', '/agents', params={'agents_list': endpoint.agent_id, 'limit': 1})
        rows = result.get('data', {}).get('affected_items')
        if (not isinstance(rows, list) or len(rows) != 1 or rows[0].get('id') != endpoint.agent_id
                or rows[0].get('name') != endpoint.hostname):
            raise RemoteRejected('The stored endpoint identity does not match this Manager. Refresh inventory before assigning it.')

    def create_group(self, name):
        self.call('POST', '/groups', json={'group_id': name})
        # Supported Manager versions return only error/message for group creation.
        # Establish the exact identity by a separate bounded read after the write.
        try:
            self.group_exists(name)
        except (RemoteRejected, RemoteUnknown):
            raise RemoteUnknown('The Manager did not confirm the exact group. Check security engine before retrying.')

    def assign_group(self, agent_id, group):
        result = self.call('PUT', f'/agents/{agent_id}/group/{group}', params={'force_single_group': 'false'})
        data = result.get('data', {})
        if data.get('affected_items') != [agent_id] or data.get('total_affected_items') != 1:
            raise RemoteUnknown('The Manager did not confirm the exact assignment. Check security engine before retrying.')

    def enroll_agent(self, name, address):
        result = self.call('POST', '/agents', json={'name': name, 'ip': address})
        data = result.get('data', {})
        identity, key = data.get('id'), data.get('key')
        if not isinstance(identity, str) or not re.fullmatch(r'[0-9]{3,8}', identity) or identity == '000':
            raise RemoteUnknown('Registration identity was not confirmed. Check security engine before retrying.')
        try:
            if not isinstance(key, str) or not 1 <= len(key) <= 4096:
                raise ValueError()
            parts = base64.b64decode(key, validate=True).decode('ascii').split()
            if len(parts) != 4 or parts[:3] != [identity, name, address] or not re.fullmatch(r'[a-fA-F0-9]{32,256}', parts[3]):
                raise ValueError()
        except (ValueError, UnicodeError, binascii.Error):
            raise RemoteUnknown('Registration was not fully confirmed. Retrieve the key in security engine; do not register the endpoint again.') from None
        return identity, key


@contextmanager
def manager_client(connection, profile):
    with tempfile.TemporaryDirectory() as folder:
        bundle = None
        if connection.ca_certificate:
            bundle = Path(folder) / 'trusted.pem'
            bundle.write_text(connection.ca_certificate, encoding='ascii')
        client = ManagerClient(connection, profile, bundle)
        try:
            yield client
        finally:
            client.close()


def run_action(tenant, actor, *, request_id, action, target):
    require_access(tenant, actor, action)
    hashed = hashlib.sha256(json.dumps({'action': action, 'target': target}, sort_keys=True).encode()).hexdigest()
    with transaction.atomic():
        type(tenant).objects.select_for_update().get(pk=tenant.pk)
        connection = WazuhConnection.objects.filter(tenant=tenant, is_active=True).first()
        if connection is None:
            raise ValidationError('Select an active security engine connection first.')
        profile = WazuhManagementProfile.objects.select_for_update().filter(connection=connection).first()
        if profile is None:
            raise ValidationError('Configure the separate security engine management account first.')
        existing = WazuhManagementOperation.objects.select_for_update().filter(pk=request_id).first()
        if existing:
            if (existing.connection_id != connection.pk or existing.actor_id != actor.pk or existing.request_sha256 != hashed):
                raise ValidationError('This request identifier already belongs to a different action.')
            if existing.status == 'running' and (not existing.lease_until or existing.lease_until <= timezone.now()):
                existing.status = 'unknown'
                existing.message = 'The process stopped before confirming the result. Check security engine before creating another request.'
                existing.finished_at = timezone.now()
                existing.save(update_fields=['status', 'message', 'finished_at'])
            return existing
        validate_profile(connection, profile)
        validate_target(profile, action, target)
        if WazuhManagementOperation.objects.filter(connection=connection, status='running', lease_until__gt=timezone.now()).exists():
            raise ValidationError('Another management action is in progress for this source. Wait before submitting.')
        endpoint = None
        if action == 'assign_group':
            endpoint = Endpoint.objects.filter(pk=target['endpoint_id'], tenant=tenant, provider='wazuh',
                is_synthetic=False, inventory_present=True).first()
            group = EndpointGroup.objects.filter(name=target['group'], tenant=tenant, provider='wazuh', is_synthetic=False).first()
            if not endpoint or not group:
                raise ValidationError('Choose an endpoint and group imported into this organization.')
        operation = WazuhManagementOperation.objects.create(id=request_id, connection=connection, actor=actor,
            action=action, request_sha256=hashed, target=target, lease_until=timezone.now()+timedelta(minutes=5))
        log_business_event(event_group='siem', event_type='siem.wazuh.management_requested', tenant=tenant,
            actor=actor, obj=operation, metadata={'action': action, 'target': target})
    status, message, identity, key = 'rejected', 'The action was not sent to security engine.', '', None
    mutation_started = False
    try:
        with manager_client(connection, profile) as client:
            client.login()
            if action == 'assign_group':
                client.agent_matches(endpoint)
                client.group_exists(target['group'])
            # Recheck selected organization, revoked rights, active route and profile
            # immediately before a write. Network calls are outside DB transactions.
            require_access(tenant, actor, action)
            current = WazuhConnection.objects.get(pk=connection.pk)
            latest = WazuhManagementProfile.objects.get(connection=current)
            validate_profile(current, latest)
            if current.updated_at != connection.updated_at or latest.updated_at != profile.updated_at:
                raise ValidationError('The connection changed while preparing this action. It was not sent.')
            mutation_started = True
            if action == 'create_group':
                client.create_group(target['group'])
            elif action == 'assign_group':
                client.assign_group(endpoint.agent_id, target['group'])
            else:
                identity, key = client.enroll_agent(target['name'], target['ip'])
            status, message = 'applied', 'security engine confirmed the action. Refresh endpoint inventory to verify the observed state.'
    except RemoteRejected as error:
        message = str(error)
    except RemoteUnknown as error:
        status, message = ('unknown' if mutation_started else 'rejected'), str(error)
    except (ImproperlyConfigured, OSError, ValidationError, PermissionDenied):
        message = 'Management credentials, access or source configuration changed. No confirmed success was recorded.'
        if mutation_started:
            status = 'unknown'
    except Exception:
        status = 'unknown' if mutation_started else 'rejected'
        message = 'The action could not be confirmed. Check security engine before creating another request.'
    with transaction.atomic():
        operation = WazuhManagementOperation.objects.select_for_update().get(pk=operation.pk)
        operation.status, operation.message, operation.agent_id = status, message, identity
        operation.finished_at, operation.lease_until = timezone.now(), None
        if key:
            operation.key_encrypted = encrypt_credential(key, context=f'wazuh-enrollment:{tenant.pk}:{operation.pk}')
            operation.key_expires_at = timezone.now()+timedelta(minutes=10)
        operation.save()
        if status == 'applied':
            if action == 'create_group':
                EndpointGroup.objects.update_or_create(tenant=tenant, provider='wazuh', name=target['group'],
                    defaults={'is_synthetic': False, 'manager_confirmed_at': timezone.now()})
            WazuhSyncSchedule.objects.filter(tenant=tenant, enabled=True).update(next_inventory_at=timezone.now())
        log_business_event(event_group='siem', event_type='siem.wazuh.management_finished', tenant=tenant,
            actor=actor, obj=operation, metadata={'action': action, 'status': status, 'agent_id': identity})
    return operation


@transaction.atomic
def collect_key(tenant, actor, operation_id):
    require_access(tenant, actor, 'enroll_agent')
    operation = WazuhManagementOperation.objects.select_for_update().filter(pk=operation_id,
        connection__tenant=tenant, actor=actor, action='enroll_agent', status='applied').first()
    if not operation or not operation.key_encrypted or operation.key_collected_at:
        raise ValidationError('This enrollment key is unavailable or has already been collected.')
    if not operation.key_expires_at or operation.key_expires_at <= timezone.now():
        # Clear on expiration without rolling back the erasure through an exception.
        operation.key_encrypted = ''
        operation.save(update_fields=['key_encrypted'])
        return None
    key = decrypt_credential(operation.key_encrypted, context=f'wazuh-enrollment:{tenant.pk}:{operation.pk}')
    operation.key_encrypted, operation.key_collected_at = '', timezone.now()
    operation.save(update_fields=['key_encrypted', 'key_collected_at'])
    log_business_event(event_group='siem', event_type='siem.wazuh.enrollment_key_collected', tenant=tenant,
        actor=actor, obj=operation)
    return {'agent_id': operation.agent_id, 'key': key}
