"""Manual read-only Manager inventory, separate from endpoint alert observations."""
import requests
from datetime import timezone as datetime_timezone
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from Platform_Core.audit import log_business_event
from Platform_Core.platform import get_active_tenant_module_slugs
from .models import Endpoint, EndpointGroup, WazuhConnection
from .providers import WazuhProvider
from .ingestion import ImportUnavailable, ip


def inventory_status(tenant):
    connection = WazuhConnection.objects.filter(tenant=tenant, is_active=True).first()
    return {'synced_at': connection.inventory_synced_at if connection else None,
        'counts': connection.inventory_counts if connection else {},
        'tenant': {'name': tenant.name, 'code': tenant.code},
        'configured': bool(connection and connection.enabled and connection.manager_password_encrypted)}


def timestamp(value):
    if value in (None, '', 'unknown', 'N/A'):
        return None
    parsed = parse_datetime(value) if isinstance(value, str) else None
    if parsed is None:
        raise ValueError('Invalid inventory timestamp.')
    # Manager dateAdd/lastKeepAlive are UTC; older versions omit the suffix.
    return timezone.make_aware(parsed, datetime_timezone.utc) if timezone.is_naive(parsed) else parsed


def sync_inventory(tenant, *, actor=None):
    if not tenant.is_active or tenant.status != 'active' or 'siem' not in get_active_tenant_module_slugs(tenant):
        raise ImportUnavailable('SIEM must be enabled for this active organization.')
    connection = WazuhConnection.objects.filter(tenant=tenant, is_active=True).first()
    if connection is None:
        raise ImportUnavailable('Select and enable this organization\'s Wazuh connection first.')
    try:
        with WazuhProvider(tenant, connection=connection) as provider:
            agents = provider.agent_snapshot()
        normalized = []
        for agent in agents:
            groups = agent.get('group', [])
            status = agent.get('status', 'unknown')
            if (not isinstance(groups, list) or len(groups) > 100
                    or any(not isinstance(name, str) or not 0 < len(name) <= 255 for name in groups)
                    or status not in {'active', 'disconnected', 'pending', 'never_connected', 'unknown'}
                    or not isinstance(agent.get('name'), str) or not 0 < len(agent['name']) <= 180
                    or not isinstance(agent.get('id'), str) or not 0 < len(agent['id']) <= 80):
                raise ValueError('Invalid inventory metadata.')
            os_data = agent.get('os') if isinstance(agent.get('os'), dict) else {}
            normalized.append((agent['id'], {
                'hostname': agent['name'], 'ip_address': ip(agent.get('ip')), 'status': status,
                'operating_system': str(os_data.get('name') or os_data.get('platform') or 'Not provided')[:120],
                'agent_version': str(agent.get('version') or '')[:80], 'cluster_node': str(agent.get('node_name') or '')[:120],
                'registered_at': timestamp(agent.get('dateAdd')), 'last_keep_alive': timestamp(agent.get('lastKeepAlive')),
            }, sorted(set(groups))))
        now, seen, names = timezone.now(), set(), set()
        with transaction.atomic():
            current = WazuhConnection.objects.select_for_update().get(pk=connection.pk, tenant=tenant)
            if (not current.is_active or not current.enabled or current.updated_at != connection.updated_at
                    or current.inventory_synced_at != connection.inventory_synced_at):
                raise ImportUnavailable('Connection settings or inventory changed during the read. Retry the inventory sync.')
            for agent_id, values, groups in normalized:
                if agent_id in seen or agent_id == '000':
                    raise ValueError('Duplicate inventory identity.')
                seen.add(agent_id)
                values.update(inventory_synced_at=now, inventory_present=True, is_synthetic=False)
                if values['last_keep_alive']:
                    values['last_seen'] = values['last_keep_alive']
                endpoint, _ = Endpoint.objects.update_or_create(tenant=tenant, provider='wazuh', agent_id=agent_id, defaults=values)
                memberships = []
                for name in groups:
                    group, _ = EndpointGroup.objects.get_or_create(tenant=tenant, provider='wazuh', name=name, defaults={'is_synthetic': False})
                    memberships.append(group)
                    names.add(name)
                endpoint.endpoint_groups.set(memberships)
            stale = Endpoint.objects.filter(tenant=tenant, provider='wazuh', is_synthetic=False).exclude(agent_id__in=seen)
            stale.update(inventory_present=False, status='unknown')
            # Preserve endpoint/event evidence. Remove only old membership links.
            for endpoint in stale:
                endpoint.endpoint_groups.clear()
            counts = {'endpoints': len(seen), 'groups': len(names),
                'active': sum(values['status'] == 'active' for _, values, _ in normalized),
                'disconnected': sum(values['status'] == 'disconnected' for _, values, _ in normalized)}
            WazuhConnection.objects.filter(pk=current.pk).update(inventory_synced_at=now, inventory_counts=counts)
            log_business_event(event_group='siem', event_type='siem.wazuh.inventory_synced', tenant=tenant,
                actor=actor, obj=current, metadata=counts, note='Read-only Manager inventory and group memberships synchronized.')
        return {'ok': True, **inventory_status(tenant)}
    except ImportUnavailable:
        raise
    except requests.HTTPError as error:
        status = error.response.status_code if error.response is not None else 'error'
        raise ImportUnavailable(f'Manager inventory: HTTP {status}. Verify the saved agent-read account and API route.') from None
    except requests.RequestException:
        raise ImportUnavailable('Manager inventory is unreachable or HTTPS verification failed. Reconnect the approved tunnel and retry.') from None
    except (ValueError, ImproperlyConfigured, OSError):
        raise ImportUnavailable('Inventory was incomplete, invalid or not configured. No inventory changes were saved.') from None
