# Product releases and client updates

Develop shared Core and each business module in the maintained ERP repository. Generate a new standalone package for each supported product that includes those changes. A client installs the selected product's new source package and rebuilds its application containers; the client does not receive the master ERP repository or create a fresh database.

The supported policy is **automatic checking, administrator approval, operator installation**. The application checks for published versions and verifies signed update notices and downloaded archives. Approving a download does not run Docker commands or database migrations. A deployment operator performs the controlled installation below. There is no unattended installer or Docker socket mounted in the web application.

## What each person does

| Person | Action | Result |
| --- | --- | --- |
| Developer | Change and test the main repository, including forward migrations for both ERP and the standalone migration family | One maintained fix can flow into all affected products |
| SaaS build operator | Prepare and select a new clean release snapshot | Future builds use that exact revision |
| SaaS administrator | Generate a new version, review its verification and release notes, then choose **Publish update** | Compatible licensed clients can discover the release |
| Client administrator | Open **System updates**, review the version/notes, choose **Approve and download update** | A verified source ZIP is downloaded for the operator |
| Client deployment operator | Stage the ZIP, make a cold backup, migrate and replace application containers | The existing installation runs the new code with its existing data |

## 1. Prepare the next version in the main repository

Fix code in the main workspace. Do not maintain separate client forks. Never rewrite an already deployed migration. Add forward migrations to both `backend/Platform_Core/migrations` (or the relevant ERP app) and the matching `backend/product_migrations/edrms/...` family when shared models change. Test a fresh install and an upgrade from the previous supported version; fresh-install verification alone does not prove an existing database can be upgraded.

**The currently configured build source is an immutable snapshot. Editing main code does not change that snapshot.** After reviewing the changes, prepare a new one:

```powershell
.\.venv\Scripts\python.exe scripts/prepare-product-build-source.py --output output/release-sources/edrms-6
```

Set `SL_PRODUCT_BUILD_ROOT` in the private `backend/.env` to the printed new directory. Keep `PRODUCT_PYTHON` pointing at the maintained environment's Python. Restart the API and the release worker so both select the same snapshot. Do this only when no release is queued or building; changing the checkout while a build is queued causes revision checks to reject that build. Do not edit or overwrite a committed snapshot. A production build host can instead use a clean checkout of a reviewed source commit.

In **Products & Distribution > Generate package**, select the existing product and client, choose a new unique version (`6`, or preferably a consistent sequence such as `1.0.1`, `1.0.2`), and **reuse that installation's deployment UUID**. Enter release notes explaining fixes, new features, migrations, configuration changes and expected downtime. Keep the same profile and module selection for an ordinary update.

A succeeded build is a private artifact, not automatically a published update. Download/test the candidate on a restored copy of the previous installation. In **Releases > Publish update**, review the notes and choose **Publish for clients**. This offers the same source artifact to all valid licensed installations of that product with matching modules/profile. Licences and private client configuration remain separate from the artifact. A newer release is determined by its build sequence, not by alphabetically comparing version labels. The service never offers a build older than the installation's recorded release.

Use **Update publication > Withdraw update** to stop offering a version. Withdrawal does not roll back installations that already installed it, and cannot erase an already downloaded ZIP. Do not publish the next candidate until its upgrade acceptance is complete.

## 2. How a client receives updates

The installation must have its original `SL_DEPLOYMENT_ID`, active annual `SL_LICENSE_KEY`, trusted `SL_LICENSE_PUBLIC_KEY` and the real HTTPS `SL_LICENSE_AUTHORITY_URL` configured. The URL is the public SaaS authority origin, not a client's own hostname or the example placeholder. Normal HTTPS certificate validation remains enabled.

The included Celery worker and scheduler check hourly when `SL_PRODUCT_UPDATE_CHECKS=true`. **System updates** shows the installed version, last check, available release notes and the SHA256 of the ZIP. **Check for updates** also runs a manual check. Ordinary users cannot approve or download updates; an authenticated installation administrator is required.

