# SL SIEM working draft

SL SIEM is a module of the maintained SL ERP source and a separate product profile.
It reuses Platform Core authentication, organization switching, active roles,
branding, navigation, module activation and audit infrastructure. It does not
create a separate user directory or bypass organization membership for platform
administrators.

## Try it in the ERP

Use the existing development environment and database. From the repository root:

```powershell
.\.venv\Scripts\python.exe backend\manage.py migrate SL_SIEM
.\.venv\Scripts\python.exe backend\manage.py seed_siem --admin YOUR_EXISTING_USERNAME --demo-tenants
.\start
```

On WSL/Linux, replace the Python executable with `.venv/bin/python` and use
`./start.sh`. The seed command authorizes the explicitly named existing account
as an administrator of the generated organizations; it never creates/logs a
password. Omit `--admin` to seed without changing user access.

Select **Agriculture and Food Authority** using the ERP organization switcher and
open `/siem/overview`. Other seeded tenants are Siakora Labs SIEM Demo and Demo
Enterprise SIEM Demo. Choose **Simulation** in the source selector to see seeded
training records; the UI opens on **Wazuh data**, which is empty until an import.
Their data is independent. `--tenant-code` and
`--tenant-name` can instead target an explicitly selected development organization.
The command enables SIEM for the selected tenants and preserves existing records.
Repeat runs do not duplicate the initial dataset. The dashboard can append more
synthetic scenarios after seeding.

Each initial organization has 24 fictional endpoints, 240 events, four detection
rules, endpoint vulnerability findings and an evidence-linked authentication
alert. Counts on the dashboards are database queries, not the historical AFA
reference figures. Weekday/weekend controls change synthetic connectivity only.
The labels do not represent current AFA monitoring.

## Working screens

- `/siem/overview`: executive metrics, event activity, severity, department,
  connectivity and investigation queue.
- `/siem/soc`: operational event categories, recent events and alerts; 10-second Wazuh / 30-second simulation
  refresh with a pause control. It polls stored records for the selected source;
  it does not initiate Wazuh imports automatically.
- `/siem/events`: search by description/host/user/category/IP, date-window and
  severity filters, sorting, pagination, raw JSON detail and CSV export (10,000-row cap).
- `/siem/alerts`: rule explanation, triggering evidence, investigation/dismissal
  and idempotent incident creation.
- `/siem/incidents`: lifecycle, required investigation notes and reopening.
- `/siem/endpoints`: observed Wazuh endpoints or synthetic training inventory.
  **Sync Wazuh inventory** separately reads Manager agents, status, OS, version,
  cluster node and group membership. Connectivity is a dated snapshot.
- `/siem/groups`: search groups observed in the latest agent inventory, review
  member/active/disconnected counts and export PDF or CSV. Empty configured
  Wazuh groups are not listed. Enrollment and group administration stay in Wazuh.
- `/siem/fim`: searchable file-change observations and reported before/after evidence.
- `/siem/sca`: assessment alert history, check results and remediation guidance;
  this does not establish a complete current compliance score.
- `/siem/mitre`: all observed technique IDs, reported tactics, counts and evidence drill-down.
- `/siem/vulnerabilities`: live bounded Wazuh state snapshots, CVEs, package versions,
  CVSS and separate ERP remediation ownership, due dates and notes. Dedicated
  state-index read access is required. SIM-VULN identifiers remain fictional.
- `/siem/rules`: four deterministic rules, thresholds, technique IDs and enable/disable.
- `/siem/training`: a benign failed-login investigation exercise.
- `/siem/integrations`: organization-scoped Wazuh settings, protected saved
  credentials, trusted CA input, explicit read-only connection tests and actual
  implementation status. Manual, permission-controlled Wazuh alert import is
  available after setup; normal setup does not require environment JSON.

