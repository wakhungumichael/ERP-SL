"""Shared-core SIEM navigation; existing item IDs and role assignments are preserved."""

MENU = [
    ('overview', 'Overview', 'layout-dashboard', [
        ('overview', 'Executive dashboard', 'view_securityevent'), ('soc', 'SOC dashboard', 'view_securityevent')]),
    ('operations', 'Security operations', 'shield-alert', [
        ('events', 'Security events', 'view_securityevent'), ('alerts', 'Security alerts', 'view_securityalert'),
        ('incidents', 'Incident management', 'view_incident'), ('hunting', 'Threat hunting', 'view_securityevent')]),
    ('endpoints', 'Endpoint management', 'monitor', [
        ('endpoints', 'Endpoints', 'view_endpoint'), ('groups', 'Endpoint groups', 'view_endpoint'),
        ('deployment', 'Agent deployment', 'view_endpoint')]),
    ('threats', 'Threat & vulnerability', 'shield-alert', [
        ('vulnerabilities', 'Vulnerabilities', 'view_vulnerabilityfinding'), ('intelligence', 'Threat intelligence', 'view_threatindicator'),
        ('mitre', 'MITRE ATT&CK', 'view_securityevent')]),
    ('monitoring', 'Security monitoring', 'activity', [
        ('fim', 'File integrity', 'view_securityevent'), ('sca', 'Configuration assessment', ''),
        ('rules', 'Detection rules', 'view_detectionrule'), ('logs', 'Log monitoring', 'view_securityevent')]),
    ('assurance', 'Compliance & assurance', 'clipboard-check', [
        ('governance', 'Control assurance', 'view_securitycontrol'), ('compliance', 'Compliance assessment', 'view_scapolicy'),
        ('audit-evidence', 'Audit evidence', 'view_securityreport')]),
    ('reporting', 'Reports & analytics', 'chart-no-axes-combined', [
        ('reports', 'Security reports', 'view_securityreport'), ('incident-reports', 'Incident reports', 'view_securityreport'),
        ('scheduled-reports', 'Scheduled reports', 'view_securityreportschedule')]),
    ('support', 'Training & support', 'graduation-cap', [
        ('training', 'Training lab', ''), ('knowledge', 'Knowledge base', '')]),
    ('configuration', 'Configurations', 'settings', [
        ('data-sources', 'Data sources', 'configure_wazuh'), ('integrations', 'Integrations', 'view_securityevent'),
        ('alert-policies', 'Alert policies', 'view_detectionrule'), ('notifications', 'Notifications', 'view_securityalert'),
        ('health', 'System health', 'view_securityevent'), ('engine', 'Security engine', 'view_securityevent')]),
]


def configure_navigation(apps=None, using='default'):
    if apps is None:
        from django.apps import apps
    Module = apps.get_model('Platform_Core', 'ModuleDefinition')
    Section = apps.get_model('Platform_Core', 'WorkspaceMenuSection')
    Item = apps.get_model('Platform_Core', 'WorkspaceMenuItem')
    module, _ = Module.objects.using(using).get_or_create(slug='siem', defaults={
        'name': 'SL SIEM', 'category': 'shared', 'description': 'Security monitoring and investigations.', 'is_active': True})
    # Migrate the old single section without deleting role access rows.
    Section.objects.using(using).filter(key='siem', module=module).update(is_active=False)
    for order, (key, title, icon, entries) in enumerate(MENU):
        section, _ = Section.objects.using(using).update_or_create(key='siem-'+key, defaults={
            'title': title, 'icon': icon, 'sort_order': 70+order, 'module': module, 'is_active': True, 'is_system': True})
        for index, (slug, label, permission) in enumerate(entries):
            metadata = {}
            if slug == 'sca': metadata['required_any_permissions'] = ['SL_SIEM.view_securityevent', 'SL_SIEM.view_scapolicy']
            if slug == 'training': metadata['required_any_permissions'] = ['SL_SIEM.view_securityevent', 'SL_SIEM.view_trainingattempt']
            if slug == 'knowledge': metadata['required_any_permissions'] = ['SL_SIEM.view_securityevent', 'SL_SIEM.view_trainingattempt', 'SL_SIEM.view_securityreport', 'SL_SIEM.view_endpoint']
            item = Item.objects.using(using).filter(key='siem-'+slug).order_by('id').first()
            values = {'section': section, 'title': label, 'route_path': '/siem/'+slug, 'required_module': module,
                'required_permission': 'SL_SIEM.'+permission if permission else '', 'sort_order': index*10,
                'is_active': True, 'metadata': metadata}
            if item:
                for field, value in values.items(): setattr(item, field, value)
                item.save(using=using, update_fields=list(values))
            else:
                Item.objects.using(using).create(key='siem-'+slug, **values)