The authority checks the annual entitlement, product, modules, installed release and publication before offering a download. The client verifies the signed notice with its pinned public key and checks the downloaded byte count and SHA256. A failed or unavailable check does not install anything. Releasing code, approving an update and renewing a licence are separate actions. An update does not extend the current annual expiry.

After approval, save the ZIP and its displayed SHA256 in the deployment handoff. The running version stays unchanged until installation and restart. A deployment operator needs Docker Engine/Compose, Python 3.11+ for the staging/backup helpers, and access to the current private installation directory. No host Node or frontend toolchain is required; the Docker build installs the product dependencies.

**Existing release `5` needs a one-time manual upgrade to a package containing this feature.** It cannot show a screen that was added after it was built. After that upgrade, release identity is embedded in the backend and subsequent published versions can be discovered. For an offline client, set `SL_PRODUCT_UPDATE_CHECKS=false` and transfer a verified package and its trusted checksum through the approved manual channel.

## 3. Stage an approved update without changing the running service

Use an existing stable Compose project name, such as `ksb-edrms`. Obtain it from the current deployment configuration; guessing a different name creates different volumes. Keep the old source directory until the upgrade and rollback window are complete.

From the current installation, run its trusted helper. Replace all example paths and the checksum with the values for the approved release:

```text
python deployment/products/prepare-update.py --current C:/edrms/releases/5 --archive C:/edrms/downloads/update-6.zip --sha256 <SHA256-shown-in-System-updates> --output C:/edrms/releases/6 --project-name ksb-edrms
```

On Linux use the equivalent absolute paths. The helper verifies the archive and inventory, refuses a different product/profile/modules/migration family, checks that the existing database container belongs to the selected Compose project, extracts into a new directory, and copies the existing private `.env`. It does not migrate, bootstrap, delete data or start a new database. `--verify-only` checks compatibility without extracting or contacting Docker. The update ZIP must come from the trusted delivery channel; the self-contained inventory is a consistency check, not an independent publisher signature.

Do not regenerate the deployment UUID or `SECRET_KEY`, replace the private `.env` with `.env.example`, run `bootstrap_product` again, or change module selection during a routine update. Preserve licence certificate storage, Office configuration and the existing named volumes.

## 4. Build while the current installation is running

Before building, retain each running application image under a unique local rollback tag. Do this while Docker can still resolve the current image references. Some Docker containerd installations remove an old untagged image index when a build replaces its usual tag, even while its container keeps running. Do not rely on the running container alone to keep that image discoverable. From the CURRENT release directory on Linux, with the existing project name:

```bash
(
set -eu
stamp=$(date -u +%Y%m%dT%H%M%SZ)
for service in backend worker beat frontend; do
  container=$(docker compose --project-name ksb-edrms --env-file .env -f deployment/products/compose.yml ps -q "$service")
  test -n "$container"
  image=$(docker inspect --format '{{.Image}}' "$container")
  docker image tag "$image" "sl-product-retained-$service:$stamp"
done
echo 'All four runtime images retained.'
)
```

Verify all four tags exist before building. Stop preparation if any lookup or tag fails. Keep these tags until the upgrade and rollback window are complete. A build or image prune must not remove the only rollback copy. If the old index is already unavailable, an operator must recover and verify the exact runtime platform manifests before proceeding. The maintained backup helper accepts `--retained-images <operator-proof.json>` for that case; it requires current container IDs and exact platform-manifest matches, and refuses stale or different images before stopping applications. Obtain the reviewed operator helper for older packages; immutable release ZIPs are unchanged.

After staging the NEW source directory, validate its private configuration and build the application images before starting maintenance. Use the same Compose project name. With enough spare CPU, RAM and disk, these commands leave the running containers and their volumes in place:

```text
docker compose --project-name ksb-edrms --env-file .env -f deployment/products/compose.yml config --quiet
docker compose --project-name ksb-edrms --env-file .env -f deployment/products/compose.yml build backend worker beat frontend
```