All registers share the EDRMS compact workspace tabs, search toolbar, configurable
columns, density/full-workspace controls and pagination. Search, severity/status
filters and sorting are applied on the server. The PDF and CSV actions export the
selected register with the same filters, independently of the current page.
PDF reports include organization identity, a source-specific banner, filter/source
details, generated time, management summary, distribution chart, up to 200 rows,
review guidance, limitations and a manual review/sign-off area. The shared core's
private PDF download helper handles the generated file. CSV exports protect
spreadsheet formula prefixes and include an explicit synthetic column.

## Architecture and schema

```mermaid
flowchart LR
    Browser[React SIEM workspace] --> API[Django SIEM API]
    API --> Core[Shared ERP Platform Core]
    API --> Simulation[Tenant-scoped simulation provider]
    Simulation --> DB[(PostgreSQL application database)]
    Core --> DB
    Operator[Explicit operator connection test] --> Adapter[Read-only Wazuh adapter]
    Adapter --> Manager[Approved dedicated Wazuh Manager]
    Adapter --> Indexer[Approved dedicated Wazuh Indexer]
```

`SL_SIEM.models` contains Endpoint, SecurityEvent, DetectionRule, SecurityAlert,
Incident, IncidentNote and VulnerabilityFinding. Every record has a UUID, tenant,
creation time and synthetic indicator. Events retain timestamp, ingestion time
(`created_at`), provider/source identity, endpoint, category/action, severity,
user/IP, technique and raw JSON. The schema is a small normalization starting
point; complete ECS/OCSF mapping is pending.

WazuhConnection separately stores each organization's engine addresses, usernames,
encrypted passwords, approved index pattern, CA certificate and latest test state.
It is configuration, not synthetic security data. Its single organization
relationship is unique. The shared Platform Core credential service binds
encrypted values to their organization and engine purpose.

Uniqueness constraints prevent duplicate provider event IDs, endpoint identities,
tenant rule codes and alert deduplication keys. Indexes cover tenant/time,
tenant/severity/time and tenant/status. Alerts reference their source evidence.
Incidents have a one-to-one source alert, so retries return the original incident.
Lifecycle notes are append-only through the API. This is not immutable/WORM or
cryptographically tamper-evident storage.

The simulation provider always filters by tenant and synthetic indicator. The
Wazuh provider is separately opt-in and is not selected by dashboard requests.
It cannot mix production records into synthetic statistics. See
[Wazuh integration](WAZUH_INTEGRATION.md).

## Permissions and boundaries

Every API request requires an authenticated active user, active selected
organization membership, active organization, enabled SIEM module and the
relevant `SL_SIEM` model permission. Platform superusers also need an explicit
membership. Organization administrators use the shared core administrator
permission path; ordinary roles use the existing active-role checks. Revoked
membership cannot fall back to the legacy tenant profile.

Use shared Organization Settings to create tenant-scoped roles and assign Django
model permissions. A SOC analyst needs view permissions for events, alerts,
endpoints, incidents, findings and rules, plus `add_incident`, `change_incident`
and `change_securityalert` for investigations. Executives can receive the view
permissions only. Rule changes need `change_detectionrule`. Simulation generation
requires organization administration and `add_securityevent`.

API object lookups, exports and simulations use the selected tenant. The browser
cache keys include organization, membership, role and authentication scope.
Tenant query parameters cannot select a different organization. SIEM models are
not registered in global Django admin lists. Rule evaluation is bounded to 5,000
eligible events per rule and uses endpoint/user/IP grouping in a rolling window;
it is a draft deterministic engine, not a full correlation DSL or trained ML.

## PostgreSQL and standalone packaging

The same models work in the existing ERP database and a fresh SIEM product.
PostgreSQL is the intended deployment database. If the existing developer
configuration uses SQLite, running SIEM does not silently change that database.
Set a PostgreSQL `DATABASE_URL` before migrating a new deployment.

```bash
node scripts/package-product.mjs --profile siem --output output/products/siem-release-UNIQUE
```

