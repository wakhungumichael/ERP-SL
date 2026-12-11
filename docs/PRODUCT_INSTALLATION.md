# Installing a standalone product

The exported directory contains only the selected application source and shared platform code. `PRODUCT.json` identifies the product, its migration family and the SHA256 inventory of its files. The original repository, Git history, environment files, documents and databases are not included. Treat this as a fresh installation, not a tool for converting an existing ERP database.

## SaaS administration from the UI

For the everyday administrator procedure, read the [SaaS product and annual licensing user manual](SAAS_PRODUCT_USER_MANUAL.docx). It explains the screens, dependencies, licence generation, client handoff, renewals and common problems. The sections below cover technical installation and operation.

Platform superusers have a **Products & Distribution** page at `/platform/products`. Tenant administrators cannot use its APIs. It has three lists:

- **Products:** choose modules, inspect the automatically included dependencies, and configure annual licence defaults. Core is always included. Manual issuance and renewal are the defaults. Automatic issuance runs after a successful package build. Automatic renewal grants another year without checking payment; enable it only for clients entitled to that arrangement.
- **Releases:** queue a named version for a client organization and deployment UUID, follow its status, download its verified ZIP, and issue a licence manually. A release snapshots its modules, policy and Git revision. UI-generated ZIPs also record the product code, version, release UUID and source revision in `PRODUCT.json`. Failed builds have no downloadable release. Updating a product definition affects future releases, not existing licences.
- **Annual licences:** download an activation certificate, extend a licence by one calendar year, change manual/automatic renewal, or revoke it. Renewals are audited and retrying the same renewal operation does not extend it twice. Rebuilding a package for an already licensed deployment does not renew or reactivate its licence.

**Current boundary:** EDRMS (`platform-core` + `records`) and SL SIEM (`platform-core` + `siem`) are verified standalone products. A selection matching the full suite uses the ERP profile. Other combinations can be configured and saved, but generation is blocked until developers provide their isolated migrations, remove unwanted dependencies and pass packaging acceptance. Selecting checkboxes does not remove coupling from application code. See [module packaging](MODULE_PRODUCT_PACKAGING.md) for that work. This feature does not claim that every arbitrary combination is currently shippable.

### Generate the KSB EDRMS package

On a completed release, **Issue licence** creates the annual entitlement for that client installation. Success opens **Annual licences** with its status, expiry and an **Open activation settings** shortcut. Releases that already have a matching entitlement show **View licence**, which reads the existing licence without changing its term. Automatic issuance creates this entitlement after the build, so those releases normally show **View licence**. Repeating issuance does not extend or reactivate a licence; use **Renew one year** for an authorized extension.

The **Modules ready** label beside `KSB EDRMS / edrms / platform-core, records` means that this module selection supports packaging. **Configure** edits that product's modules and licence policy. Select **Generate package** on that product's row to open the form with the product already selected, or use the button at the top of the page. Search the product and client organization lists, enter a new version such as `1.0.0`, and enter its deployment UUID. **New UUID** creates an identifier for a new installation; reuse the existing identifier for updates. After a successful submission, the page opens **Releases** so you can follow the build and download its ZIP when it succeeds. Issue its annual licence separately, or enable automatic issuance in the product configuration before queuing the release.

**Generate package** opens the form even when the build host needs setup. The form lists the missing requirements and provides setup instructions. **Queue verified build** becomes available when the host meets those requirements and the product, active client, version and UUID are valid. Select **Refresh requirements** after host setup; your form entries stay in place. A signing key is required to queue a product with automatic licence issuance; manual issuance products can be packaged before signing is configured. A ready module selection does not start the worker or configure licence signing. Do not bypass the clean-source requirement to ship an unreviewed release.

The ZIP contains the selected source code, Dockerfiles and a Compose deployment. The receiving host builds its own container images from that code; the ZIP is not a set of prebuilt images. PostgreSQL, Redis, the backend API, frontend, Celery worker and scheduler run as separate containers. The export excludes other business application directories, the master Git history, live databases, uploaded records and private environment settings. Shared Core code is still included.