Run these commands from the NEW release directory. Do not run `up`, `down`, migrations or bootstrap during preparation. A build changes the tags for the next start; existing containers keep their current image. Retain the old containers/images and avoid image pruning. If the production host lacks spare capacity, prepare images on a compatible build host and transfer/pull verified images before the window through the site's approved image-delivery process. The source ZIP does not itself implement a container registry or digest-based image delivery.

For a first upgrade from release 5, obtain the helpers from the trusted maintained deployment kit: the old package does not contain them. Verify the candidate checksum through the trusted release channel before using newly delivered tooling.

## 5. Back up and install during the approved maintenance window

Finish downloads and image builds first. Ask users to save work and close Office editors, wait for final save callbacks and verify the resulting versions. Drain long-running document jobs before stopping workers. The interruption covers the cold backup, migration and application replacement. Measure it on a restored QA copy with representative data before promising a duration.

First retain the previous images and make a cold backup from the CURRENT installation. Choose a NEW protected backup directory outside the source/build directories:

```text
python deployment/products/backup-before-update.py --current C:/edrms/releases/5 --project-name ksb-edrms --output C:/edrms/backups/before-6
```

The helper tags the images used by the CURRENT running application containers for rollback, stops the frontend/API/worker/scheduler, keeps PostgreSQL and Redis running, and saves a PostgreSQL custom-format dump, private records/media/certificates, private `.env`, old manifest and rollback image references. Its archive step uses the retained current image even if the next version was prebuilt under the usual tags. It writes `BACKUP_COMPLETE.json` only after the backup succeeds. The backup contains private credentials. The applications deliberately remain stopped. Do not continue if it fails. Retain a tested off-host backup. ONLYOFFICE volumes and TLS ingress configuration need their separate backup procedure.

From the NEW release directory (`C:/edrms/releases/6` in this example):

```text
docker compose --project-name ksb-edrms --env-file .env -f deployment/products/compose.yml config --quiet
docker compose --project-name ksb-edrms --env-file .env -f deployment/products/compose.yml run --rm --no-deps --entrypoint python backend backend/manage.py migrate --noinput
docker compose --project-name ksb-edrms --env-file .env -f deployment/products/compose.yml up -d --no-build
docker compose --project-name ksb-edrms --env-file .env -f deployment/products/compose.yml ps
docker compose --project-name ksb-edrms --env-file .env -f deployment/products/compose.yml logs --tail 100 backend
```

Use the same project name on every command. This procedure supports application updates using the existing PostgreSQL major version; database engine/major-version upgrades require a separate database migration procedure. Wait for migrations and startup to complete. Verify `/api/healthz`, login, a pre-existing document's download, a new capture, permissions and any Office integration enabled for the client. In **System updates**, confirm the installed version is now the new release. Then return the service to users and record the version, backup path and acceptance results.

## 6. Failure and rollback

If build or backup fails before a new migration starts, use the old release directory and `docker compose ... start backend worker beat frontend` to resume the unchanged old containers after investigating the failure. Do not use `down --volumes`, prune rollback images, or delete backups.

If a new migration started, keep all application services stopped while the operator assesses recovery. Old code must not be started against a changed database without an explicitly tested compatibility guarantee. Restore the matching database and private-storage backup into the same installation through the client's tested restore procedure, restore its private configuration, and start the old code using the image override saved in `rollback-images.json` (add `-f <backup-path>/rollback-images.json` after the old Compose file and use `up -d --no-build`). Database restoration must target an empty/restored database, not assume `pg_restore --clean` removes objects introduced by the failed release. The backup is the recovery point; work after that point is not recovered by a rollback. Never substitute a new deployment UUID or silently create a new database.

The staging and backup helpers do not automate database restoration, destructive storage replacement or an unattended installation. Those actions remain with the deployment operator. Rehearse this restore procedure before the client's first production upgrade.