The product selects `platform-core` and `siem`, their APIs/UI, the existing shared
core standalone migration baseline, and SIEM's own migrations. The internal
shared baseline currently lives under `product_migrations/edrms/Platform_Core`;
the Records business app is not included in the SIEM product. Never apply a
standalone baseline to an existing ERP database. The migration guard rejects
another product's migration history.

The packaging command verifies the exported source in isolation before archiving.
Use the generated product's `.env.example`, supply deployment secrets privately,
choose `POSTGRES_DB=sl_siem`, then follow the installation guide. A source export
or local build is not a production release or client acceptance.

## API routes and validation

All routes are under `/api/siem/`. `dashboard/`, `events/`, `endpoints/`, `alerts/`,
`incidents/`, `rules/`, `vulnerabilities/` and `status/` support GET. Events and
alerts have UUID detail GET routes. `simulation/` and `incidents/` support POST.
Incident, alert and rule UUID routes support the documented PATCH actions.
`events/export/?dataset=events&download=csv` downloads a tenant-filtered,
formula-protected CSV. Set `download=pdf` for the PDF report. Supported datasets
are events, endpoints, alerts, incidents, rules and vulnerabilities; each requires
its own view permission. Unknown datasets and arbitrary sort fields are rejected.
`connection/` supports administrator GET/PUT without returning passwords.
`connection/test/` supports an explicit, rate-limited, read-only POST probe.
`connection/import/` supports GET status and POST manual alert import, requiring
`SL_SIEM.sync_wazuh` and explicit import confirmation. See
[Wazuh integration](WAZUH_INTEGRATION.md) for setup, role-mapping exclusion,
multi-node topology, import scope and remaining production work. Use
`source=wazuh` or `source=simulation` consistently on searches, details, workflows
and exports; the API default is simulation. Imported alerts use the same ERP
incident lifecycle and required notes as training alerts. Source records remain
separate, and duplicate imports preserve analyst decisions.

The model/API acceptance suite covers authentication, membership revocation,
active organization/module checks, view-only authorization, foreign identifiers,
tenant parameters, simulation scope, evidence deduplication, consistent counts,
incident retry/lifecycle/note validation, filtering/pagination and export safety.
Provider tests mock all network calls and check disabled-by-default behavior,
tenant binding, HTTPS, certificate verification, timeouts and bounded pagination.

```powershell
.\.venv\Scripts\python.exe backend\manage.py test SL_SIEM --settings=SL_ERP.settings_sqlite_tests
node scripts/export-product.test.mjs
```

Automatic ingestion is available through `manage.py siem_wazuh_worker`: opt-in
organization schedules, 15-second alert polling, 5-minute inventory, a database
worker lease, persistent checkpoints and failure backoff. See
[WAZUH_INTEGRATION.md](WAZUH_INTEGRATION.md) for latency and late-arrival limits.

PostgreSQL RLS, MFA-specific SIEM acceptance, durable message queues,
load/HA/recovery testing, separate participant sandboxes,
external threat feed connectors, automated remote agent deployment, endpoint-response execution connectors and external notification delivery remain pending. AI is explicitly disabled by organization request. Local behavior review, indicator matching, human response coordination, assessments and scheduled PDF/Excel/CSV reports are implemented. No production throughput or security certification is claimed.

### Shared ERP Workflow review

SIEM workspaces retain the shared **Workflows** and organization administration
menus; **Platform Admin** is placed last. The same subscription, role and route
permission checks apply before these sections are displayed.

In a response playbook, assign all step owners and due dates, enter a submission
note, select an independent reviewer, then choose **Submit to ERP Workflow**.
The submitter needs `SL_SIEM.change_responseplan` and
`Platform_Core.forward_workflow`; the reviewer needs SIEM incident/response-plan
view permissions, `SL_SIEM.approve_responseplan` and
`Platform_Core.approve_workflow` in this organization. Shared core organization
administrator authorization remains supported. Neither the author nor the
submitter can approve their own submission.