A developer can also create and verify a source package from the current working tree using the **Export** command below. This does not create a release entry or issue a licence in the SaaS UI. Use the clean, committed release-worker workflow for client releases with recorded source provenance.

### One-time setup on the private SaaS build host

1. Review and commit the maintained source. Use a dedicated, clean checkout of the revision you want to distribute, with the tested Python and frontend dependencies installed. Set `SL_PRODUCT_BUILD_ROOT` to that checkout when it differs from the running web workspace. The web process and release worker share this configuration and the SaaS database. A production web-only container without Git, Node and the source workspace is not a build host. Keep generated products under the ignored `output/products` directory. Do not commit `.env`, certificates, client databases or uploaded documents.
2. Apply the new **ERP** migrations using your usual backup and deployment process: `python backend/manage.py migrate --noinput`. This creates the product catalogue, release queue, licence extensions and menu entry. Do not run an EDRMS migration family on the SaaS ERP database.
3. Generate a private Ed25519 signing key once, save it directly to the authority's protected environment/secret store, and retain it securely for renewals. One example for an interactive operator terminal is below; its output is secret. Do not paste it into source control or client configuration.

```powershell
.\.venv\Scripts\python.exe -c "import base64; from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey; from cryptography.hazmat.primitives.serialization import Encoding,PrivateFormat,NoEncryption; print(base64.urlsafe_b64encode(Ed25519PrivateKey.generate().private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption())).decode().rstrip('='))"
```

4. Configure the authority's private environment, then restart the API and worker:

```dotenv
SL_PRODUCT_PROFILE=erp
SL_PRODUCT_AUTHORITY_ENABLED=true
SL_PRODUCT_BUILDER_ENABLED=true
SL_LICENSE_SIGNING_KEY=<private signing key>
# Or leave SL_LICENSE_SIGNING_KEY empty and use a protected key file:
# SL_LICENSE_SIGNING_KEY_FILE=C:/private/authority-signing.key
# Optional separate immutable source checkout:
# SL_PRODUCT_BUILD_ROOT=C:/private/release-source
# When using a separate checkout, point to the installed build Python:
# PRODUCT_PYTHON=C:/private/maintained-workspace/.venv/Scripts/python.exe
```

5. Start a supervised background process on the private build host:

```powershell
.\.venv\Scripts\python.exe backend/manage.py product_release_worker
```

It polls the database for queued builds and due automatic annual renewals. It calls the existing package verifier outside the HTTP request, with a limited environment that excludes SaaS database credentials and signing secrets. Source must be clean and match the requested revision before and after the build. Keep this source checkout immutable while builds run. There is no automatic worker heartbeat or crash recovery: a process killed while building leaves that release in `building`; investigate its private operator log and use a new version after recovery. Do not run multiple releases from different revisions against one mutable checkout.

For a local Windows build host, `scripts/run-product-release-worker.ps1` supervises one hidden worker per workspace and restarts it if it exits. Its current stdout/stderr and supervisor log are under `output/product-build-logs`. It can be launched at user logon using a per-user Startup entry, or a hidden Task Scheduler action. It reads the same private `backend/.env`; no signing secret belongs in startup arguments. The per-user option requires that account to remain logged on. Use a service manager on an unattended production host.

To preserve a development workspace with uncommitted changes, prepare a separate committed source snapshot after reviewing the changes you intend to release:

```powershell
.\.venv\Scripts\python.exe scripts/prepare-product-build-source.py --output output/release-sources/release-1
```

This commits copies in a new private repository, records a SHA256 source inventory, excludes ignored/private files, and links only the installed dependencies. It does not change the development repository's index or commits. Set `SL_PRODUCT_BUILD_ROOT` to the printed directory and `PRODUCT_PYTHON` to the maintained virtual environment's Python executable. Keep the snapshot unchanged; use a new name to prepare a later revision. Verified archives are copied to the authority's private artifact store for authenticated download. Development edits do not change an already queued snapshot's source.

