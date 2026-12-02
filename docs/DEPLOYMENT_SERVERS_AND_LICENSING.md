# Server deployment licensing and updates

The licence verifier works independently of Linux, Windows, a VM or Docker. It checks a signed certificate against the installation's persistent deployment UUID, product profile, module selection and expiry. It does not bind the certificate to the server's public/private IP address or VM hardware. Enforcement must be enabled and the matching certificate installed; an old application does not gain this capability merely because the SaaS authority was upgraded.

This guide maps the three reported servers to the current implementation. The actual QA address and SSH connection details belong in the private operator handoff, outside shared product packages. No authenticated preflight or remote installation has occurred. The final TLS names and Metrix branch/version still need confirmation. Keep passwords out of this document.

## The three servers

| Server | Responsibility | Licence and update arrangement |
| --- | --- | --- |
| SL ERP multi tenant SaaS | Maintained ERP, tenant administration, product catalogue, release publication and licence authority | Keep the authority signing key here. Tenant subscriptions/module access and standalone deployment certificates are separate controls. Deploy changes to the SaaS application through its normal reviewed deployment process. |
| Metrix Weighbridge on premises Linux VM | Existing client installation with its existing database | A client installation, never a second signing authority. It can join the product update flow after its source, installed version, profile, licence enforcement and upgrade path are verified. Weighbridge-only packaging is not yet enabled. |
| KSB QA private IP Linux VM | Separate EDRMS plus ONLYOFFICE evaluation installation | Fresh EDRMS product, dedicated PostgreSQL database/volumes, its own deployment UUID and entitlement. Updates are checked from the SaaS authority; the client admin approves a verified download and the operator installs it. |

Do not turn on a single client's installation-wide certificate gate across a multi tenant SaaS authority. Hosted tenant access continues to use the tenant subscription/module controls. Setting an annual expiry in a tenant record alone is not evidence that every legacy endpoint enforces it; audit a specific deployment before promising that boundary.

QA and production installations need different deployment UUIDs and separately issued entitlements, even for the same customer. Move an existing installation to a replacement VM by preserving its UUID, certificate, configuration, database and storage. A VM clone used as another independent installation needs a new identity and entitlement; there is no machine fingerprint or clone detection in the current certificate verifier. Keep time synchronized on all servers.

## Private IP access and outbound updates

KSB QA can remain private. Its server needs outbound HTTPS access to the configured SaaS authority for licence refresh and update checks; the SaaS authority does not need an inbound route to QA. Administrators reach QA from the LAN or VPN. A VPN/private route to the authority also works if its HTTPS origin and certificate are trusted by the client containers.

The browser must reach both the EDRMS and Office HTTPS origins. EDRMS must reach Office for health checks and saved-file retrieval; Office must reach EDRMS for source downloads and save callbacks. DNS and routes must work inside the containers as well as on staff computers. `localhost` inside a container means that container, not the VM or another service.

Use internal DNS names with valid TLS, or a certificate with the actual private IP in its SAN if using an IP URL. An internal CA must be trusted by staff browsers, the backend's Office connection and the document server's callback connection. Mount the backend's CA file and configure `RECORDS_ONLYOFFICE_CA_CERT` where needed. ONLYOFFICE supports extra CA certificates through `NODE_EXTRA_CA_CERTS`; mounting/trusting these certificates is an operator task. Licence/update requests use Requests certificate verification; an internal authority CA can be supplied through a mounted `REQUESTS_CA_BUNDLE`. Never turn off TLS verification.

No outbound authority connectivity means no automatic update discovery. Use an offline annual certificate with manual delivery, and transfer new packages manually through the approved channel. Offline revocation cannot reach a disconnected installation immediately. Online certificates use a bounded lease with grace, capped by annual expiry; a prolonged outage past that deadline blocks licensed application APIs rather than extending the licence.

## KSB QA Docker services

The EDRMS product includes PostgreSQL, Redis, backend/API, frontend, Celery worker and scheduler. Add the optional ONLYOFFICE document server for seven application services. Shared Platform Core stays in the EDRMS package; other ERP business apps are excluded. A host HTTPS reverse proxy, or the site's existing ingress, supplies TLS in front of the HTTP application listeners. A containerized ingress would be an additional service.

