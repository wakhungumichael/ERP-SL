# SL SIEM Wazuh integration draft

Operator note (11 December 2026): product screens and reports use neutral security
labels. Connector identifiers, source evidence and this technical guide retain the
engine name. Explicit agent/group management is separate from the read-only
collection provider; see [endpoint administration](SIEM_DRAFT.md#endpoint-administration-from-erp).

The new management profile remains disabled until a restricted account is supplied
in **Configurations → Data sources → Agent management account**. No existing reader
permissions are widened. Configure a dedicated identity using only these needed
Wazuh RBAC actions:

| Purpose | Actions | Resource scope |
| --- | --- | --- |
| Create ERP-prefixed groups | `group:create` | `*:*:*` (Wazuh's create operation has no per-group resource); ERP enforces the configured prefix |
| Confirm target groups | `group:read` | `group:id:erp-afa-*` or the exact approved ERP group names |
| Read/assign approved endpoints | `agent:read`, `agent:modify_group` | Only approved agent IDs/groups in this dedicated environment |
| Add group membership | `group:modify_assignments` | Only the approved ERP group names |
| Optional agent registration | `agent:create` | `*:*:*` (Wazuh's create operation is resourceless); ERP enforces the configured agent-name prefix |

Do not grant engine user/security administration, delete, restart, upgrade,
uninstall, configuration-write or active-response actions. The code does not
provision this account or verify its complete effective policy set automatically;
an administrator must configure and review the restricted account. For a
multi-node Manager cluster, use the approved master API/stable route supporting
group creation, with its verified certificate identity. Live write acceptance
requires that account and an approved test endpoint/group.

Management APIs: `management/profile/` GET/PUT, `management/operations/` GET/POST,
and `management/operations/<uuid>/key/` POST. Every live write is explicit; request
IDs deduplicate repeats. Unknown outcomes are never automatically retried. Agent
keys are encrypted, requester-only, ten-minute/one-time collection, and omitted
from operation history and audit events. Installing the agent and importing the
key on the device remain separate endpoint administration steps.

The browser never calls Wazuh or receives Wazuh credentials. The backend has
separate simulation and read-only Wazuh providers. Dashboards can select training
data or imported Wazuh alert observations. A configured connection alone
does not imply that an import or deployment acceptance test has succeeded.

The Wazuh client supports explicit Manager authentication and a bounded
agent inventory request, plus bounded Indexer alert searches by time window.
It verifies TLS, permits a custom CA bundle, disables redirects, uses connection
and response timeouts, and reads encrypted organization credentials or optional
named backend environment variables. It provides no deletion, enrollment, rule
deployment or active response.

Reference APIs:

- [Wazuh 4.14 Manager authentication](https://documentation.wazuh.com/4.14/user-manual/api/getting-started.html).
- [Wazuh 4.14 Indexer API](https://documentation.wazuh.com/4.14/user-manual/indexer-api/index.html).

## ERP accounts and the Wazuh data connection

Create staff and analyst accounts through the shared ERP user administration,
assign organization memberships and SIEM permissions through ERP roles, and use
the ERP login. Users do not need individual Wazuh accounts to use this module.
Search, investigations, incident ownership, exports and audit access use those
ERP permissions. Creating an ERP user does not create or authorize a Wazuh user.

Each organization needs a dedicated Wazuh environment and at least one backend
connection profile authorized to read it. **Connect Wazuh** supports separate
profiles for a local SSH tunnel, same-host Docker networking, and custom
endpoints. Only one profile is active for imports at a time; switching profiles
does not delete their settings. These profiles are alternate network routes to
the same dedicated Wazuh environment. Imported observations remain in the
organization's ERP workspace when the active route changes. Separate Wazuh
clusters per organization are not yet isolated in the ERP data model.

The UI provides endpoint presets, so operators do not paste a JSON file.
Existing read-only Manager and Indexer credentials can be entered directly;
the account-creation command is optional. Credentials stay encrypted in the
backend and are not shared with analysts. Usernames and passwords may be left
blank while preparing a profile for the SSH account-provisioning workflow.
The profile also needs a working network route.

The connector supports connection verification, bounded manual imports and an
opt-in background ingestion worker. ERP login and service-account provisioning
alone do not enable automatic ingestion.

## Automatic ingestion and Wazuh load

Enable automatic sync in the SIEM integration panel. The ERP background worker
checks for alerts **15 seconds after each completed batch**; endpoint inventory
and observed group membership refresh **every 5 minutes**. Active Wazuh dashboard,
event and alert screens refresh ERP data every **10 seconds**. More browser tabs
do not cause more Wazuh polls. This is near-real-time polling, not an instantaneous
stream; indexing delay, network latency, ERP processing and backoff add latency.

The worker serializes scheduled jobs across the ERP database with a renewable
lease. Each alert request reads a small timestamp window (at most 30 seconds of
forward progress plus 30 seconds of replay), with a 2,000-alert and 8 MiB response
cap, a 10-second server search timeout, and verified HTTPS. It counts only enough
matches to detect overflow. Inventory does not run on every alert poll. Reference:
[OpenSearch search limits and timeouts](https://docs.opensearch.org/latest/api-reference/search-apis/search/).

Successful batches atomically save events and advance a durable source checkpoint;
replayed events preserve analyst decisions. Restarts resume from that checkpoint,
including after outages, in bounded windows. Oversized batches reduce forward
window size without advancing past unread data. Incomplete searches are rejected.
An unavailable or busy Indexer triggers 30, 60, 120, 240, then 300-second backoff;
numeric `Retry-After` is honored up to one hour. There is no tight retry loop.
If even the minimum batch cannot fit, the checkpoint stops and the UI reports
backoff rather than silently dropping a batch. New schedules start around the
last minute; older history requires an explicit backfill. Indexing arrivals more
than 30 seconds behind the event checkpoint require a reconciliation/backfill;
the polling feed does not guarantee capture of arbitrarily late events.

From the repository root, after applying migrations:

```powershell
# Persistently enable the selected organization and start its worker.
.\.venv\Scripts\python.exe backend\manage.py siem_wazuh_worker --tenant-code afa-1 --enable
# Normal worker service (processes all enabled organizations).
.\.venv\Scripts\python.exe backend\manage.py siem_wazuh_worker
# Pause; a batch already running may finish.
.\.venv\Scripts\python.exe backend\manage.py siem_wazuh_worker --tenant-code afa-1 --disable
```

`npm run dev:all:reporting` also starts the worker when SIEM is installed. In a
deployment, supervise `manage.py siem_wazuh_worker` as a separate persistent
service beside the web process. The standalone SIEM package includes
`deployment/products/compose.siem.yml`; add it after `compose.yml` when starting
the product with Docker Compose to run the `siem-sync` service. It inherits the
backend's database, encryption key, licence configuration and network settings.
The SSH tunnel must remain running for local
SSH profiles. The UI distinguishes enabled, worker offline, healthy, catching up,
and backoff, and displays the last successful sync and checkpoint. Merely enabling
the schedule without a worker does not import data. For this local AFA setup,
enable `afa-1`; the alternate `afa` workspace can remain manual to avoid polling
the same Wazuh environment twice.

## Network access comes first

The API URLs must be reachable from the **ERP backend server**. They do not need
to be publicly reachable by users' browsers. The example ports are defaults,
not requirements: Manager API `55000`, Indexer API `9200`, and dashboard `443`.
`8200` is not the default Indexer port. See the
[Wazuh port table](https://documentation.wazuh.com/current/getting-started/architecture.html).

For **managed Wazuh Cloud**, both APIs are unavailable externally by default.
Use **Help** in the Wazuh Cloud Console to request Manager and Indexer API access
from the ERP backend's fixed public outbound IP. Ask support for the exact API
URLs, ports, authentication requirements and permitted methods. Dashboard access
on HTTPS alone does not establish direct API access. The
[Cloud technical FAQ](https://documentation.wazuh.com/current/cloud-service/your-environment/technical-faq.html)
documents IP-specific authorization and GET-only Indexer access after approval.
The current draft sends Indexer searches with POST, so the Cloud transport must
be adapted and verified against the permitted GET search endpoint before using
that access. A successful self-hosted test does not establish managed Cloud compatibility.

Use the exact organization code shown by the backend, not a shortened display
name. In the current local AFA workspace this code is `afa-1`.

For **self-hosted Wazuh**, connect the backend over a private network/VPN, or use
an authenticated HTTPS reverse proxy restricted to the ERP backend. Keep native
API ports private. The connector accepts HTTPS base URLs with a custom port or
path prefix; use the exact approved address, including any prefix. Supplying an
HTTPS URL without an explicit port uses `443`, but that endpoint must actually
route to the corresponding API. Simply substituting the dashboard URL will not
create an API route.

### Development without a VPN

For the supplied SSH destination, run the interactive helper from the repository
root in your own PowerShell terminal:

```powershell
.\scripts\start-wazuh-tunnel.ps1 -SshTarget siem@siem.afa.go.ke
```

Enter any SSH password only in that terminal. Leave it open while the ERP uses
the tunnel. SSH displays no characters or stars while a password is typed; type
the password and press Enter. After login, this command intentionally stays
quiet without returning to the PowerShell prompt. A returned PowerShell prompt
means the foreground tunnel has ended. In a second terminal, check for local
listeners with `Get-NetTCPConnection -State Listen -LocalPort 15500,19200`.
Listening ports confirm local forwarding only, not API reachability or valid TLS.
Check both saved API routes and their certificates without administrator
credentials or account changes:

```powershell
.\.venv\Scripts\python.exe backend\manage.py setup_siem_wazuh --tenant-code afa-1 --check-network
```

The check sends an unauthenticated HEAD request to each API. An HTTP 401 can
confirm reachability and verified TLS, but does not confirm authentication or
permissions. Account setup runs this check before asking for SSH/sudo passwords
or creating a recovery file. A separate SSH bootstrap session closing normally
does not close or replace the foreground tunnel needed for the API requests.

The helper accepts `-SshPort`, `-IdentityFile`, API destination hosts
and ports, and local listener ports. It makes no server configuration changes.
The helper requires interactive authentication if no accepted SSH key is
available. Defaults assume both APIs are reachable from the SSH host itself.

An administrator can permit SSH local forwarding instead. Run the tunnel on the
machine hosting the ERP backend. The following is a template, not a tested AFA
configuration; replace `SSH_USER@SSH_HOST` with the approved SSH destination:

```powershell
ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -L 127.0.0.1:15500:127.0.0.1:55000 -L 127.0.0.1:19200:127.0.0.1:9200 SSH_USER@SSH_HOST
```

This assumes both APIs run on the SSH server itself. For separate API hosts,
the administrator must supply their private addresses in place of the remote
`127.0.0.1` values. Keep local listeners bound to loopback. Verify the SSH host
fingerprint through the administrator; do not disable host-key checks. The
tunnel requires working SSH access and forwarding permission. Its startup does
not prove that either destination API is reachable. See
[OpenSSH local forwarding](https://man.openbsd.org/ssh.1).

HTTPS verification remains required inside the tunnel. Use a localhost API URL
and, under **SSH tunnel certificate settings**, set the certificate's DNS/IP name
when it differs from the URL hostname. This separate TLS name is used for both SNI and hostname verification, including
when a Docker service DNS name differs from the certificate identity. The
explicitly trusted certificate must match the configured TLS name. This does not
require a Windows hosts-file change. For example, the collected AFA certificates
use Manager `localhost` and Indexer `wazuh.indexer`:

| Setting | Manager | Indexer |
| --- | --- | --- |
| API URL through the local tunnel | `https://localhost:15500` | `https://localhost:19200` |
| TLS certificate hostname | `localhost` | `wazuh.indexer` |

These values apply to the supplied development tunnel; production URLs and
certificates must match the actual deployment. Changing a saved TLS name requires
re-entering that engine's password, as with an API URL or account change.

If SSH is unavailable, the server administrator can configure restricted HTTPS
API proxy routes on port `443`. Dashboard-only access cannot establish either
of these connections. Continue with simulation until one approved route exists.

### Collect the certificates over SSH

Leave the tunnel running, then open a second PowerShell terminal at the project
root and run:

```powershell
.\.venv\Scripts\python.exe .\scripts\wazuh-certificates.py --ssh siem@siem.afa.go.ke
```

This separate SSH session may prompt for an SSH password and a sudo password.
Enter them only in that terminal. Existing SSH host verification remains required.
The read-only collector checks native host paths and running Wazuh Docker/Podman
containers, including their configured Manager and Indexer certificate paths.
Container discovery reads only IDs, names and image names. Inside a matching
container it uses bounded file reads; it does not inspect container environments,
authentication databases, keys or secrets. It rejects private-key content and does
not export API configuration or service-account credentials. No remote files or
services are changed. Use `--no-sudo` only if the SSH account can already read the
certificate files; custom SSH ports use `--port` and keys use `--identity-file`.

Public certificates and `summary.json` are saved in a new ignored directory
under `.local/wazuh/`. When no certificates are found, the diagnostic summary is
still saved, including runtime access errors, container inventory, checked sources
and missing certificate paths. Encoded export data is hidden from terminal output;
interactive prompts remain visible. The summary records certificate fingerprints, DNS/IP
subject alternative names, expiry and local TLS handshake results. The exact
server certificates obtained through verified SSH are also saved as
`trusted-server-certificates.pem`. These checks trust those certificates directly
and verify the certificate identity and expiry through the tunnel, without sending
HTTP requests or API credentials. They do not install certificates into Windows,
edit the hosts file or save ERP connection settings. Missing certificate SANs
require a suitable replacement API certificate; do not bypass hostname checks.
`connection-settings.json` contains a disabled settings proposal with empty API
usernames and no passwords. Complete the service accounts and organization
confirmation in the ERP form before enabling a read-only test.

Recheck an existing export without another SSH password prompt:

```powershell
.\.venv\Scripts\python.exe .\scripts\wazuh-certificates.py --review .local\wazuh\EXPORT_DIRECTORY
```

The AFA Indexer CA was collected successfully but lacks a key-usage extension,
which Python 3.13 strict X.509 validation rejects. Trusting the exact SSH-exported
server certificate avoids relying on that CA while retaining `CERT_REQUIRED`,
strict X.509 validation, hostname checks and expiry checks. It uses an explicitly
trusted server certificate as the trust anchor. When the server certificate is
renewed, collect and verify the replacement before updating the saved trust
bundle. No server CA, certificate, service or firewall change is made by these
development helpers. See [Python's certificate verification flags](https://docs.python.org/3.13/library/ssl.html#ssl.VERIFY_X509_PARTIAL_CHAIN).

The built-in paths follow the documented
[Manager HTTPS configuration](https://documentation.wazuh.com/current/user-manual/api/securing-api.html)
and [Indexer certificate settings](https://documentation.wazuh.com/current/user-manual/indexer-api/configuration.html).
The standard Docker layout follows the
[official Wazuh Docker configuration](https://github.com/wazuh/wazuh-docker/blob/v4.14.2/single-node/docker-compose.yml),
including `/usr/share/wazuh-indexer/config/opensearch.yml`. Custom installations
can specify `--manager-container`, `--indexer-container`, `--manager-cert`,
`--manager-ca`, `--indexer-cert` and `--indexer-ca`. Container selectors are names
or IDs from the summary; certificate paths are absolute Linux paths inside that
host/container. A `FileNotFoundError` for host paths after successful SSH/sudo
means those paths are absent, rather than an API password or tunnel failure.

## Configure from the ERP interface

Open **Security operations > Integrations & roadmap > Connect Wazuh** in the
selected organization. Organization administrators, or roles with
`SL_SIEM.configure_wazuh`, can configure the connection.

1. Select **Local SSH tunnel**, **Same-host Docker**, or **Custom endpoint**.
   The first two presets fill in common API URLs and certificate names. The
   same-host preset requires the ERP backend and Wazuh containers to share a
   Docker network.
2. Keep the preset URLs, or enter the API addresses reachable from the ERP
   backend. Enter the read-only service usernames and passwords if you already
   have them. For SSH reader-account setup, leave these fields blank.
3. Set the approved alert index pattern.
4. If private certificates are used, select or paste the PEM CA certificate chain
   or verified SSH-exported server certificates under **Trusted certificates**.
   Leave this field blank for publicly trusted HTTPS certificates.
5. Confirm that this environment is dedicated to the selected organization.
   Leave read-only access disabled while preparing blank credentials for SSH
   provisioning; the setup command enables the profile after verifying its new
   readers. With existing credentials, authorize read-only access.
6. Save the profile. For existing credentials, select **Test connection**. For
   SSH provisioning, keep the tunnel running and run the setup command below.

Save persists settings without making network requests. Test makes only a Manager
authentication/inventory request and a bounded Indexer search. Results show the
last test time and an actionable, sanitized status. Tests are limited to five
requests per user per minute. No test runs automatically when settings load.

Passwords are write-only, stored encrypted, and bound to the organization and
engine purpose. A blank password keeps its saved value. Changing an API address
or username requires re-entering that engine's password so saved secrets cannot
be forwarded to a different endpoint. Responses expose only password-configured
flags, never password values or ciphertext. Configuration APIs are private and
non-cacheable; changes and connection tests use the shared ERP audit trail.

Encryption uses the deployment's existing Django `SECRET_KEY` with a separate
derivation purpose, or an optional `PLATFORM_CREDENTIAL_KEY` Fernet key. Preserve
the original key in the deployment's secret/backup process. Production rejects the
known insecure development secret. Rotating the encryption key requires a
controlled re-encryption process or re-entering the connection passwords.

The form replaces the need to maintain environment JSON for normal setup.
Each profile's read-only authorization remains separate from selecting it as the
active import profile. Connection testing does not enable live dashboard
synchronization; simulation remains separate.

For **same-host Docker**, the ERP backend must share a Docker network with the
Wazuh Manager and Indexer. The preset uses `single-node-wazuh.manager-1:55000`
and `single-node-wazuh.indexer-1:9200`, with the certificate identities
`localhost` and `wazuh.indexer`. Verify those names from the actual deployment;
containers on different Docker networks cannot resolve one another. Keep the
published host API ports restricted by the server firewall.

## Create dedicated reader accounts using SSH

If the API credentials are unknown, an administrator can create two new service
accounts without changing existing accounts or resetting passwords. Keep the
SSH tunnel running and preview the exact permissions first:

```powershell
.\.venv\Scripts\python.exe backend\manage.py setup_siem_wazuh --tenant-code afa-1
```

For the AFA Docker deployment, run the following in a second terminal. The local AFA organization code is `afa-1`. Use `--dedicated` only when the
Wazuh environment belongs exclusively to that organization:

```powershell
.\.venv\Scripts\python.exe backend\manage.py setup_siem_wazuh --tenant-code afa-1 --ssh siem@siem.afa.go.ke --manager-container single-node-wazuh.manager-1 --dedicated --apply
```

Enter SSH and sudo passwords only at the terminal prompts. The helper uses strict
SSH host verification and reads the four configured API bootstrap values from
the Manager container's Docker configuration. It tries existing Docker access,
then `sudo -n docker`, and prompts for `sudo docker` only if needed. Python runs
as the SSH user; no passwordless root-Python rule or `siem-codex` sudoers file is
required. Those values are encrypted to an
ephemeral local key before leaving the remote process; they are never displayed,
written to a credential file, or saved as the ERP connection credentials. Docker
and OpenSSL must be installed on the remote host. If the configured bootstrap
values are missing, stale or insufficiently privileged, setup stops; it does not
guess passwords or reset accounts. Omitting `--ssh` instead prompts locally for
the two API administrator accounts, with hidden password input.

The applied setup creates a Manager user and role, and an Indexer user and read
role restricted to the saved alert index pattern. Wazuh makes policy definitions
unique: setup reuses an existing policy only when its complete permissions match
the requested `agent:read` policy. Normally this is the built-in
`agents_read_agents` policy. If no exact match exists, setup creates a new policy.
Existing policies are never edited or deleted by cleanup. Manager RBAC must use
`white` mode. Setup verifies the
new Manager user has only its new role and cannot run as another user. It also
checks the Indexer's effective roles and rejects unexpected additional roles
(including an automatically mapped `own_index` role). By default it never changes
global role mappings. RBAC mode and existing role permissions are never changed.
See the [Wazuh RBAC configuration guide](https://documentation.wazuh.com/current/user-manual/api/rbac/configuration.html)
and [OpenSearch security API](https://docs.opensearch.org/2.19/security/access-control/api/).

After successful verified HTTPS reads using both new accounts, setup saves their
passwords encrypted in the selected organization's connection, enables its
read-only tests and records an audit event. Existing saved passwords are
preserved: this command refuses to replace them. Local connection edits during
setup also cause it to stop. On failure it attempts to remove only the resources
it created and lists any resources that need administrator review.

If setup fails after SSH authentication, an error now identifies the rejected
Manager operation and numeric Wazuh codes, without printing the remote response
body or credentials. For example, code `4009` from `POST /security/policies`
indicates an existing policy name or definition. The SSH connection closing
after the encrypted bootstrap exchange is expected; subsequent API operations
use the separate tunnel. A final `Permission denied (publickey,password)` instead
means SSH login did not succeed on that attempt.

Before remote changes, it writes an encrypted reader recovery record under
`.local/wazuh/<generated-manager-user>.encrypted`, bound to the organization and
the deployment encryption key. This contains only the generated reader plan,
never bootstrap credentials. Keep it private with the deployment backup; it is
excluded from product exports. A successful setup verifies connectivity but does
not start ingestion. Run a manual import separately after successful setup.

### Resolve an automatically mapped own_index role

OpenSearch's default `own_index` mapping assigns the role to `users: ["*"]`.
That built-in role grants full index permissions for an index named after the
current user, and cluster composite operations. It is not a read-only role.
Therefore the normal setup rejects it and attempts cleanup. Source definitions:
[default mapping](https://github.com/opensearch-project/security/blob/2.19.4.0/config/roles_mapping.yml),
[built-in permissions](https://github.com/opensearch-project/security/blob/2.19.4.0/src/main/resources/static_config/static_roles.yml).

An administrator can explicitly authorize a narrow exclusion for the new ERP
service identity. Preview it without making server requests:

```powershell
.\.venv\Scripts\python.exe backend\manage.py setup_siem_wazuh --tenant-code afa-1 --exclude-own-index
```

To apply, keep the API tunnel running and execute:

```powershell
.\.venv\Scripts\python.exe backend\manage.py setup_siem_wazuh --tenant-code afa-1 --ssh siem@siem.afa.go.ke --manager-container single-node-wazuh.manager-1 --dedicated --exclude-own-index --apply
```

`--exclude-own-index` authorizes a change to the shared `own_index` role mapping.
The helper accepts only its unmodified default `users: ["*"]`, with no backend
role, combined backend role or host mappings, and a non-reserved mapping. It
replaces only the `users` field with a Java regular-expression pattern matching
every username except the exact newly generated Indexer service username.
Existing role permissions and all other users' mapping behavior are preserved.
Custom mappings require administrator review; they are not rewritten.

The helper re-reads the mapping immediately before replacing only `/users`, then
reads it again to verify the result. OpenSearch Security 2.19 accepts JSON Patch
`add`, `replace` and `remove`; it rejects `test` with HTTP 400
([API implementation](https://github.com/opensearch-project/security/blob/2.19.4.0/src/main/java/org/opensearch/security/dlic/rest/api/AbstractApiAction.java)).
These checks are not an atomic compare-and-swap: avoid concurrent administrator
edits to this mapping during setup or rollback. Observed conflicting edits stop
automatic changes, but an edit between a read and its write can race.
The original `users` field and proposed replacement are included in the encrypted
reader recovery record before changes. On failure, cleanup first removes the new
Indexer user, then restores the original `users: ["*"]` field only if the current
users field still matches this attempt's exclusion. If
the user cannot be removed, the exclusion stays in place rather than restoring
its write-capable role. Observed external users-field edits are preserved and reported for
review. Successful setup leaves only the new service user excluded and still
requires its effective Indexer roles to contain only its alert-reader role.
This option has not been applied automatically to AFA.

## Multiple nodes and multiple clusters

One organization can use a Wazuh cluster with multiple Manager nodes and multiple
Indexer nodes through the active connection profile. Configure a stable HTTPS
Manager API endpoint and a stable HTTPS Indexer endpoint, backed by appropriately
configured load balancers or proxies. The ERP connects to those API endpoints;
it does not need a connection per worker or an API exposed on each public IP.
The Manager API and Indexer require distinct upstream routing even when they
share a domain. Agent traffic balancing is a separate service from API routing.

For a server cluster, run account provisioning against its approved master API
route, and use the actual Manager container name with `--manager-container`.
The SSH helper can forward to private remote API hosts using `-ManagerHost` and
`-IndexerHost`; those destinations must be reachable from the SSH jump host.
The supplied single-node container name is a default, not a multi-node limit.

Every load-balanced backend must have the correct server identity and trust
configuration. For production, prefer a maintained CA trust chain; leaf-pinned
certificates collected from one node do not automatically trust other nodes.
Test authentication, index permissions, API routing and node failure through the
actual cluster endpoints. Current client requests use one URL per engine and
bounded timeouts; they do not implement a node list, health-based failover,
topology discovery, or automatic retry against another node. Load-balancer
failover must be configured and verified externally. Multi-node acceptance
testing has not yet been performed.

Connection profiles currently represent alternate access routes to the same
Wazuh environment; switching routes does not scope imported observations by
profile. Event identity is stable across profiles, so re-importing the same
Wazuh index/document through another route is deduplicated. Multiple independent
Wazuh clusters for one ERP organization need
provider identity on imported records, independent checkpoints and credentials,
and deduplication across sources. A single Wazuh cluster shared by different ERP
organizations additionally needs enforced source-side tenant isolation. The
current draft supports only a dedicated environment per organization; an ERP
filter or an agent-group label alone does not provide that isolation.

References: [Wazuh cluster architecture](https://documentation.wazuh.com/current/user-manual/wazuh-server-cluster/architecture-overview.html),
[Wazuh load balancers](https://documentation.wazuh.com/current/user-manual/wazuh-server-cluster/load-balancers.html).

## Optional legacy operator configuration

Only configure this after authorization for the exact environment. Start with
an approved nonproduction Wazuh environment. This draft requires a **dedicated
environment per tenant** and a least-privilege service account restricted to its
approved alert indices. It does not support shared-manager tenant isolation by
adding a browser filter or treating agent groups as a security boundary.

The UI does not accept this JSON; use connection profiles instead. Existing
deployments may still use the legacy backend-only `SIEM_WAZUH_CONNECTIONS`
configuration. For example, with the
real Platform Core tenant ID substituted for `123`:

```json
{
  "afa-1": {
    "enabled": true,
    "dedicated": true,
    "tenant_id": 123,
    "manager_url": "https://approved-manager.example.internal:55000",
    "indexer_url": "https://approved-indexer.example.internal:9200",
    "index_pattern": "wazuh-alerts-4.x-*",
    "ca_bundle": "/run/secrets/wazuh-ca.pem",
    "manager_user_env": "SIEM_AFA_MANAGER_USER",
    "manager_password_env": "SIEM_AFA_MANAGER_PASSWORD",
    "indexer_user_env": "SIEM_AFA_INDEXER_USER",
    "indexer_password_env": "SIEM_AFA_INDEXER_PASSWORD"
  }
}
```

Set the four referenced variables through the deployment secret mechanism. Do
not place actual values in source distributions, frontend settings, this document
or logs. Omitting configuration or setting `enabled` to false disables the client.
The explicit tenant ID guards against accidentally reusing a configuration under
a different local organization code; source-side service permissions still need
independent validation. A public HTTPS certificate can use the default trust
store by omitting `ca_bundle`. TLS verification cannot be disabled.

Then an authorized operator may run:

```bash
python backend/manage.py check_siem_wazuh --tenant-code afa-1
```

The command performs authentication, one agent query and one alert search, emits
a sanitized success/failure audit record, and prints no raw events or credentials.
It imports no data and changes no endpoint state. It is not executed automatically.

## Manual endpoint alert feed

After saving and verifying the service connection, open **SIEM > Integrations**,
choose the time window and alert limit under **Import endpoint alert logs**,
confirm the import and select **Import Wazuh alerts**. The operator needs
`SL_SIEM.sync_wazuh` (or organization-administrator access). The backend endpoint
is `GET/POST /api/siem/connection/import/`; POST requires `confirm_import: true`.
Import requests are rate-limited to two per user per minute; status reads do not
consume that import quota.
Import executes synchronously; for larger windows use the CLI:

```powershell
.\.venv\Scripts\python.exe backend\manage.py sync_siem_wazuh --tenant-code afa-1 --minutes 15 --maximum 1000 --apply
```

Without `--apply`, this command previews the operation and sends no requests.
Supported windows are the last 1–1440 minutes, with a hard limit of 5000 alerts.
The provider reads one bounded OpenSearch search batch, requesting one extra hit
and a bounded hit count to detect overflow. It verifies an exact count matching
the returned records before importing. This uses the existing index-read role
without cluster-level scroll permissions or changes to source documents.
Failed shards, timeouts, early termination, incomplete counts, invalid
records and over-limit windows abort the import without committing records.
Reduce the time window when limits are reached. Empty completed windows are
reported as zero records; they do not claim monitoring coverage.

The import normalizes alert timestamp, agent ID/name/IP, rule, description,
source IP, username, severity, MITRE technique and source evidence. Its ERP
severity mapping is: Wazuh levels 0–3 informational, 4–6 low, 7–9 medium,
10–12 high and 13–15 critical. This grouping is an ERP presentation choice.
Event identity includes the connection, source index and source document ID.
Repeated windows reuse events and preserve analyst alert status and incidents.
Imported Wazuh rules are separate from simulation rules; disabling one locally
suppresses new ERP alerts for subsequent new events without changing Wazuh.

Observed endpoints use connectivity **unknown** and OS **Not collected**. Alert
presence does not prove an agent is online. The source Indexer retains full
evidence. ERP stores a working copy capped at 64 KB; oversized source content is
reduced to bounded metadata and a 16,000-character log excerpt and explicitly
marked `source_truncated`. This reads the configured alert index, not all raw
agent logs or unconfigured archive indices.

Choose **Wazuh data** in the workspace to search imported records. The same
source filter applies to dashboard counts, event/alert/incident registers, detail
reads, PDF and CSV. API callers use `source=wazuh`; the API default remains
`source=simulation` for compatibility. An analyst can open an incident from an
imported alert, record evidence and remediation notes, and progress through
triage, investigation, containment, eradication, recovery and resolution. Those
are ERP investigation records; no endpoint command or automatic remediation is
sent. Reports identify Wazuh-source observations and retain the analyst-review
qualification.

The import state records the attempted window, counts and sanitized result.
A database lease prevents simultaneous imports for the same Wazuh source;
completed records and their result commit in one transaction. Settings changes,
cancellation requests or an expired run losing ownership cause its commit to be
rejected. Transient network errors and HTTP 429/5xx responses can be retried
with bounded exponential backoff. The UI can request cancellation while a
bounded request is running. Cancellation is cooperative: the in-flight bounded
HTTP request is allowed to finish, then the import checks the request and skips
the database commit.

The `sync_siem_wazuh` management command also supports operator-run incremental
synchronization with a durable checkpoint and configurable overlap. Prefer the
automatic worker above for continuous ingestion; this command is for controlled
one-off runs. Do not run a second scheduler alongside the worker:

```powershell
python backend\manage.py sync_siem_wazuh --tenant-code afa-1 --incremental --minutes 1440 --retry-attempts 3 --apply
```

An incremental run refuses to jump over a checkpoint gap larger than its
configured lookback. Use bounded, resumable backfill windows to fill gaps:

```powershell
python backend\manage.py sync_siem_wazuh --tenant-code afa-1 --backfill-start 2026-12-01T00:00:00Z --backfill-end 2026-12-02T00:00:00Z --minutes 15 --maximum 1000 --retry-attempts 3 --apply
```

Each backfill window commits independently and is deduplicated, so a failed
command can be rerun safely. Review the preview before adding `--apply`.
Monitor the latest window, status, attempt count and checkpoint in the import
panel or through `GET /api/siem/connection/import/`.

The `purge_siem_wazuh` command defaults to a dry-run and only deletes old,
unalerted Wazuh observations; alert-linked evidence is retained:

```powershell
python backend\manage.py purge_siem_wazuh --tenant-code afa-1 --days 365
python backend\manage.py purge_siem_wazuh --tenant-code afa-1 --days 365 --apply
```

Choose retention periods to meet organizational policy. Schedule retention only
after review of the dry-run output and backup/restore procedures.

## Endpoint inventory and groups in the local ERP

The Manager's agent inventory is separate from Indexer alert events. In
**SIEM > Endpoints**, **Endpoint groups**, or **Integrations**, select Wazuh data
and click **Sync Wazuh inventory**. The card identifies the active organization
by name and code. Organization `afa` and organization `afa-1` have separate
records and connection profiles; configuring one does not populate the other.
The earlier December 6 import in `afa` also falls outside a 24-hour event view
on December 11; choose a longer event range to review historical observations.

```powershell
.\.venv\Scripts\python.exe backend\manage.py sync_siem_wazuh_inventory --tenant-code afa-1 --apply
```

The read uses the existing `agent:read` scope and excludes Manager agent `000`.
It validates every bounded page before atomically updating agents and memberships.
No enrollment, group changes, rule deployment or response commands are sent.
Agents missing from a successful new snapshot keep their event evidence, but
are excluded from the current inventory and group counts. Failed/incomplete reads
preserve the previous snapshot. Group totals represent memberships; one agent
can belong to several groups. Empty configured groups require a separate
authorized group-configuration feed and are not presented as collected here.

The ERP endpoints are `GET/POST /api/siem/connection/inventory/` and
`GET /api/siem/groups/`. Sync requires endpoint-view and `sync_wazuh` permissions;
POST needs `confirm_sync: true`. Groups support search, pagination and
`download=csv` / `download=pdf`. Endpoint lists accept an exact `group` filter.

On 2026-12-11 the `afa-1` local profile completed a real Manager inventory read
of 253 agents and 10 populated groups. A complete one-minute Indexer window
imported 873 events and 31 distinct detection rules. These are dated acceptance
results, not current monitoring totals. The original `afa` workspace also
received an independent inventory update. The local API returned the expected
tenant-scoped counts. The UI starts manual imports at one minute / 5000 alerts:
the observed five-minute window exceeded the cap. Increase the window only when
its complete count and response size fit the bounds. Imports remain explicit;
this check did not enable scheduling or send endpoint response commands.

## Analysis and vulnerability implementation

### Implemented analysis and vulnerability workspaces

The integrations roadmap now distinguishes delivered features from remaining
work. Open `/siem/fim`, `/siem/sca`, `/siem/mitre` and `/siem/vulnerabilities`.
All of these screens use the selected organization and data source, shared ERP
permissions, server-side search, and filtered PDF/CSV exports.

FIM shows reported file paths, changes, before/after hashes and available user,
process and diff evidence. SCA shows **assessment alert history**, including
policy/check identity, result and remediation guidance. Wazuh sends check-change
alerts and scan summaries, so this feed does not establish a full current
compliance score. See [Wazuh SCA behavior](https://documentation.wazuh.com/current/user-manual/capabilities/sec-config-assessment/how-it-works.html).

MITRE coverage counts every retained valid technique ID, rather than just the
first technique on a rule. It includes reported tactic counts and drill-down to
source observations. Tactic associations come from matched rules; an observed
technique is not a claim of complete ATT&CK detection coverage.

Existing local evidence can be indexed without contacting Wazuh:

```powershell
.\.venv\Scripts\python.exe backend\manage.py backfill_siem_analysis --tenant-code afa-1 --apply
```

New imports create projections atomically with events. The background worker
also indexes a bounded batch of retained older evidence after successful syncs.

### Live CVE state and ERP remediation

Vulnerability inventory reads `wazuh-states-vulnerabilities-*`, separately from
`wazuh-alerts-4.x-*`. The alert-only reader does not automatically have permission
to read this index. See [Wazuh vulnerability state data](https://documentation.wazuh.com/current/user-manual/capabilities/vulnerability-detection/how-it-works.html).

For the existing dedicated SL SIEM reader, preview the narrow permission update:

```powershell
.\.venv\Scripts\python.exe backend\manage.py enable_siem_vulnerabilities --tenant-code afa-1
# Run interactively; enter SSH/sudo passwords only at the terminal prompts.
.\.venv\Scripts\python.exe backend\manage.py enable_siem_vulnerabilities --tenant-code afa-1 --ssh siem@siem.afa.go.ke --apply
```

This verifies a single dedicated generated SL SIEM role, rejects shared roles,
backend roles and global role mappings, adds only state-index `read` access, and
verifies a state search before enabling collection. Existing usernames/passwords
are preserved. Verification failures restore the original role when safe; an
administrator's concurrent edits are preserved for review. It does not change
`own_index` or other global mappings. An Indexer administrator can instead grant
the same restricted state-index read access through Wazuh administration.
For a new blank connection profile, `setup_siem_wazuh --include-vulnerabilities`
includes this read scope when creating its new reader. It still refuses to
overwrite existing saved credentials.

Under **Vulnerabilities**, enable collection and optionally enter an agent ID to
read its snapshot. Automatic collection requires the standard SIEM worker and
automatic sync to be enabled. One endpoint is read per eligible alert cycle;
successful endpoints wait at least one hour before another scheduled snapshot.
Large inventories therefore take longer to cover. The UI shows endpoints
collected and the latest successful snapshot; this cadence is separate from
15-second alert polling. A vulnerability read failure triggers a five-minute
cooldown without stopping alert ingestion.

Each endpoint snapshot now uses [OpenSearch PIT pagination](https://docs.opensearch.org/2.19/search-plugins/searching-data/point-in-time/).
The connector creates one point-in-time view of the approved state index and reads
500 findings per page with one second between page requests. Requests are serial;
there is no per-page retry burst. The saved read-only AFA role already supports
scoped PIT create/search/delete, so no account or global role mapping changes are
required. It never lists or deletes other clients' snapshots.

The full snapshot is bounded to 20,000 findings, 32 MiB of decoded/serialized page
data and a 120-second read budget; each response also retains the existing 8 MiB
limit and each query has a 10-second server timeout. The read budget is checked
before and after each request; an in-flight request and cleanup can extend it by
their network timeouts. Large snapshots can delay the next background alert poll.
PITs have a rolling 60-second keep-alive and are released in `finally`, including
on errors and interruption; if cleanup cannot reach the Indexer, they expire.

Pagination uses indexed CVE/package keyword fields and the index name, avoiding
document-ID fielddata or the newer `_shard_doc` sort unsupported by older Indexers.
Every page must report the same exact total, contain only the requested endpoint
and approved indexes, and introduce unique document identities. Missing records,
duplicate rows, ambiguous boundary keys, partial shards, expiry, timeouts and
budget overruns reject the entire read. No ERP findings are saved until all pages
have passed these checks; existing notes, owners and source status are preserved
on failure. The connector does not silently truncate. A complete snapshot can mark previously
open findings **no longer reported** for that endpoint/source. That status alone
does not prove patch installation.

Findings retain CVE/package identity, package version, CVSS, source timestamps,
description, evaluation flag and source reference. ERP remediation adds an owner
from active organization members, a due date, stage and append-only notes. Closing
requires the source finding to be resolved. Risk acceptance records an analyst
decision while retaining the source status. A closed finding reported again by
Wazuh reopens for review, preserving its owner and history. Source refreshes do
not overwrite analyst notes or ownership.

Relevant APIs are `analysis/fim/`, `analysis/sca/`, `analysis/mitre/`,
`analysis/events/<uuid>/`, `connection/vulnerabilities/`,
`vulnerabilities/<uuid>/`, and `vulnerabilities/assignees/` under `/api/siem/`.
Live collection needs `view_vulnerabilityfinding` and `sync_wazuh`; configuration
also needs `configure_wazuh`. Remediation changes need `change_vulnerabilityfinding`.

### Remaining deployment acceptance

The code now provides bounded backfill, durable incremental checkpoints,
overlap for late arrivals, retry/backoff, status monitoring, cancellation and
an explicit opt-in retention command. These capabilities still need acceptance
tests against the installed AFA Wazuh/Indexer versions and deployment topology.
The supplied 4.14.2 / OpenSearch 2.19.4 versions are references, not versions
detected by this implementation. Confirm the actual index schema, source-side
roles, certificate chain, endpoint identity, pagination behavior, sustained
load, database failover and restore procedures before production scheduling.

Vulnerability feeds beyond the snapshot budgets, external threat-feed connectors, automated remote deployment and endpoint-response execution remain separate integration work. AI is disabled. Complete SCA snapshots, local behavior comparisons, indicator matching, human response playbooks and scheduled evidence reports are implemented. Keep full source evidence in the approved Indexer and
application workflow records in PostgreSQL. Hybrid statistics must keep their
source namespaces distinct.


### Complete current SCA assessments

`enable_siem_sca` verifies the existing dedicated Manager identity, its independently
assigned inventory role and allow-list RBAC. It links a separate policy granting
only `sca:read` on the same agent resources. Existing inventory policies, user
credentials and global settings are preserved. Unexpected or shared roles are
refused. On verification failure only newly created policy/link resources are
rolled back, with concurrent edits preserved. Run from the ERP directory:

```powershell
.\.venv\Scripts\python.exe backend\manage.py enable_siem_sca --tenant-code afa-1 --ssh siem@siem.afa.go.ke --apply
.\.venv\Scripts\python.exe backend\manage.py sync_siem_sca --tenant-code afa-1 --agent-id 001
```

Passwords belong only at SSH/sudo prompts. Existing authorized Docker access is
used when available. No endpoint scan or command is started. The collector reads
completed Manager policy results and checks with 500-row pages and one-second
pacing. Per-endpoint limits are 20 policies, 10,000 checks, 32 MiB aggregate JSON,
8 MiB per response and a 60-second read budget. It verifies complete counts,
unique check identities, result totals and the same source scan/hash before and
after collection. Changing or partial scans preserve the previous ERP snapshot.
Successful endpoints are due again after one hour; failed ones back off 15 minutes.

Current policies and failed-check guidance appear in Configuration assessment and
Compliance assessment. Assessment alert history remains a separate tab. Scores
are source policy results, not organization compliance certification.

The single ingestion worker prioritizes alert freshness: expensive state feeds
wait while the alert checkpoint is more than 45 seconds behind. At most one due
SCA or vulnerability endpoint snapshot runs after a near-current alert batch;
the oldest feed deadline chooses which runs next. Reads remain serialized. This
keeps state collection from continually widening the alert backlog, while source
coverage and timestamps show the actual refresh progress. An hourly target is not
a guaranteed refresh SLA for a large or slow deployment. Reports read local data
and add no requests to Wazuh.

API routes: `sca/policies/`, `sca/policies/<uuid>/checks/`, and `connection/sca/`.
View requires `view_scapolicy`; manual collection also needs `sync_wazuh`, and
configuration requires `configure_wazuh`. The report template checks the same
underlying source permission.