For a scheduler instead of a persistent worker, use `product_release_worker --once`. An authority handling only renewals can schedule `product_release_worker --renew-only --once` daily. The UI queues builds; enabling the environment flag alone does not start the worker. Keep the `output/product-build-logs` directory private. Do not expose `output/products` as a public static directory; the authenticated download API checks the stored archive hash.

### The form is filled but Queue verified build is disabled

Read **Before you can queue this build** immediately above the action buttons. It lists each remaining setup or field problem. A product's **Modules ready** label describes its module selection; the build host has separate requirements.

| Message | What to do |
| --- | --- |
| Build runner must be enabled | Set `SL_PRODUCT_BUILDER_ENABLED=true` in the private backend environment (`backend/.env` for the local source installation) or in the backend service configuration. Restart the API as well as the release worker. |
| Source must be committed in a clean checkout | Review and commit the intended source changes, then release from a dedicated clean checkout with all packaging source tracked. Starting the worker does not make a development checkout clean. |
| Configure the licence signing key | This product has automatic licence issuance enabled. Configure the authority's private signing key as described above and restart the API and worker. Alternatively, choose manual issuance in **Configure** if you intend to issue the licence later; a signing key will still be required to issue it. |
| Select an active client / enter a version / enter a deployment UUID | Select an organization from the list, enter a version such as `1.0.0`, and enter the existing deployment UUID or choose **New UUID** for a new installation. Typing search text alone does not select an organization. |

Setting an environment variable only in the worker terminal does not update an already running API. Both processes need the intended configuration. The API reports the setup status used by the form; **Refresh requirements** reloads that status without clearing the form. The worker must also be running to process a queued release. Refreshing valid cached requirements in the background does not temporarily disable the submit button; the server validates setup again on submission.

### Activate and control a client installation

1. In **Products**, configure the desired modules and licence policy. In **Generate package**, select the active client organization, version and deployment UUID. Generate a new UUID only for a new installation. Wait for `succeeded` and download its ZIP.
2. If automatic issuance is disabled, use **Issue licence** on the release. In **Annual licences**, use **Activation**. Download `client.license` and copy the shown deployment ID, public verification key and private client licence key to the client's environment. Replace the example authority origin with the real HTTPS SaaS origin. Transfer/pin the public verification key through your trusted deployment channel, separately from an untrusted certificate upload. The SaaS private signing key must never be copied to a client.
3. Set `SL_LICENSE_CERTIFICATE_FILE` to persistent private storage and install the certificate:

```text
python backend/manage.py refresh_product_license --certificate /private/path/client.license
```

4. For **online** validation, the included Celery beat schedule and worker automatically run `refresh_product_license` hourly when `SL_LICENSE_AUTO_REFRESH=true`, enforcement is enabled and the authority URL/client key are configured. Keep both services running and monitor task failures. A source installation without Celery must schedule `python backend/manage.py refresh_product_license` itself. The command contacts only the configured HTTPS authority origin, refuses redirects, verifies the signature, deployment, product profile, modules and expiry, then atomically replaces the certificate. A network outage keeps the existing lease's original deadline; it never silently extends access. A definite authority refusal invalidates the cached certificate immediately. The issued online lease lasts at most one day plus the configured grace days, capped by annual expiry. Revocation therefore reaches clients on their next successful authority check, or at the signed lease deadline if they do not refresh.
5. For **offline** validation, import the signed annual certificate manually and set `SL_LICENSE_AUTO_REFRESH=false` as shown in the activation settings. An annual renewal in SaaS must also be delivered to the client as a new certificate. A disconnected installation cannot receive immediate revocation; its existing signed certificate lasts until expiry. You can also run the refresh command when connectivity is available.

New exports require a valid licence by default and return HTTP 402 with `PRODUCT_LICENSE_REQUIRED` for protected API, admin and media requests when the certificate is missing, expired or mismatched. Management commands remain available for installation/recovery. Maintainer verification explicitly disables enforcement for its isolated test run. The maintained ERP workspace and older exports are not silently enrolled in licence enforcement. Preserve the same profile and complete module selection across a licensed deployment's upgrades; changing its product/modules requires a separate reviewed entitlement and database migration process.