PostgreSQL is a dedicated application database in the supplied stack, with a persistent volume and no published database port. Do not reuse the SL ERP or Metrix production database. If QA must use an already managed PostgreSQL service instead, configure that separately before installation; the supplied Compose file starts its own database. ONLYOFFICE manages its own internal state according to its selected image/edition; do not point it at the EDRMS database by assumption.

1. On the SaaS authority generate a new **EDRMS** release from a reviewed source snapshot. Use a product/version recorded in Releases, and issue the KSB QA installation's annual entitlement. Download the verified ZIP. Existing unversioned installations need a one-time manual upgrade before online discovery is available. See [installation](PRODUCT_INSTALLATION.md) and [updates](PRODUCT_UPDATES.md).
2. Transfer only the selected product package to a new private directory on the QA VM. Keep this installation separate from other applications and databases. Install Docker Engine and the Compose plugin using the site's Linux administration process. Record CPU architecture and available memory/disk before selecting the Office image.
3. For a NEW installation, create its private configuration without exposing credentials:

```bash
umask 077
cp .env.example .env
chmod 600 .env
```

Set the existing values rather than appending duplicate keys. Use the UUID from the QA entitlement, a strong application secret and database password. Configure these client settings:

```dotenv
SL_PRODUCT_PROFILE=edrms
SL_PRODUCT_AUTHORITY_ENABLED=false
SL_PRODUCT_LICENSE_REQUIRED=true
SL_DEPLOYMENT_ID=<QA installation UUID issued by the SaaS administrator>
SL_LICENSE_KEY=<QA annual client key>
SL_LICENSE_PUBLIC_KEY=<trusted authority public key>
SL_LICENSE_AUTHORITY_URL=https://<reachable SaaS authority hostname>
SL_LICENSE_CERTIFICATE_FILE=/app/backend/private_config/product.license
SL_LICENSE_AUTO_REFRESH=true
SL_PRODUCT_UPDATE_CHECKS=true
DEBUG=false
HTTP_PORT=127.0.0.1:8088
ALLOWED_HOSTS=<EDRMS internal hostname>,localhost,127.0.0.1
CSRF_TRUSTED_ORIGINS=https://<EDRMS internal hostname>
ERP_FRONTEND_URL=https://<EDRMS internal hostname>
RECORDS_PUBLIC_URL=https://<EDRMS internal hostname>
```

Do not copy `SL_LICENSE_SIGNING_KEY` or its private file to any client. Offline clients use the corresponding offline policy and manual certificate import.

4. Merge the example Office settings from `deployment/products/onlyoffice.env.example`. Select an approved, tested image tag or digest for the appropriate Office edition, not `latest`. Generate a separate JWT secret of at least 32 characters and set it as `RECORDS_ONLYOFFICE_JWT_SECRET`; the overlay supplies that same value to ONLYOFFICE. Both Office URL and callback origin must be real HTTPS origins. The overlay publishes Office's HTTP listener only on loopback by default; the VM's TLS reverse proxy forwards the Office hostname to `127.0.0.1:8090` and the EDRMS hostname to `127.0.0.1:8088`, preserving host/protocol and WebSocket upgrades.
5. From the product root, use one stable project name on every command:

```bash
docker compose --project-name ksb-edrms-qa --env-file .env -f deployment/products/compose.yml -f deployment/products/compose.onlyoffice.yml config --quiet
docker compose --project-name ksb-edrms-qa --env-file .env -f deployment/products/compose.yml -f deployment/products/compose.onlyoffice.yml up -d --build
docker compose --project-name ksb-edrms-qa --env-file .env -f deployment/products/compose.yml -f deployment/products/compose.onlyoffice.yml exec backend python backend/manage.py refresh_product_license
docker compose --project-name ksb-edrms-qa --env-file .env -f deployment/products/compose.yml -f deployment/products/compose.onlyoffice.yml exec backend python backend/manage.py bootstrap_product --organization-code ksb-qa --organization-name "KSB QA" --admin-username ksb.qa.admin --admin-email <real-admin-email>
```