The shared inbox receives a single assigned review with a fixed snapshot of the
steps, owners, dates, template version and source. Every decision requires a note.
Approval rechecks membership, module activation, current permissions, active
owners and the snapshot. Pending submissions prevent edits and cancellation.
The author or submitter can withdraw for changes; rejected and withdrawn
submissions remain in history and a fresh submission gets a new inbox item.
Submission retries reuse the pending request. Review and withdrawal lock the same
records in the same order. The response report includes submission history and
snapshot hashes. These hashes support consistency checks, not digital signatures.

This integration uses a named independent reviewer and the existing ERP inbox,
notifications and audit trail. It does not configure a multi-stage workflow graph
or execute endpoint commands. Older plans approved directly before adopting this
inbox flow remain readable; a submitted plan cannot bypass the inbox for approval.

### Endpoint administration from ERP

ERP screens now support group creation, adding an endpoint to a group, and new
agent registration through the Manager API. These explicit actions use a separate,
disabled-by-default management profile. Configure it in **Configurations → Data
sources → Agent management account**; the read-only collection account is preserved.
Use a restricted service identity and organization prefixes such as `erp-afa-`.
Management settings follow the active connection's API route, certificates and
dedicated-organization boundary; API/certificate changes require reconfirmation.

ERP role permissions are separate: `configure_wazuh_management`,
`create_wazuh_group`, `assign_wazuh_group`, and `enroll_wazuh_agent`, under the
`SL_SIEM` app. Each action also requires endpoint view access and an active selected
membership/module. Readers can continue using inventory without management rights.
Actions require a target, reason and explicit confirmation. Adding a group uses
`force_single_group=false`, preserving existing memberships. The engine rechecks
the exact endpoint ID/name and target group. A group configuration can affect
monitoring on its assigned endpoints. This feature does not edit group policies,
remove agents/groups, restart services or run endpoint commands.

Management request IDs deduplicate retries. The intent is committed before a
remote call, and only one management action runs per connection at a time. No
remote mutation is automatically retried. A lost/invalid response is recorded as
unknown and requires checking the engine before a separate request. Confirmed
empty groups appear in the group register. Assignment and enrollment request an
inventory refresh; they do not fabricate a live endpoint or observed membership.

Agent registration returns its ID in request history. Its enrollment key is
encrypted for up to ten minutes and available once, only to the requesting officer
who still has enrollment rights. Key collection removes the encrypted key from
the operation. Expired keys are erased on collection or that officer's next request
history read. The UI keeps a collected key outside query caches/browser storage,
clears it after sixty seconds and on organization changes, and offers manual clear.
History, audit events and regular responses exclude the key and API password.
Device agent installation, key import and network connectivity remain necessary
before logs flow. No live management account or remote writes are enabled merely
by applying the code/migrations.

### Product labels

Menus, screens, report source labels and role permission descriptions use neutral
security terminology. PDF/Excel/CSV presentation uses **Security data** rather than
the integration vendor name. Existing report narratives are relabeled at render
time; archived facts, hashes, raw evidence, API source enums, index patterns and
credential contexts retain their original values for compatibility and integrity.
Technical operator documentation may still identify the connector and its APIs.


## Security menu and AFA reporting (11 December 2026)

The SIEM navigation follows the agreed menu, with Home followed by nine ordered,
collapsible groups. Existing menu item IDs and role-access rows are preserved.
SIEM-only organizations display these groups without unrelated ERP sections.

| Group | Destinations |
| --- | --- |
| Overview | Executive dashboard; SOC dashboard |
| Security operations | Security events; Security alerts; Incident management; Threat hunting |
| Endpoint management | Endpoints; Endpoint groups; Agent deployment |
| Threat & vulnerability | Vulnerabilities; Threat intelligence; MITRE ATT&CK |
| Security monitoring | File integrity; Configuration assessment; Detection rules; Log monitoring |
| Compliance & assurance | Control assurance; Compliance assessment; Audit evidence |
| Reports & analytics | Security reports; Incident reports; Scheduled reports |
| Training & support | Training lab; Knowledge base |
| Configurations | Data sources; Integrations; Alert policies; Notifications; System health; Security engine |

