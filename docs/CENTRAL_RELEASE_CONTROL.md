# Central release control and existing installations

The deployed SL ERP SaaS application is the intended central authority for product definitions, annual licences, release publication and client update discovery. Clients receive matching verified packages from that authority, not directly from a developer's working tree or Git branch. The authority code, migrations, signing key and operational settings must first be deployed to the real SaaS server. Configuring the local development authority does not deploy those changes to Linux production.

```mermaid
flowchart LR
  Source[Reviewed source and product profiles] --> Builder[Private build runner]
  Builder --> Authority[Deployed SL ERP licence and release authority]
  Authority --> EDRMS[Licensed EDRMS clients pull matching releases]
  Authority --> Metrix[Onboarded Metrix clients pull matching releases]
  EDRMS --> Approval[Client admin approval and local installer]
  Metrix --> Approval
```

## One administration point

Products and Distribution controls definitions, verified builds, publication/withdrawal, annual licence issuance, renewal policy and revocation. The annual licence listing also shows the installation's last reported version and successful update-check time once its client has the reporting code. A stale check is not proof that a server is down: an expired licence, disconnected network or stopped scheduler can also cause it. Manual/offline clients do not provide continuous reporting.

Client administrators open **Organization Settings → Governance and maintenance → System updates**, review the release notes and choose **Approve and install update**. A separately provisioned local Linux Docker agent verifies the signed approval and archive, retains rollback images, builds while the current version runs, drains editors/jobs, makes a cold backup, applies migrations and verifies health. It gates new writes during maintenance and resumes background workers after verification. See [the update operator guide](PRODUCT_UPDATES.md) for setup and recovery limits. The SaaS authority publishes releases; it does not reach into a client host to run Docker. Neither the SaaS API nor the client web process has a Docker socket. Download/operator installation remains available for unsupported or offline hosts.

Publication currently offers a release to all compatible licensed installations of that product; per-client rollout rings are not implemented. Test a candidate privately in QA before publishing it to the remaining installations. Installation remains a client-admin decision.

The SaaS authority itself follows its normal production deployment process. Applying one customer's standalone package does not update the authority. Hosted tenant subscriptions/module access and standalone installation certificates remain separate controls.

## The private build runner

Build work stays outside HTTP requests. The current implementation requires the API and worker to use the same configuration/database and access the same reviewed source revision and private artifact location. A web-only container without access to the source cannot independently inspect the build checkout. A runner on another host therefore requires explicitly provisioned source access and private artifact delivery/shared storage; arbitrary separate-host operation is not automatic. Never expose the signing private key or customer Docker sockets to client installations.

Preserve the authority's signing key and existing licence/release records when moving it. A fresh authority database will not recognize keys and release IDs created only in a developer's local database. Reconcile products, tenant mappings, entitlements, release identity/artifacts and annual expiry through a reviewed data migration before redirecting any already licensed client to the new authority. Do not transfer a full ERP database into a standalone EDRMS installation or silently restart annual terms.

### Docker authority runner

The optional `deployment/docker/compose.product-authority.yml` overlay adds a private release worker to the full ERP Docker stack. Build the matching backend image first, then the builder image. The builder extends that backend with Node, pnpm and Git; it receives no Docker socket. Create a full, clean Git clone at the reviewed revision for `SL_AUTHORITY_SOURCE`. A worktree whose `.git` file points outside the mount will not work inside the containers.

Copy `deployment/docker/authority.env.example` to a private operator location and set its absolute paths. Place the existing signing key at `SL_AUTHORITY_PRIVATE_DIR/authority-signing-v1.key` with restricted permissions. The API mounts source, key and artifacts read-only; only the release worker writes build output and artifacts. Keep this overlay and the private key off client installations. Take backups of the authority database, artifact store and signing key together.

Use the same project name and both environment files for every authority command:

```bash
docker compose --project-name sl-erp \
  --env-file .env.production --env-file /private/path/authority.env \
  -f docker-compose.production.yml -f deployment/docker/compose.product-authority.yml \
  build backend
# Then build product-release-worker, using the newly built backend image.
```

Before starting the worker, install the reviewed checkout's frontend dependencies with a one-off builder container (`pnpm install --frozen-lockfile` in `/product-source`), run an isolated product package verification, and verify `builder_ready()` from the API container. Do not queue jobs until the source, dependencies, signing key, migrations and shared artifact paths all pass. Use the existing maintenance/backup procedure for the application switch; the overlay does not install updates on clients.

## Metrix frontend and backend

The reported branch is `metrix-deployment`. The reviewed remote revision is `a6c2793c68c07aede84a13758f0f3532c4b02a1a`; the revision running on the client still needs confirmation. This branch does not contain the product licence middleware, registry or update client. Its Core migration history ends at 0077. The EDRMS acceptance checks do not validate a Metrix upgrade.

Integrate the shared licensing, reporting, client update UI and compatible application changes in an isolated review checkout. Preserve Metrix-specific weighbridge screens, reports, branding, hardware connections and configuration. Resolve migration conflicts explicitly, and test a restored copy of the existing database before onboarding the live installation. Do not fake previously deployed migrations or run a standalone fresh-install baseline over its ERP database.