The compose deployment includes a persistent `license_config` volume shared by the backend and worker. For a container installation, copy the certificate into the running backend and invoke `refresh_product_license` there. The supplied beat/worker stack handles subsequent online refresh. Alternatively use your deployment scheduler with `docker compose ... exec -T backend python backend/manage.py refresh_product_license`. The volume retains the installed certificate when containers are rebuilt. For a direct source installation, persist the configured certificate path yourself.

### Run the delivered source in containers

Install Docker Engine with the Compose plugin, or Docker Desktop using Linux containers. Extract the ZIP and open a terminal in the extracted directory containing `PRODUCT.json`. Copy `.env.example` to `.env` and fill in the installation settings described below. Copy the deployment UUID, public verification key, client licence key and validation settings from **Annual licences > Activation** into this private `.env`. The UUID must match the licence. Set `HTTP_PORT=8088` or another available host port, and configure the public origins for the actual deployment.

Use a stable Compose project name for this installation. Different client installations on the same host need different project names and host ports, so they do not share databases or private Records volumes. Reuse the same project name on every upgrade; changing it creates a different set of volumes.

```text
docker compose --project-name ksb-edrms --env-file .env -f deployment/products/compose.yml config --quiet
docker compose --project-name ksb-edrms --env-file .env -f deployment/products/compose.yml up -d --build
docker compose --project-name ksb-edrms --env-file .env -f deployment/products/compose.yml ps
docker compose --project-name ksb-edrms --env-file .env -f deployment/products/compose.yml logs --tail 100 backend
```

### Standalone SL SIEM beside an existing Wazuh host

The SIEM package is a separate Compose project with its own PostgreSQL, Redis and application volumes. Choose a unique project name such as `sl-siem-afa`; do not join, stop or modify the existing Wazuh Compose project. Set `SL_PRODUCT_PROFILE=siem`, a persistent `SL_DEPLOYMENT_ID`, strong application/database secrets, and the actual public HTTPS origins in `.env`. Set `HTTP_PORT=8080` only after confirming that port is available on the host. Install the matching SIEM activation settings and certificate supplied by your licence administrator; the UUID and product must match that licence.

Run the same Compose commands above with `--project-name sl-siem-afa` and `HTTP_PORT=8080`. Create the first AFA organization with `--organization-code afa-1 --organization-name "AFA"` and an administrator account of your choice. Keep the Wazuh Manager and Indexer APIs private. After the SIEM app is healthy, configure its backend connection to use a private route reachable from the SIEM backend container, verify TLS and the read-only credentials, then test with a small bounded import. Do not use `localhost` for Wazuh unless the APIs actually run inside the SIEM backend container; do not expose Wazuh API ports publicly. See [Wazuh integration](WAZUH_INTEGRATION.md).

Wait until the backend log shows that migrations and startup have completed. Save the downloaded activation certificate as `client.license` beside `.env`, then install it into persistent private storage:

```text
docker compose --project-name ksb-edrms --env-file .env -f deployment/products/compose.yml cp client.license backend:/tmp/client.license
docker compose --project-name ksb-edrms --env-file .env -f deployment/products/compose.yml exec -T backend python backend/manage.py refresh_product_license --certificate /tmp/client.license
docker compose --project-name ksb-edrms --env-file .env -f deployment/products/compose.yml exec -T backend rm /tmp/client.license
docker compose --project-name ksb-edrms --env-file .env -f deployment/products/compose.yml exec backend python backend/manage.py bootstrap_product --organization-code ksb --organization-name "KSB" --admin-username ksb.admin --admin-email admin@example.com
```

Replace the organization and administrator details with the client's details. The bootstrap command prompts privately for the administrator password. Sign in through the configured public address; the default local HTTP listener is `http://localhost:8088`. Public installations need an HTTPS reverse proxy. Before licence activation, protected requests return `PRODUCT_LICENSE_REQUIRED`; this does not mean the containers failed to start.

