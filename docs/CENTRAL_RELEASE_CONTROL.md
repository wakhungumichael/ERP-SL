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

The production branch is `metrix-deployment`, based on `a6c2793c68c07aede84a13758f0f3532c4b02a1a` plus local November fixes. The live weighbridge/workflow source matched that checkout during review. Its Core history includes the client-specific `0078_tenant_document_qr_policy` migration. This baseline does not contain the shared product licence middleware, registry or update client. The EDRMS acceptance checks do not validate a Metrix upgrade.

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

On 3 December 2026, SL ERP was upgraded to reviewed application revision `08c151ab47cf3c76b2536ab42eaafa76baa19609`. The guarded switch took 142 seconds. A restored database rehearsal, 35 authority/update tests, standalone package verification, live HTTPS, administration endpoints and signing readiness passed. Existing business row counts and licence state were preserved; PostgreSQL and Redis were retained. The selected build source may advance separately to a later reviewed immutable commit when no builds are active.

KSB completed its version-8 installer bootstrap from `4a2cead2d39ef975dd86906d854dd9619560d5f2`, then installed version 10 from `b70f065c65eceb28a1aae6cf52c24fd200a49909` through the normal administrator approval endpoint and signed-release agent. The agent downloaded/verified the package, built the candidate, drained editors/jobs, backed up the installation, applied the migration check, switched the application and passed HTTPS health checks. SL ERP received installed version 10 and its successful update-check timestamp. The separately running agent is connected and starts after host reboot. Verify the current version in Organization Settings → System updates. The separate PostgreSQL, Redis, Office, TLS and older Alfresco containers were retained. Port 80 redirects to HTTPS; users must trust the private QA CA. Its annual expiry remains unchanged. Intermediate versions 8 and 9 remain private build artifacts; version 10 is the published update.

KSB acceptance retained nine EDRMS roles, all 78 questionnaire record types/templates across nine departments, the original classification branches and existing document versions. Finance/Operator groups remain absent. User passwords were preserved, including passwords changed since the initial seed. Single-organization creation restrictions apply to public registration, provisioning, organization APIs and the legacy Django admin add screen. See [the update procedure](PRODUCT_UPDATES.md) for installation and rollback limits.

Metrix received the compatible `metrix-payment-08c151a` patch while preserving its existing branch fixes, environment and business data. The candidate passed 26 backend tests, frontend type checking/build and mocked browser checks. Live API source hashes, served frontend asset hashes, HTTPS health, worker responsiveness and the legacy public site passed after the switch. No database migration was required; PostgreSQL and Redis were retained. Authorized users can edit vehicles. Non-Debt first weights requiring payment must be paid before transaction or Workflow Center approval; payment collection leaves them awaiting approval. The main source contains the same behavior.

This Metrix patch does not enable the standalone signed update agent or new installation licensing. That onboarding still requires reconciling its existing migration family and dependencies. Do not install an EDRMS package on it. Its root filesystem remains close to full and needs more capacity before a larger release. Keep matching backups and rollback images; do not reclaim space by removing live volumes.

Keep host access details, protected backup paths and client installation status in the private operator handoff. See [server deployment and licensing](DEPLOYMENT_SERVERS_AND_LICENSING.md).

On 3 December 2026, Metrix received the separate `metrix-completed-payment-20261203` compatibility fix. Completed tickets with outstanding balances can receive payment even when legacy approval flags are absent; collection does not reopen or approve them. Duplicate collection, rejected/no-payment guards and payment-before-first-weight-approval behavior remain enforced. The exact candidate passed 28 backend tests, frontend type checking/build and mocked payment/vehicle checks. A protected database/document backup stayed on Metrix. The first switch rolled back because its worker check ran before startup completed; the retry added a bounded readiness wait and passed. The successful switch measured 26 seconds. Independent live HTTPS/login, source hashes, asset hashes, worker and retained PostgreSQL/Redis checks passed. No real customer payment was created during verification, and no database migration was needed. This urgent release retains the existing production UI; the shared UI redesign remains a separate local review. Backups and rollback images are retained. Subsequent manual Compose commands must include `/srv/sl-erp/releases/metrix-completed-payment-20261203/candidate-images.json` as the image override until a newer reviewed release supersedes it.