The bootstrap command is only for a fresh installation and prompts privately for its password. Do not run it again during an upgrade. TLS, DNS and routing must be established before expecting Office and online activation to work. Do not run unredacted `docker compose config` into shared logs: it expands private environment values. If an older package lacks the optional Office overlay, use the files from the trusted maintained deployment kit or generate a newer package; the old immutable ZIP is not changed retrospectively.

6. Confirm health, login, existing module permissions, capture/download, search and a real Office save that creates a new EDRMS document version. Check **System updates** for the embedded installed version. Keep worker and scheduler running for hourly discovery and certificate refresh. Test a backup/restore and container recreation before treating QA as ready.

The existing local `docker-compose.onlyoffice-local.yml` is a Windows development setup bound to loopback and local certificate files. Do not deploy it unchanged to this shared Linux VM.

## Metrix onboarding and future updates

Metrix was confirmed to be on another branch of the same repository. Identify its exact branch/revision, database migration family and enabled modules. Merge the reviewed shared licensing/update changes into an isolated checkout of that branch, resolving any migration-name conflicts and client-specific adaptations before testing. Keep its ERP migration family and test an upgrade on a restored copy of its database. Full ERP packaging exists, but a supported upgrade from that particular installed revision has not been verified by the EDRMS checks. Do not set its profile to `edrms` or apply a standalone fresh-install baseline over its live database.

Create a separate Metrix product/entitlement and versioned release lineage after that verification. Keep its existing deployment identity or introduce one during the reviewed one-time onboarding. Install the current licensing/update code with enforcement enabled and the recorded release identity, then test renewal, expiry, update discovery, backup and the weighbridge workflows, including device/network connections. If the source is a different application, port/integrate the licensing and signed update client there; configuring a URL does not add these features to an unrelated program.

A Weighbridge-only product currently resolves to Core, Sales and Weighbridge, but no isolated Weighbridge profile/migration baseline has passed packaging acceptance. The product composer correctly blocks that selection from release. An EDRMS ZIP cannot update Metrix, and a full ERP ZIP must not update an EDRMS database. Updates match the product, profile and exact included module set.

## Keeping application and Office versions current

Maintain common application changes in the main repository. Prepare a new clean snapshot, generate each affected product's release and publish it after product-specific upgrade testing. Publish an EDRMS release to the EDRMS clients and a compatible Metrix release to the Metrix clients. Client admins approve downloads; operators install them during an approved maintenance window. The SaaS authority itself follows its normal deployment process.

The annual EDRMS/ERP entitlement does not issue an ONLYOFFICE vendor licence or upgrade its image. Office edition/licensing and container updates are separate. Because private `.env` is preserved, its pinned `ONLYOFFICE_IMAGE` is not silently replaced by an application update. Test and select a new Office image explicitly, then pull/recreate the Office service during maintenance. The generic EDRMS package updater does not upgrade PostgreSQL across major versions either.

Before an application backup/upgrade, close active Office editors, wait for final saves and verify the resulting document versions. The current backup helper covers the EDRMS PostgreSQL database, records, media, licence/configuration storage and application rollback images. It does not back up ONLYOFFICE's own volumes or TLS proxy configuration. Back those up separately according to the selected Office edition and infrastructure restore procedure. Keep the same Compose project name and private configuration so all persistent volumes remain associated with this installation.

## Deployment information still needed

Record the three server names/IPs, Linux versions/CPU architectures, existing SSH profiles, EDRMS/Office HTTPS names and CA, QA outbound HTTPS access, ingress configuration, available resources and the Metrix repository/revision. Supply no passwords, private keys or signing secrets in documentation or chat. Those details determine the final host-specific configuration and whether remote installation can proceed.

ONLYOFFICE deployment parameters, supported volume paths, JWT, private-IP access and TLS guidance are documented in the [official Docker installation guide](https://helpcenter.onlyoffice.com/docs/installation/community/docker/installing/install) and [official Docker repository](https://github.com/ONLYOFFICE/Docker-DocumentServer). They are separate from this application's entitlement implementation.