A release carries the matching frontend and backend together. A new backend alone does not update the browser UI. After cutover, users save work and reload; already open browser pages are not upgraded in place. Check hashed assets and API compatibility during QA.

Metrix cannot consume an EDRMS ZIP. Weighbridge-only packaging remains blocked until Core, Sales, Weighbridge and their migration/import boundaries are isolated and verified. A full ERP upgrade path also requires testing against the actual Metrix baseline.

The existing Metrix Docker script ends with whole-stack `up -d --force-recreate`, including database and Redis containers. Its bare-metal script updates dependencies/source in the active directory and ignores restart errors. These scripts have not been changed or executed on the client in this review. Replace or adapt that procedure before claiming a controlled low-downtime rollout.

## Keeping current users working during preparation

1. Generate a candidate and test it in QA with a restored, representative database. A private candidate ZIP can be tested before publication.
2. Download, verify, stage and build the next application's frontend/backend images while the current containers serve users. Use spare capacity or a separate compatible build host. Do not change the active bare-metal source/dependencies during preparation.
3. Retain the current image IDs/source, private configuration, licence and deployment UUID. Arrange maintenance, ask users to save, drain jobs and wait for final Office saves.
4. Back up consistent database/document/configuration storage. Run reviewed migrations once, replace the application services and preserve PostgreSQL/Redis and named volumes during an ordinary application update. Database engine upgrades are separate operations.
5. Verify health, login, existing data, permissions, reports, device operations and Office saves, then reopen the service and check its reported version centrally. Retain the matching rollback images and backups through acceptance.

See [the product update commands](PRODUCT_UPDATES.md) for the standalone Docker procedure. The legacy Metrix bare-metal/ERP stack needs its own service names, volume names and migration/backup plan.

Cold backup and schema migration time can dominate the interruption for a large database. Measure it on QA before promising a duration. Near-zero downtime needs compatible expand/contract migrations, application slots/traffic switching, suitable online database/document backup methods and job/session draining. The current single-stack Compose deployment does not provide that infrastructure. Old code cannot safely be restarted against a changed schema without tested compatibility or a matching restore.

## Branch selection and rollout order

One maintained codebase with product profiles is the long-term model. Existing client branches need deliberate integration until they converge. The current build source setting is global, not selected per product. Do not queue builds from different revisions and switch their source underneath them. Until branch-specific source selection exists, use verified immutable snapshots and switch only with an empty queue; build each branch's releases serially.

Deploy/verify the central authority first. Validate the KSB QA EDRMS/Office stack and separate PostgreSQL storage. Integrate and rehearse Metrix against its staging database, then onboard it during an approved maintenance window. Publish subsequent product-specific releases from the authority. QA may remain on a private IP because clients initiate outbound authenticated HTTPS.

As of 3 December 2026, the SL ERP authority is deployed from reviewed revision `2c38b18aed1c4d703d5e7c504bdbbb865449be3c`. HTTPS, product administration, the private build runner and signing readiness passed verification. Existing business row counts and licence state were preserved. KSB's existing annual entitlement and historic release were reconciled without extending its expiry.

KSB EDRMS version 7 is installed and published from source revision `b364f12d4a8cb52d40931a4c1ac3c1864a0a7b17`. Its separate PostgreSQL database, licensed login/Records APIs, absent unselected-module routes, zero pending migrations and automatic Celery update checks passed acceptance. The authority received its actual installed version and successful check timestamp. The version-6 Office browser acceptance created version 2 of a labelled QA copy with the expected text while preserving the original bytes; that document version and Office health were verified again after the version-7 switch. The previous Alfresco, PostgreSQL, Redis, Office and TLS containers were retained. Port 80 returns the verified HTTPS redirect, and the frontend, API health and Office health endpoints return HTTP 200 with certificate validation enabled. Users must trust the private QA CA. Metrix has not been updated in this rollout.

The KSB QA organization has nine responsibility accounts and its requested local installation superuser; existing account passwords were preserved. The actual Invite User dropdown was browser-tested with Organization Admin and all nine EDRMS roles, with Finance and Operator absent. A protected cold backup and configuration archive remain on KSB. The successful final application switch took 40 seconds; an earlier configuration-archive permission failure was recovered on unchanged version 6 before any migration. Docker rollback images were recovered from the retained build cache and accepted only after exact platform-manifest matches to the old runtime. The maintained backup helper rejects stale container bindings and mismatched manifests before stopping services. See [the update procedure](PRODUCT_UPDATES.md) for retaining images before future builds.

Version 7 was built serially from its reviewed source in a one-off authority runner. The ordinary authority build source remains its previous immutable snapshot; operators must select a new reviewed clean snapshot on both API and runner before ordinary UI builds can include later main-code changes. Building or installing version 7 does not silently move that shared build source or upgrade the hosted ERP application.

Keep host access details, protected backup paths and client installation status in the private operator handoff. See [server deployment and licensing](DEPLOYMENT_SERVERS_AND_LICENSING.md).