The database, records, media, static assets and installed certificate use named volumes. Back them up before upgrades, preserve the private `.env`, and retain the same project name and deployment UUID. Do not use `docker compose down --volumes` on an installation you need to keep. Office editing additionally needs the separate document service described below.

Annual licences control access in the supplied application. A customer receiving editable source can modify its enforcement code. This is not tamper-proof DRM. Seat/device values in signed certificates are descriptive claims; this workflow does not add a new concurrent-user or device-registration limiter. Automatic paid renewals and payment-provider callbacks are not connected to this licence workflow.

## Continue developing and releasing updates

Use the [product release and update procedure](PRODUCT_UPDATES.md) for publishing versions, automatic client checks, administrator approval, staging, cold backups, installation and rollback. Update checks do not execute deployment commands. Release `5` needs one manual upgrade to gain the new update-checking screen.

Maintain EDRMS and shared Core in this main repository. Never develop fixes only in a generated client package. Add schema changes to both the ERP migration history and the EDRMS migration family, without rewriting migrations already deployed to clients. Test both profiles, review and commit changes, then queue a new version from the UI on the clean build checkout. Keep the client's deployment UUID, certificate storage, application secrets, database and private documents during upgrades. Releasing application code and extending an annual licence are separate actions.

## Export

From the maintained source workspace, create the SIEM package with:

```powershell
node scripts/package-product.mjs --profile siem --output output/products/sl-siem-1
```

The `siem` profile contains exactly `platform-core` and `siem`. The command exports the selected source, verifies its inventory, runs Django checks and fresh migrations, runs the SIEM contract and integration tests, type checks the exported UI and builds it with an application source boundary check. It creates the ZIP only after verification succeeds. It uses the maintainer workspace dependencies for build verification; the exported application source is resolved from the export. `PRODUCT_PYTHON` can override the maintainer Python interpreter.

For EDRMS, use `--profile edrms` and a distinct output directory. For separate SIEM steps, use `node scripts/export-product.mjs --profile siem --output output/products/sl-siem-1`, then `node scripts/verify-product.mjs output/products/sl-siem-1`. These steps leave an unpacked source directory. The packaging command also creates `output/products/sl-siem-1.zip` from the verified inventory.

The destination must be a new directory under `output/products`. Existing releases are never overwritten. The separate exporter supports `--dry-run` to validate source selection without writing files. Use a clean, reviewed source revision for client releases. This local command does not create a release entry or issue a licence. The `erp` profile retains the complete suite and its existing migration family.

## Configure a new installation

