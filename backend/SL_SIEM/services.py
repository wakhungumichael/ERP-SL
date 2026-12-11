"""Tenant-explicit simulation and explainable detection; no production actions."""
import hashlib
import random
import uuid
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import DetectionRule, Endpoint, SecurityAlert, SecurityEvent, VulnerabilityFinding
from .analysis import project_events

CATALOG = [
    ("authentication_failure", "Failed sign-in", "medium", "T1110"),
    ("authentication_success", "Successful sign-in", "informational", ""),
    ("malware", "Synthetic endpoint malware detection", "critical", "T1204.002"),
    ("file_integrity", "Monitored configuration file changed", "high", "T1565.001"),
    ("firewall_deny", "Firewall denied a connection", "low", ""),
    ("privileged_activity", "Administrative account session started", "medium", "T1078"),
    ("dns", "DNS query observed", "informational", ""),
    ("powershell", "Synthetic suspicious PowerShell invocation", "high", "T1059.001"),
]


def evaluate_rules(tenant):
    """Bounded draft engine: group by endpoint/user/IP in a rolling time window.

    Each evidence event participates once per rule, avoiding repeated alerts on
    refresh. Future ingestion calls this service explicitly for its own tenant.
    """
    created = 0
    now = timezone.now()
    for rule in DetectionRule.objects.filter(tenant=tenant, enabled=True):
        events = SecurityEvent.objects.filter(
            tenant=tenant, category=rule.category, is_synthetic=True,
            timestamp__gte=now - timedelta(minutes=rule.window_minutes), timestamp__lte=now,
        ).exclude(alerts__rule=rule).order_by("timestamp", "id")[:5000]
        groups = {}
        for event in events:
            groups.setdefault((event.endpoint_id, event.username, event.source_ip), []).append(event)
        for group, evidence in groups.items():
            if len(evidence) < rule.threshold:
                continue
            key = hashlib.sha256((str(rule.pk) + ":" + ":".join(str(e.pk) for e in evidence)).encode()).hexdigest()
            alert, fresh = SecurityAlert.objects.get_or_create(tenant=tenant, dedup_key=key, defaults={
                "rule": rule, "endpoint_id": group[0], "title": rule.name, "severity": rule.severity,
                "explanation": f"{len(evidence)} {rule.category} events for the same endpoint, user and source IP in {rule.window_minutes} minutes; threshold {rule.threshold}.",
            })
            if fresh:
                alert.evidence.set(evidence)
                created += 1
    return created


@transaction.atomic
def generate_simulation(tenant, *, count=240, scenario="weekday"):
    # Serialize generations and detection in the same organization on PostgreSQL.
    type(tenant).objects.select_for_update().get(pk=tenant.pk)
    rng = random.Random(str(uuid.uuid4()))
    now = timezone.now()
    for i in range(24):
        Endpoint.objects.get_or_create(tenant=tenant, provider="simulation", agent_id=f"SIM-{i + 1:03}", defaults={
            "hostname": f"LAB-{tenant.code.upper()}-{i + 1:03}", "ip_address": f"192.0.2.{i + 1}",
            "operating_system": ["Windows 11", "Windows Server 2022", "Ubuntu 24.04"][i % 3],
            "department": ["ICT", "Finance", "Operations", "Administration"][i % 4],
            "status": "active" if i % 5 else "disconnected", "last_seen": now - timedelta(minutes=i * 7),
        })
    endpoints = list(Endpoint.objects.filter(tenant=tenant, provider="simulation", is_synthetic=True))
    if scenario in {"weekday", "weekend"}:
        active_count = 19 if scenario == "weekday" else 3
        for i, endpoint in enumerate(endpoints):
            endpoint.status = "active" if i < active_count else "disconnected"
            endpoint.last_seen = now - timedelta(minutes=i if i < active_count else 1440 + i)
        Endpoint.objects.bulk_update(endpoints, ["status", "last_seen"])
    for code, name, category, severity, threshold, technique in [
        ("SL-AUTH-001", "Repeated authentication failures", "authentication_failure", "high", 5, "T1110"),
        ("SL-MAL-001", "Endpoint malware alert", "malware", "critical", 1, "T1204.002"),
        ("SL-FIM-001", "File integrity violation", "file_integrity", "high", 1, "T1565.001"),
        ("SL-PS-001", "Suspicious PowerShell activity", "powershell", "high", 1, "T1059.001"),
    ]:
        DetectionRule.objects.get_or_create(tenant=tenant, code=code, defaults={
            "name": name, "category": category, "severity": severity, "threshold": threshold,
            "window_minutes": 15, "technique": technique,
        })
    events = []
    for i in range(count):
        category, description, severity, technique = CATALOG[0] if i < 8 else rng.choices(CATALOG, weights=[20, 40, 1, 4, 18, 5, 10, 2])[0]
        endpoint = endpoints[0] if i < 8 else rng.choice(endpoints)
        timestamp = now - timedelta(seconds=i * 4) if i < 8 else now - timedelta(seconds=rng.randint(0, 86400))
        events.append(SecurityEvent(tenant=tenant, endpoint=endpoint, timestamp=timestamp,
            source_id=str(uuid.uuid4()), category=category, action=category,
            description=description, severity=severity, technique=technique,
            username="lab.analyst" if i < 8 else f"lab.user{rng.randint(1, 12):02}",
            source_ip="198.51.100.20" if i < 8 else f"198.51.100.{rng.randint(1, 200)}",
            raw={"synthetic": True, "scenario": scenario, "message": description, "sensor": "SL SIEM training generator"}))
    SecurityEvent.objects.bulk_create(events)
    project_events(events)
    for i, endpoint in enumerate(endpoints[:8]):
        VulnerabilityFinding.objects.get_or_create(tenant=tenant, endpoint=endpoint,
            reference=f"SIM-VULN-{i + 1:03}", defaults={"software": ["Example Web Server 1.0", "Example Database 2.0"][i % 2],
                "severity": "critical" if i < 2 else "high",
                "recommendation": "Training finding: validate the installed version, test an approved update, then verify remediation."})
    return {"events_created": len(events), "alerts_created": evaluate_rules(tenant), "scenario": scenario}