`/siem/reports` provides management, SOC, vulnerability, inventory, incident,
configuration/file-integrity, MITRE, control-assurance, current SCA, behavior,
indicator-match, response-coordination and training templates. Reports use only
stored, tenant/source-scoped ERP data; generating reports adds no Wazuh requests.
Periods are rolling 1?90 days. Scope filters accept exact agent, department and
group; control and training reviews are organization-wide. Current-state measures
are labelled separately from activity comparisons. Every report shows collection
coverage, freshness and evidence limitations.

Definitions can be private or shared within authorized organization roles. Archived
facts are immutable through the API and identified by SHA256; the digest is not a
digital signature. Review decisions append separately. PDF, formatted Excel and
formula-protected CSV export the archived snapshot. Detail tables include at most
100 rows, grouped tables 20, and the executive briefing five; totals use the full
scoped query. PDF long cells show at most 600 characters, with the full archived
text available in Excel/CSV. Live registers retain the underlying evidence.

`siem_report_worker` processes due local schedules serially. Daily, weekly and
monthly schedules use an IANA timezone (default Africa/Nairobi), persist the exact
owner membership and recheck source permissions at execution. Leases and unique
schedule slots prevent duplicates; outages coalesce rather than producing a burst.
Revoked access pauses the schedule. The organization limit is 20 active schedules.
Results appear in report history; outbound email/SMS delivery is not configured.
Development startup and the SIEM Docker composition include this worker.

Assign rights in Organization Settings ? Roles and permissions. SIEM permissions
are available when the organization has SIEM enabled. Use separate rights for
viewing definitions (`view_securityreport`), saving (`add_securityreport`), editing
(`change_securityreport`), sharing (`share_securityreport`), creating snapshots
(`add_securityreportrun`), reading history (`view_securityreportrun`), downloads
(`export_securityreport`), reviews (`add_securityreportreview`) and schedule
view/add/change. Each report also requires the underlying data-view permissions;
revocation applies to previously archived downloads too. Control register view,
add and change rights are separate, and effective status requires a named owner
and evidence. No automatic legal or standards compliance certification is claimed.

## Local investigation, response and training

Threat intelligence supports organization-approved exact IP and SHA256 indicators,
required provenance, confidence and expiry. Explicit correlation checks up to seven
days of stored source IP/file-hash evidence, with at most 1,000 active indicators
and 5,000 matching observations per run. Overflow rejects the entire run. Match
provenance is retained and review notes are append-only. External feeds and
reputation lookups are not configured.

Threat hunting includes deterministic authentication comparisons for the latest
completed hour against seven stored days. Baselines require 20 observations on
three days spanning 72 hours. Failure-volume increases and sources absent from
the stored successful-login history produce explainable review cues. The bounded
run rejects more than 50,000 authentication observations or 1,000 findings rather
than publishing partial results. Missing history produces no risk conclusion.
Analysis is explicitly requested and uses no AI or external service.

Incident response playbooks have versioned steps, owners, due dates, independent
approval and ordered completion evidence. Another authorized member must approve;
self-approval is rejected. These are human coordination workflows, not endpoint
command execution. Use the Response playbooks button in Incident management.

Training has two versioned knowledge checks with server-calculated scoring and
feedback. Participants see their own assessment history; `view_all_trainingattempt`
allows organization training review. Assessment records are always synthetic.
They do not certify practical proficiency. Separate participant sandboxes remain
future deployment work.

Notifications provide a personal, source-scoped in-app alert inbox with severity
preferences and a reviewed marker; they do not dismiss source alerts. Agent
deployment provides approved Wazuh enrollment guidance and inventory verification;
remote installation automation is not configured. System health shows stored
worker/checkpoint status. The Security engine page flags AI as disabled.