1. Transfer the exported directory to the new installation. Do not transfer the master repository or an ERP database. Use a separate hostname and database.
2. Copy `.env.example` to `.env`. Set a strong `SECRET_KEY` and `POSTGRES_PASSWORD`. Generate a persistent deployment UUID with `python -c "import uuid; print(uuid.uuid4())"` and set `SL_DEPLOYMENT_ID`. Keep it unchanged for this installation, including backups and upgrades. A separately installed product needs its own UUID.
3. Set the real public HTTPS origins in `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `ERP_FRONTEND_URL` and `RECORDS_PUBLIC_URL`. Keep `DEBUG=false` outside development. Configure an HTTPS reverse proxy in front of the included HTTP listener.
4. From the export root, run `docker compose --env-file .env -f deployment/products/compose.yml up -d --build`. This starts PostgreSQL, Redis, the API, frontend and document workers. The API applies the selected product migration family. It rejects known foreign ERP migration history before applying a standalone baseline.
5. Create the first organization interactively. Its password is entered privately and is not written in the command or logs:

```text
docker compose --env-file .env -f deployment/products/compose.yml exec backend python backend/manage.py bootstrap_product --organization-code client --organization-name "Client organization" --admin-username client.admin --admin-email admin@example.com
```

The bootstrap command creates a new organization, branch, administrator, module activations and starter Records roles and metadata. It refuses to reuse an existing organization or reassign an existing username. Do not leave a bootstrap password in a persistent service environment.

### EDRMS QA accounts and installation superuser

An initial installation has only the administrator you supplied to `bootstrap_product`; named QA users are optional. On an existing standalone EDRMS installation, `provision_records_access` creates the nine responsibility accounts from `seed_records_roles` and a local `slabs` installation superuser. It preserves existing accounts, passwords and edited role permissions. It refuses to promote a conflicting username and respects the organization's user allowance. It does not create a SaaS owner organization, commercial plans or Finance users.

From the exported source, using the same private configuration and Compose project as the running installation:

```text
docker compose --project-name YOUR_PROJECT --env-file .env -f deployment/products/compose.yml run --rm --no-deps -T --interactive=false -v /private/edrms-access:/run/provision --entrypoint python backend backend/manage.py provision_records_access --tenant CLIENT_CODE --owner EXISTING_ADMIN --username-prefix client --superuser-username slabs --credentials-file /run/provision/initial-accounts.json --remove-legacy-roles
```

Create `/private/edrms-access` as an operator-only directory first (mode 700 on Linux). Use the site's complete Compose overlays when applicable. Select `--branch-id` if the organization has multiple active branches. The generated users are `client_reader`, `client_author`, `client_registry`, `client_approver`, `client_records`, `client_disposition`, `client_legal`, `client_config` and `client_auditor`, plus `slabs`. Each new account has its own generated password, recorded only in the private credentials file. Read that file in your own SSH terminal; do not paste it into chat, logs or shared documents. Change initial passwords through Profile and replace placeholder email addresses before normal use. The existing administrator password is preserved and is not copied into the new file.

`--remove-legacy-roles` removes unused global Finance and Operator groups from this standalone database. If a group has user, workflow or membership references, the command refuses and rolls back rather than discarding assignments. Organization Admin and EDRMS roles are retained. This command refuses the full ERP profile, where Finance may be required. The Invite User role list uses actual API roles instead of inventing Finance/Operator choices when those roles are absent. For a version-6 installation, obtain this command through a verified newer release or the reviewed operator provisioning kit; immutable old packages are not rewritten.

## Local source installation

Create a Python virtual environment and install `backend/requirements.txt`. Load the environment settings into your shell or into a private `backend/.env`. For a local evaluation, use a new SQLite `DATABASE_URL`, `DEBUG=true`, allowed loopback hosts and the correct frontend origin. Run `python backend/manage.py check`, then `python backend/manage.py migrate --noinput`, and the bootstrap command above without the Docker prefix. Run Django on the configured API port.

Install the frontend workspace dependencies with `pnpm install --frozen-lockfile`, then run `pnpm --filter @workspace/erp-ui run build` or the UI development command. The export keeps the shared package layout and a trimmed API client. Its selected page imports and dependency closure are generated from the maintained source.

## Optional document services

The optional `deployment/products/compose.onlyoffice.yml` adds a document server to the product stack. Configure the real TLS names, image and shared JWT secret before using it. See the [three-server deployment guide](DEPLOYMENT_SERVERS_AND_LICENSING.md) for Linux VM, private-IP, licensing and update instructions.

Embedded Office previews and editing require a separately deployed ONLYOFFICE document server. Configure `RECORDS_ONLYOFFICE_URL`, a shared `RECORDS_ONLYOFFICE_JWT_SECRET`, the public ERP origin and a callback origin reachable by the document server. Use trusted HTTPS and test a real new-version save. Microsoft 365 and scanner services retain their separate operator and per-user setup. OCR depends on the configured inspection and extraction tools; a running worker is not proof that every document was indexed successfully.

## Acceptance and upgrades

Check login, organization isolation, role assignment, document capture, download, indexing, workflow routing, Office save, backup and restore in the exported installation. Excluded APIs should return 404 and excluded pages should not be shipped. Validate HTTPS and each external service separately on the deployment host.

Apply future releases built from the same product profile and migration family. Back up the database, private Records storage, application configuration and deployment identity before upgrading. Never point a full ERP release at the standalone database, or switch a standalone installation to the ERP migration family, without a separate reviewed migration procedure.

The shared core currently retains legacy platform finance utilities and compatibility adapters. Dedicated excluded business application directories and their frontend pages are removed. Profile extraction is not a rewrite of every historic shared helper.
