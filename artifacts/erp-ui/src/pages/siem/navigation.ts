// Canonical SIEM sections mirror SL_SIEM.provisioning.MENU.
export const SIEM_NAVIGATION = [
  {
    "key": "siem-overview",
    "title": "Overview",
    "items": [
      {
        "key": "siem-overview",
        "title": "Executive dashboard",
        "path": "/siem/overview",
        "requiredPermission": "SL_SIEM.view_securityevent"
      },
      {
        "key": "siem-soc",
        "title": "SOC dashboard",
        "path": "/siem/soc",
        "requiredPermission": "SL_SIEM.view_securityevent"
      }
    ]
  },
  {
    "key": "siem-operations",
    "title": "Security operations",
    "items": [
      {
        "key": "siem-events",
        "title": "Security events",
        "path": "/siem/events",
        "requiredPermission": "SL_SIEM.view_securityevent"
      },
      {
        "key": "siem-alerts",
        "title": "Security alerts",
        "path": "/siem/alerts",
        "requiredPermission": "SL_SIEM.view_securityalert"
      },
      {
        "key": "siem-incidents",
        "title": "Incident management",
        "path": "/siem/incidents",
        "requiredPermission": "SL_SIEM.view_incident"
      },
      {
        "key": "siem-hunting",
        "title": "Threat hunting",
        "path": "/siem/hunting",
        "requiredPermission": "SL_SIEM.view_securityevent"
      }
    ]
  },
  {
    "key": "siem-endpoints",
    "title": "Endpoint management",
    "items": [
      {
        "key": "siem-endpoints",
        "title": "Endpoints",
        "path": "/siem/endpoints",
        "requiredPermission": "SL_SIEM.view_endpoint"
      },
      {
        "key": "siem-groups",
        "title": "Endpoint groups",
        "path": "/siem/groups",
        "requiredPermission": "SL_SIEM.view_endpoint"
      },
      {
        "key": "siem-deployment",
        "title": "Agent deployment",
        "path": "/siem/deployment",
        "requiredPermission": "SL_SIEM.view_endpoint"
      }
    ]
  },
  {
    "key": "siem-threats",
    "title": "Threat & vulnerability",
    "items": [
      {
        "key": "siem-vulnerabilities",
        "title": "Vulnerabilities",
        "path": "/siem/vulnerabilities",
        "requiredPermission": "SL_SIEM.view_vulnerabilityfinding"
      },
      {
        "key": "siem-intelligence",
        "title": "Threat intelligence",
        "path": "/siem/intelligence",
        "requiredPermission": "SL_SIEM.view_threatindicator"
      },
      {
        "key": "siem-mitre",
        "title": "MITRE ATT&CK",
        "path": "/siem/mitre",
        "requiredPermission": "SL_SIEM.view_securityevent"
      }
    ]
  },
  {
    "key": "siem-monitoring",
    "title": "Security monitoring",
    "items": [
      {
        "key": "siem-fim",
        "title": "File integrity",
        "path": "/siem/fim",
        "requiredPermission": "SL_SIEM.view_securityevent"
      },
      {
        "key": "siem-sca",
        "title": "Configuration assessment",
        "path": "/siem/sca"
      },
      {
        "key": "siem-rules",
        "title": "Detection rules",
        "path": "/siem/rules",
        "requiredPermission": "SL_SIEM.view_detectionrule"
      },
      {
        "key": "siem-logs",
        "title": "Log monitoring",
        "path": "/siem/logs",
        "requiredPermission": "SL_SIEM.view_securityevent"
      }
    ]
  },
  {
    "key": "siem-assurance",
    "title": "Compliance & assurance",
    "items": [
      {
        "key": "siem-governance",
        "title": "Control assurance",
        "path": "/siem/governance",
        "requiredPermission": "SL_SIEM.view_securitycontrol"
      },
      {
        "key": "siem-compliance",
        "title": "Compliance assessment",
        "path": "/siem/compliance",
        "requiredPermission": "SL_SIEM.view_scapolicy"
      },
      {
        "key": "siem-audit-evidence",
        "title": "Audit evidence",
        "path": "/siem/audit-evidence",
        "requiredPermission": "SL_SIEM.view_securityreport"
      }
    ]
  },
  {
    "key": "siem-reporting",
    "title": "Reports & analytics",
    "items": [
      {
        "key": "siem-reports",
        "title": "Security reports",
        "path": "/siem/reports",
        "requiredPermission": "SL_SIEM.view_securityreport"
      },
      {
        "key": "siem-incident-reports",
        "title": "Incident reports",
        "path": "/siem/incident-reports",
        "requiredPermission": "SL_SIEM.view_securityreport"
      },
      {
        "key": "siem-scheduled-reports",
        "title": "Scheduled reports",
        "path": "/siem/scheduled-reports",
        "requiredPermission": "SL_SIEM.view_securityreportschedule"
      }
    ]
  },
  {
    "key": "siem-support",
    "title": "Training & support",
    "items": [
      {
        "key": "siem-training",
        "title": "Training lab",
        "path": "/siem/training"
      },
      {
        "key": "siem-knowledge",
        "title": "Knowledge base",
        "path": "/siem/knowledge"
      }
    ]
  },
  {
    "key": "siem-configuration",
    "title": "Configurations",
    "items": [
      {
        "key": "siem-data-sources",
        "title": "Data sources",
        "path": "/siem/data-sources",
        "requiredPermission": "SL_SIEM.configure_wazuh"
      },
      {
        "key": "siem-integrations",
        "title": "Integrations",
        "path": "/siem/integrations",
        "requiredPermission": "SL_SIEM.view_securityevent"
      },
      {
        "key": "siem-alert-policies",
        "title": "Alert policies",
        "path": "/siem/alert-policies",
        "requiredPermission": "SL_SIEM.view_detectionrule"
      },
      {
        "key": "siem-notifications",
        "title": "Notifications",
        "path": "/siem/notifications",
        "requiredPermission": "SL_SIEM.view_securityalert"
      },
      {
        "key": "siem-health",
        "title": "System health",
        "path": "/siem/health",
        "requiredPermission": "SL_SIEM.view_securityevent"
      },
      {
        "key": "siem-engine",
        "title": "Security engine",
        "path": "/siem/engine",
        "requiredPermission": "SL_SIEM.view_securityevent"
      }
    ]
  }
];
