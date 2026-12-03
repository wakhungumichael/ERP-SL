# Enterprise documents and records implementation

For the current KSB system, internal/external integration inventory, tender gap matrix and paste-ready ChatGPT review instructions, see [KSB EDRMS system review brief](KSB_EDRMS_SYSTEM_REVIEW_BRIEF.md), dated **26 November 2026**. That review uses the confirmed KSB tender and submitted technical proposal. It supersedes the historical source-availability and missing-local-OCR statements below. It distinguishes implemented software, tenant activation, local configuration and outstanding acceptance.

For the latest preview repair, **Scan document** action, Microsoft 365 and external document APIs, see [Configurable capture and system integrations](#configurable-capture-and-system-integrations). These additions do not activate a Microsoft account, provision hardware drivers or establish tender acceptance.

The ERP now has a central document repository with configurable metadata, version history, classification, correspondence registers and controlled records actions. The implementation extends Django, REST Framework, the existing workflow inbox and the React workspace. Each document has a permanent logical identity; uploaded files belong to separate, numbered versions.

This implementation initially followed the requirements in a supplied pasted attachment. The underlying KSB tender and technical proposal PDFs were subsequently supplied/confirmed for the 26 November 2026 system review linked above. That review identifies additional requirements and gaps; neither local implementation nor this documentation establishes tender acceptance. Production activation, approved retention policy and migration of existing files remain operational rollout steps.

For the business and usability review, start at [EDMS user flows, UI review and gap register](#edms-user-flows-ui-review-and-gap-register). That section describes the current screens, proposed improvements and a comment register. The implementation and rollout notes below remain the technical baseline.

The latest visual redesign and complete functional-area inventory are in [EDRMS UI redesign and module coverage](#edrms-ui-redesign-and-module-coverage). The user-facing module is now **EDRMS**; the existing technical slug, permissions and API paths remain `records`.

For Windows/Linux USB and network scanner connections, capture profiles and the OCR installation status, see [Configurable scanners and OCR](#configurable-scanners-and-ocr).

The subsequent local implementation is tracked in [Gap closure status](#gap-closure-status), including what is implemented, what has been tested and which production decisions remain open. The earlier review tables are the pre-change baseline, not a list of controls still missing from the updated screens.

## Existing capabilities and implementation coverage

| Capability | Before this change | Implementation and limits |
| --- | --- | --- |
| Tenant and role permissions | Existing | Reuses active organization membership, selected role and project access scope. Adds per-document ownership, custody and named access grants. Internal repository documents can be shared within the active branch; confidential and restricted documents require explicit access or a workflow assignment. Organization administrators can manage their organization's records. |
| Logical documents and file versions | Partial project and task upload models | Adds `Document` and `DocumentVersion`, sequential versions, uploader, time, change reason, signed-copy label, approval state, superseded calculation and SHA-256 verification on downloads. A signed-copy label does not verify a cryptographic signature. |
| Data classes and templates | Needed development | Adds hierarchical `DataClass` and `MetadataField` bindings. A template resolves from ancestor to child, with child requirements overriding inherited requirements. Classification nodes can supply a default class. |
| Descriptors and global descriptors | Needed development | Adds reusable `Descriptor` definitions with text, number, date, currency, boolean and controlled lookup types. A global descriptor is a reusable definition within an organization, not across unrelated tenants. New descriptors and bindings require no schema migration. |
| Linked and conditional fields | Needed development | Parent descriptors constrain lookup choices by `parent_value`. Conditions are descriptor-code equality comparisons, combined with AND. The UI and API support multiple comparisons; numeric conditions accept equivalent legacy numeric strings. This is not an arbitrary expression engine. |
| Standard metadata | Partial data on project uploads | Adds reference, title, type, department, business function, subject, description, document/received/review dates, registration/declaration times, originator, sender, recipient, confidentiality, workflow and record states, owner, custodian, retention schedule, keywords, parent and related documents. Standard mandatory fields are configurable by class and inherited. |
| Classification and file plans | Needed development | Adds hierarchical organization, department, function, activity, category, type, subcategory and project nodes. Cycles and cross-tenant relationships are rejected. Authorized administrators can reclassify editable documents; prior classification and metadata remain in history. Official records remain protected against ordinary metadata edits. |
| Registration and numbering | Needed development | Allocates a unique reference at capture using a tenant-locked sequence, then records a separate registration timestamp after file and mandatory-field validation. Rules can match department, document type and incoming/outgoing/internal direction. References follow `PREFIX/YEAR/SEQUENCE`; the most specific matching rule wins. Equal-specificity rules use the oldest rule. A unique database constraint remains the final safeguard. |
| Search and indexing | Needed development | Adds permission-filtered search across reference, title, subject, description, keywords, metadata and current-version extracted text; department, class, classification, project, task, milestone, issue, date, status and confidentiality filters; facets; and private saved searches. Current documents use SQLite FTS5 or a PostgreSQL GIN text-search index with relevance ordering; unindexed legacy records retain a database-filter fallback pending rebuild. |
| OCR and text extraction | OCR packages already declared | Adds bounded local text/PDF/DOCX/image extraction, an indexing command and a Celery task. Image OCR requires Tesseract; scanned PDF OCR also requires Poppler. PDF processing covers the first 50 pages and stores up to 2 MiB of extracted text. Missing-text pages are OCR candidates even in mixed PDFs, within the 50-page and 120-second rendering/OCR budget. Partial embedded/extracted text remains searchable and is labelled partial; partial and failed extraction can be retried. |
| Workflows and approvals | Existing generic workflow definitions, bindings and inbox | Reuses sequential workflow transitions, comments, deferral, notifications and review assignments. Records approvals are pinned to a file version; edits are blocked during review. Adds distinct votes for all-members and quorum group approvals, delegation of unvoted single-approval stages, and overdue notifications to approvers and organization administrators. Arbitrary parallel branches with a join are not implemented. |
| Records lifecycle | Needed development | Supports capture, registration, workflow approval, publication, declaration, archival and controlled disposition states. Declaration freezes the metadata template and retention policy in document history. Publication is an internal lifecycle state and does not publish the file to the internet. |
| Retention, holds and disposition | Needed development | Retention begins at registration or declaration, using an explicit or inherited schedule. Legal holds block disposition. Disposition requires expiry, a disposal policy and two distinct authorized officers. Disposition hides file retrieval but preserves bytes and audit evidence; physical destruction and certified destruction reports are not implemented. Archival is a protected repository state, not a separate cold-storage tier. |
| Digital registry | Needed development | Adds incoming, outgoing and internal correspondence registers, assignment, department, response deadline, dispatch and completion timestamps. Movements are captured in document history; assignment grants the receiving officer access and creates an in-app notification. Reports provide permission-filtered summary counts and CSV export, including pending and overdue filters. |
| Project management | Existing projects, tasks, milestones, attachments and ticket links | Adds repository links to projects, tasks, milestones and ticket issues. A link purpose can identify a deliverable; the ERP has no separate deliverable model. Projects and tasks can display existing linked repository documents. New project uploads store one private repository file and keep the original project API response shape. Existing files can be adopted using an explicit command. |
| Preservation and backup | Existing tenant backup exporter | Adds private repository storage outside public media and a Docker volume shared with the indexing worker. Tenant ZIP exports use a `private_records/` namespace. Operations must back up the database and private files together. Optional local malware inspection/quarantine and offline PDF signature validation are implemented but require configuration. Preservation ZIPs include verifiable manifests. Actual WORM/object-lock storage, format migration and preservation certification remain unimplemented. |

## Metadata and history design

`DataClass` groups reusable definitions through `MetadataField`. `Descriptor` owns the type, lookup options and validation limits. A child class can reuse a parent's descriptors and override mandatory status, conditions and ordering. A `Classification` hierarchy is separate from the metadata class hierarchy: classification answers where a document belongs, while the data class answers which fields it requires.

File plan management supports several parent classifications for one shared category. Search and check the parents in **Parent classification**, then save. The category keeps one ID and code; edits to its name, code, default metadata class and child structure appear under every parent. Removing a parent removes that placement without copying or deleting the category or its documents. An empty parent selection places it at the root. Parent links must belong to the same organization and cannot create cycles. Document permissions continue to govern access.

A shared category inherits a metadata default when its parent paths agree. If the paths supply different defaults, choose an explicit **Default metadata class** on the shared category. Configuration changes are rejected if they would leave a descendant with conflicting defaults. Document history captures the ancestor nodes and all parent links, alongside the primary path retained for older clients. Apply the new `SL_Records` migration when updating either an ERP installation or the standalone EDRMS product.

`Document.metadata` stores values keyed by permanent descriptor code in a JSON object. Definitions and class bindings are relational. The validator rejects values outside the selected template, invalid dates, non-finite numbers, out-of-range values and invalid linked lookup choices. Missing required values are permitted during draft capture and rejected at registration and workflow submission. Each standard requirement is `true` for mandatory or `false` for optional; an absent requirement inherits its parent's choice.

`DocumentEvent` stores document metadata, resolved template definitions, classification path, related documents, project links, correspondence movements and applicable retention policy. The general ERP audit contains sanitized document-action identifiers; protected content stays in document-scoped history. Configuration changes record before/after definitions in the existing system audit. Configuration revisions do not silently rewrite historical snapshots.

The detail API uses the declaration template for official records. Retention due dates are calculated before declaration is recorded; disposition evaluates the policy captured at declaration. Changing an administrator's reusable retention schedule later does not change an existing record's declared disposal policy.

## Access and storage

Repository files use `SL_Records.storage.private_storage`, which defaults to `backend/private_records`, outside `MEDIA_ROOT`. Set `RECORDS_STORAGE_ROOT` to a persistent private directory when using a different deployment layout. Do not map it to a public web directory. Both `.gitignore` and `.dockerignore` exclude local private files.

Only authenticated download endpoints return files. They resolve visible documents first, reject disposed records, verify SHA-256 and stream an attachment with `private, no-store` caching. The API never exposes a repository file storage URL. Nginx and development URL routing additionally reject the legacy `/media/records_private/` path.

Project-only documents require their linked project or task access scope unless the user is the owner, custodian, an explicit grantee or an organization administrator. A project task attachment must satisfy task access even when its project is visible. New project/task file downloads use authentication. Existing public project files retain their earlier storage behavior until adoption.

The records module requires normal SaaS module activation for repository screens and APIs. Existing Projects & Tasks uploads and their protected downloads continue to function with the project module, without requiring users to purchase or activate a second module merely to retrieve existing project attachments.

## Source files reused and extended

| Existing source | Reuse or extension |
| --- | --- |
| `backend/Platform_API/modules/mixins.py` | Existing tenant resolution and selected-role permission checks. |
| `backend/Platform_Core/models.py` | Existing organization membership, branches, module definitions, navigation, workflow definitions/inbox and notifications. |
| `backend/Platform_API/modules/platform/views.py` | Adds records permission-module mapping, workflow subject/route/state adapters, version-pinned approvals, group votes and delegation. Existing workflow action transactions also lock inbox items against repeated concurrent decisions. |
| `backend/Platform_Core/audit.py` | Keeps protected records content out of generic model snapshots. Records services emit sanitized audit events. |
| `backend/Platform_Core/backup_service.py` | Uses a private archive namespace for version files. |
| `backend/SL_Projects/models.py` | Adds optional repository references to existing project and task attachment models. |
| `backend/Platform_API/modules/projects/views.py` | Captures new files centrally, preserves attachment API fields, filters attachment visibility and retains repository files when attachment listings are removed. |
| `artifacts/erp-ui/src/pages/projects/project-detail.tsx` and `task-detail.tsx` | Authenticated downloads and linked repository document panels. |
| `artifacts/erp-ui/src/pages/workflow/approvals.tsx` | Adds records delegation from the comments tab. |
| `backend/SL_ERP/settings.py` and `urls.py` | Installs the records app, URLs, private storage configuration and Celery schedules. |
| `artifacts/erp-ui/src/App.tsx` | Adds repository, registry, configuration and document-detail routes. |
| `deployment/nginx/*.conf`, `deployment/docker/backend.Dockerfile`, `docker-compose.production.yml` | Protects media paths, installs Poppler and persists repository files for backend/worker access. |

New backend code is in `backend/SL_Records/` and `backend/Platform_API/modules/records/`. New UI code is in `artifacts/erp-ui/src/pages/records/`. Migration `SL_Records.0001_initial` creates the original models, `SL_Records.0002_records_navigation` registers module navigation, and `SL_Projects.0006_projectdocument_repository_document_and_more` adds the compatibility references. Records migrations `0003` through `0006` add correspondence evidence, indexed search and inspection reports; see Gap closure status.

## API and workspace routes

| Route | Purpose |
| --- | --- |
| `/records` | Repository and search. |
| `/records/registry` | All correspondence, with pending, overdue and completed views. |
| `/records/configuration` | Data classes, descriptors, fields, classification, retention and numbering. |
| `/records/capture` | Scanner intake profiles, OCR configuration and runtime status. |
| `/records/:id` | Metadata, versions, correspondence, links, access, holds and history. |
| `/api/records/configuration/` | Organization reference configuration. |
| `/api/records/configuration/<kind>/[<id>/]` | Create or edit a configuration entry. |
| `/api/records/templates/<class-id>/` | Resolved inherited metadata template. |
| `/api/records/documents/` | Search or capture documents; multipart capture accepts a JSON `data` part and optional `file`. |
| `/api/records/documents/<id>/` | Read detail or PATCH metadata with the current `revision` and a `reason`. |
| `/api/records/documents/<id>/versions/` | Upload a version using `file`, `change_reason`, optional `description` and `is_signed`. |
| `/api/records/documents/<id>/versions/<number>/download/` | Download a current or historic version after access/integrity checks. |
| `/api/records/documents/<id>/actions/<action>/` | Register, publish, declare, archive, checkout/checkin, legal holds, access grants and disposition. |
| `/api/records/documents/<id>/registry/` | Route, dispatch or complete correspondence with a reason. |
| `/api/records/documents/<id>/links/` | Link a project, task, milestone or ticket issue without copying bytes. |
| `/api/records/saved-searches/` | List/save private searches; DELETE an individual saved-search ID. |
| `/api/records/reports/registry/` | Filtered correspondence totals; add `download=csv` to export up to 10,000 rows. |

For descriptor-specific search, use a parameter such as `metadata.contract_number=ERP-2026-001`. Saved searches store parameters and reapply current access rules every time they run. They do not store a list of formerly visible document IDs.

Workflow bindings use module slug `records`, entity type `document`, and trigger `submit`. Configure a published workflow in the existing workflow administration screen. Record declarations require a registered document and a completed approval workflow; administrators cannot bypass approval through a direct document PATCH.

## Development startup

After installing Python/JavaScript dependencies and configuring `backend/.env`, start Django and Vite together from the repository root on Windows or Linux:

```sh
node scripts/dev.mjs
```

The root `pnpm dev` script is an alias. Open `http://127.0.0.1:5173`; the backend runs at `http://127.0.0.1:8080`. Press Ctrl+C once to stop both. Add `--migrate` to apply database migrations before startup, or `--backend-port 8000 --frontend-port 5175` to change ports and update the frontend proxy automatically. The launcher detects the active environment or root `.venv`/`venv`; `DEV_PYTHON` overrides it. It starts the two web services; scheduled indexing/reminders require separate Redis, Celery worker and beat processes. See [Windows setup](WINDOWS_SETUP.md) and [local setup](LOCAL_SETUP.md).

## Local demonstration data and testing

The local **Demo Organization** (`demo-organization`) contains 12 clearly marked `[DEMO]` documents, 13 private file versions and four correspondence entries. Search `EDMS-DEMO` in the repository to isolate them. The existing `slabs` superuser has membership in this organization; select Demo Organization when signing in, then open `/records` or `/records/registry`.

To add the same examples again, run from `backend` with the project's Python environment active:

```sh
python manage.py seed_records_demo --tenant demo-organization --user d --grant-superuser slabs
```

The tenant and users must already exist. `--user` must be an active administrator of that organization. `--grant-superuser` is optional and adds organization membership for an existing platform superuser without changing its default organization or password. The command preserves existing examples and edits on repeat runs. It also adds starter metadata configuration, a demo file plan and retention schedules, two capture profiles, a review workflow assigned to the selected administrator, and a sample project/task. Use `--skip-projects` when seeding an EDRMS-only organization: it omits project/task objects and links while retaining all 12 records examples. It does not activate subscription modules. The demo retention schedules are examples for testing, not approved business policies.

| Reference | What to try |
| --- | --- |
| `EDMS-DEMO-001` | Open Versions; preview/download the two PDF versions and inspect the signed marker. |
| `EDMS-DEMO-002` | Inspect an approved, registered policy and its history. |
| `EDMS-DEMO-003` | Open the approval inbox; the pending review is assigned to the administrator supplied with `--user`. |
| `EDMS-DEMO-004` | Inspect an official record and its retention information. |
| `EDMS-DEMO-005` to `008` | Switch between registry views; inspect overdue incoming, pending incoming, dispatched outgoing and draft internal correspondence. |
| `EDMS-DEMO-009` and `010` | Inspect confidential/restricted access and the active legal hold on `010`. |
| `EDMS-DEMO-011` | Inspect an archived record whose demo retention period has expired. Controlled disposition still requires two authorized officers. |
| `EDMS-DEMO-012` | Inspect the link to the `[DEMO] Digital records rollout` project and its handover task. |

Capture a draft using the Contracts class to test the required Contract number field. The General class includes linked demo Country/Office choices: Kenya offers Nairobi/Nakuru and Uganda offers Kampala. Project/task linking uses the existing Projects & Tasks register rather than free-text identifiers.

Repository, registry and configuration screens now use the shared ERP listing toolbar, metric cards, panels, tables and dialogs. Repository lists include pagination, saved searches and advanced filters. Document pages use common status badges, mobile-friendly action layouts and the existing authenticated PDF preview. The shared PDF viewer opens as a bounded modal so its download, zoom and close controls remain visible on phones as well as desktop screens. List caches include organization, branch and selected role context.

### KSB local demonstration data — 25 November 2026

The local tenant is **KENYA SUGAR BOARD**, code **`kenya-sugar-board`**, not `ksb`. Its **EDRMS** subscription is active, with a recorded end date of **9 December 2026**. Enabled modules are **Platform Core** and **EDRMS** (`records`); Projects & Tasks, Weighbridge, Invoicing and Reporting are not enabled for this seed. At the initial data seed, its only active member was **`edms`**, an organization owner/administrator. The subsequent role setup below adds nine demo accounts, bringing KSB to ten users. The existing **`d`** account belongs to Demo Organization and has not been added to KSB. Existing accounts/passwords, subscriptions and module activations were preserved.

The KSB repository was empty before this run. Its repeatable seed now contains:

| Area | Seeded examples |
| --- | --- |
| Repository / versions | 12 clearly marked `[DEMO]` documents (`EDMS-DEMO-001`–`012`) and 13 private versions, including PDFs and a signed-copy label. |
| Configuration | Five templates, seven descriptor definitions, six file-plan nodes, four numbering rules and two demonstration retention schedules. |
| Correspondence | Four register entries: incoming overdue, incoming pending, outgoing completed and internal pending. |
| Workflow | Published `[DEMO] Records review` revision 1.1 routes new submissions to EDRMS Approver. Pending review `EDMS-DEMO-003` was delegated from `edms` to `ksb_approver` without an approval/rejection decision. |
| Retention / protection | Official and archived examples, one active legal hold and an expired-retention example for controlled review. |
| Scanner / OCR configuration | `[DEMO] English correspondence intake` and `[DEMO] English and Swahili intake`; no folder aliases, scanner devices or language packages are enabled/installed by seeding. |
| Personal work | Two saved searches owned by `edms`; a `[DEMO] Head Office` branch for the sample documents. Existing member branch preferences remain unchanged. |

Projects is outside this plan: no project/task objects or links were created. `EDMS-DEMO-012` is an unlinked handover-document example here. To repeat the seed from `backend` with the project environment active:

```sh
python manage.py seed_records_demo --tenant kenya-sugar-board --user edms --skip-projects
python manage.py rebuild_records_search --tenant kenya-sugar-board
```

Sign in with the existing **`edms`** account or a role-specific account below, select **KENYA SUGAR BOARD**, then open **EDRMS → My workspace** or **Document repository** and search **`EDMS-DEMO`**. Use **Digital registry** for correspondence, **Approvals** for `003`, **Disposition & holds** for protected/retention examples, and **Scanner & OCR** for capture profiles. Actual OCR installation remains open as described below; these synthetic files are not evidence of a successful optical scan. Role setup now supplies separate records/disposition officers for the two-person scenario; no KSB record has been disposed by this setup.

The normal local SQLite database was backed up before seeding at `output/ksb-seed/pre-seed-20261125-142955.sqlite3`. Repeating the command created zero duplicate documents and preserved edits/settings. Nine authenticated API checks, all 12 document details and integrity/protected-download checks for all 13 versions passed using the existing `edms` identity. Checksums of security/subscription data and other tenants' sampled application tables remained unchanged. Three seeder regression tests pass, including records-only operation, repeatability, profile-edit preservation and approval of the seeded review in a disposable test database. The KSB pending review itself was left undecided. Logs and local backup copies are under ignored `output/ksb-seed/`; this was a local database update, not a deployment or live hardware check.

### KSB role accounts and permissions

KSB now has nine tenant-specific groups and nine active demonstration accounts, in addition to the existing `edms` owner. Internal group names are `tenant:3:EDRMS <role>`; the UI displays the readable role name. Each new account has exactly one selected role and a branch-role assignment at `[DEMO] Head Office`. None is staff, superuser or an organization administrator. The plan's 500-user allowance accommodates the ten current members without changing the plan.

| Username | Selected role | Main permissions / work |
| --- | --- | --- |
| `ksb_reader` | EDRMS Reader | Find, preview and download documents within the account's permitted scope. |
| `ksb_author` | EDRMS Author | Capture documents, edit owned/authorized documents and submit for review. Registration is assigned to the registry role. |
| `ksb_registry` | EDRMS Registry Officer | Capture/edit authorized documents, register them, assign correspondence and record dispatch/completion. |
| `ksb_approver` | EDRMS Approver | Inspect and decide assigned workflow reviews; no document capture or metadata-edit permission. |
| `ksb_records` | EDRMS Records Officer | Register/declare authorized documents, manage document grants and request controlled disposition. |
| `ksb_disposition` | EDRMS Disposition Approver | Review/approve eligible disposition requests as the distinct second officer; no document-edit permission. |
| `ksb_legal` | EDRMS Legal Hold Officer | Place and release legal holds on accessible records; no document-edit/disposition permission. |
| `ksb_config` | EDRMS Configuration Manager | Configure templates, fields, file plan, retention, numbering, capture profiles and OCR settings; no document-edit permission. |
| `ksb_auditor` | EDRMS Auditor | Read accessible records and review/export KSB's audit and access logs; no document-edit permission. |

`edms` retains user/role administration and workflow configuration. The starter groups do not grant those administrative capabilities or global audit access. A role permission is combined with active tenant/branch scope, ownership/custody, explicit grants, workflow assignment and lifecycle checks; it does not automatically reveal every confidential record. The existing internal-publication/archive edit/state rules remain part of the lifecycle implementation; the table lists the supplied permissions rather than a new policy engine.

To make the roles useful with the existing demo documents, explicit access was granted without rewriting document ownership, custody or frozen metadata. The author can edit `001` and `012`; the registry officer can edit/register these drafts and handle the four correspondence examples. Incoming/internal `005`, `006` and `008` are assigned to `ksb_registry`. The records officer has edit authority on the twelve samples for permitted lifecycle actions; declared metadata remains protected. The legal officer can inspect restricted `010`; the auditor can inspect confidential `009` and restricted `010`. The disposition approver can inspect `011` and approve after a different officer requests disposition. The UI offers a disposition request only to a user with document edit authority; a second officer without edit authority can approve once a request is pending.

Pending review `003` was delegated through the existing workflow API to `ksb_approver`, retaining its pinned file version, review history and unvoted state. Future submissions use a published revision of the demo workflow with **EDRMS Approver** as the review group. The original version was deactivated for new submissions, not deleted or rewritten; its existing instance remains reviewable. No approval, declaration, hold release or disposition decision was performed during account provisioning.

Initial passwords are unique, randomly generated and stored only in the ignored local file `output/ksb-users/initial-credentials.json`; they are not included in this document or command logs. No welcome email was sent. These are demonstration identities with `example.invalid` email addresses. Change initial passwords through Profile before broader use; this setup does not claim an enforced first-login password-change mechanism.

The reusable role baseline is [roles.py](../backend/SL_Records/roles.py), with provisioning through [seed_records_roles.py](../backend/SL_Records/management/commands/seed_records_roles.py). From `backend`, the command used was:

```sh
python manage.py seed_records_roles --tenant kenya-sugar-board --owner edms --with-demo-users --username-prefix ksb --branch-id 3 --credentials-file ../output/ksb-users/initial-credentials.json
```

Without `--with-demo-users`, the command creates only missing roles. It validates the enabled modules, administrator, branch, permission catalogue, username collisions and user allowance. Repeating it preserves existing accounts/passwords, role customizations, memberships and the credential file; it does not reset credentials. Existing filenames are never overwritten for newly generated credentials.

All nine accounts passed real token-login checks, repository/navigation access and expected denials for role administration. Only the configuration account passed the OCR-health management check; only the auditor passed the tenant-audit check. Read-only checks confirmed all nine actual permission sets, three assigned correspondence entries, the approver's pending item and authenticated pinned-version retrieval. Restricted `010` is hidden from the reader and available to the explicitly authorized legal/audit accounts. Four regression tests pass for role permission boundaries, authentication/foreign-tenant rejection, legal holds, distinct disposition officers, quota/collision rollback and repeatability/customization preservation. TypeScript checking and the production frontend build pass after the disposition-control adjustment; existing sourcemap/bundle-size warnings remain. The existing owner and other users' account/password/membership snapshots, shared roles, subscriptions and module activation remained unchanged. A fresh local database backup and verification logs are under ignored `output/ksb-users/`. This setup is local; no accounts were created on a remote production service.

## Rollout

### Integration with the updated sl-erp branch

The local records implementation is integrated with upstream commit `15f17a3`, including its tabbed workspace, project document previews, organization login switch and PWA branding. Records routes use the shared workspace shell. Project and task document lists retain upstream filtering/pagination while applying repository access rules; repository-backed previews and downloads use private version storage.

Both project migration histories are retained: `0006_projectdocument_repository_document_and_more` and upstream `0006_general_projects`. Migration `0017_merge_records_and_projects` joins them without repeating schema operations or changing previously applied migration names. Run the normal `manage.py migrate` command on databases using either history.

Account registration prepares its response within the creation transaction, and returning to account details during setup reuses the created account. The setup dialog has viewport limits and scrollable content for smaller screens.

This integration is local. No vCloud deployment or Git push has been performed.

Integration validation passed: 91 targeted backend tests covering records, registration, PWA branding and project registers; five development launcher tests; frontend TypeScript checking; and a production frontend build. Browser checks covered registration navigation and avoiding repeat account submissions at 1366x768, 768x600, 390x844, 320x568 and 844x390. The frontend build retains sourcemap and large-bundle warnings. Both local web services responded with HTTP 200 after integration.

### Module and subscription catalog

Use **EDRMS** (`records`) and **Projects & Tasks** (`projects-tasks`) in subscription plans. Both are organization modules. Select them through Platform Admin > Subscription Plans > Modules; saving plan selections synchronizes subscribed organization access. Document permissions still control individual users' access.

API discovery maps the `projects` directory to `projects-tasks`, so module synchronization does not recreate the obsolete `projects` offering. Platform migration `0079_consolidate_project_module` carries legacy plan selections and missing organization activations to the canonical module, preserves existing canonical activation states, and disables the legacy catalog entry. Inactive modules cannot be added to plans. Rerunning `seed_platform` preserves extra modules selected by administrators. The former `/services/overview` bookmark opens the implemented project overview.

The implementation does not activate paid modules or modify production subscriptions automatically. Apply it first to a staging database using the ERP's normal backup and deployment procedure.

1. Back up the database and existing media. Provision persistent private storage and include it in the backup/restore procedure.
2. Apply migrations with `python manage.py migrate`. These are additive migrations; no existing project files are automatically moved by a migration.
3. Enable the `records` module for the intended organization through existing SaaS module administration. Assign the records permissions to its active roles. Configuration managers also need `view_document`; editors typically need view/add/change, registration and the existing `Platform_Core.forward_workflow` permission. Grant legal-hold, access-management, declaration and disposition permissions separately according to responsibility.
4. Optionally run `python manage.py seed_records --tenant <organization-code>` to create starter General, Contracts, HR, Projects and Correspondence classes and default numbering rules. Rerunning the command preserves customizations.
5. Configure the actual file plan, metadata bindings, linked lookup values, standard-field requirements and approved retention schedules. Starter templates do not prescribe legally valid retention periods.
6. Configure and publish the records approval workflow and bind its `document` entity. Single-user/group approvals, all-members and quorum group approvals are supported.
7. Build the frontend and deploy the backend, worker and beat processes. In Docker, `records_data` persists files for both backend and worker; Nginx does not mount it.
8. Preview old file adoption with `python manage.py adopt_project_documents --tenant <organization-code>`. Review missing uploader/file issues before applying.
9. Run adoption with `--apply` during a controlled maintenance period. It preserves attachment IDs and creates private repository versions, then removes each former public copy after commit. It is idempotent. Include both old media and private storage in the pre-adoption backup.
10. Run `python manage.py index_records --tenant <organization-code> --limit 25`. Install Tesseract and Poppler on bare-metal hosts; Docker includes both. Use `--retry` after correcting extraction failures. Celery beat indexes pending files every five minutes and sends daily records reminders at 08:15 in the configured ERP timezone.

Staging acceptance should include two organizations and multiple selected roles, a draft followed by a signed version, a complete approval/declaration cycle, a legal-hold/disposition scenario, project-linked files, and restore of a private-file backup. PostgreSQL concurrency should be checked on staging: automated repository tests use SQLite, which does not exercise production row locks.

The private archive namespace requires restoration to private storage, not extraction under a public media root. General database dumps do not include file bytes. Tenant offboarding must preserve protected records and satisfy hold/retention policy; the new models deliberately protect records relationships from cascading removal.

## Validation and remaining production work

The earlier implementation baseline passed 467 SQLite tests, including 31 records tests; see Gap closure status for subsequent validation. Targeted coverage includes metadata inheritance and conditions, controlled vocabularies, tenant/role boundaries, private downloads, file-integrity failures, registration, signed versions, duplicate detection, checkout, optimistic edits, metadata history, workflow votes and delegation, retention/holds/disposition, registry routing and reporting, personal saved searches, project-file preservation, legacy adoption, extraction failures, reminder idempotency and private backup namespacing. Existing project, workflow, audit and PDF regression tests are included.

Frontend type checks and a production build pass. Workspace dependency overrides now retain native build binaries for Windows x64/ARM64 as well as Linux x64; normal `pnpm install` installs them without a separate tools directory. The local PDF renderer was aligned with the repository's pinned `xhtml2pdf==0.2.16` and `reportlab<5` requirements before the successful full test run. Build warnings about existing sourcemaps and bundle size should be handled separately from records functionality.

Before gap closure, the EDMS update passed 34 targeted backend tests, including repeatable demo seeding, approval of the seeded review, permission-scoped registry summaries and supported list ordering. Automated browser checks cover repository search/pagination, registry overdue filtering, configuration, required metadata, linked dropdowns, project/task selection, authenticated file download and PDF preview. Layout checks cover desktop, tablet and phone widths, including reachable form buttons and no page-level horizontal overflow. Production deployment and adoption of real user files have not been performed. Production search benchmarks, arbitrary parallel workflow joins, physical destruction/certification, actual cryptographic signing, immutable storage enforcement and file-format migration remain further development or acceptance work.

The development launcher has five passing tests (`pnpm test:dev`) covering Python paths, invalid/occupied ports, coordinated shutdown and service-failure cleanup. A Windows smoke test started real Django/Vite services, compiled frontend source, checked the custom-port API proxy and confirmed both ports were released after shutdown. Linux paths are tested, but actual Linux execution remains unverified on this Windows machine.

## EDMS user flows, UI review and gap register

### Review basis and how to comment

Review date: **25 November 2026**. EDMS is used here as the short name for the ERP's **Documents & Records** module, including its electronic records management functions.

The supplied attachment matches this document's pre-review contents. This review uses that baseline and the local React/Django source listed below. Earlier chat conversations and the underlying tender/proposal PDFs are not available as evidence in this review. The inventory, gap descriptions and proposed designs below record the implementation before the gap-closure work. Consult [Gap closure status](#gap-closure-status) for the subsequent changes and validation. This remains a local review, not production acceptance or tender compliance certification.

Use a gap ID such as **UX-03** or a flow ID such as **FLOW-02** when commenting. Record the desired behaviour, responsible role and a concrete example in the [comment register](#review-comment-register). Priorities are proposals for discussion: **P1** before general user rollout, **P2** in the next usability iteration, **P3** when scale or an approved business requirement justifies the work. A priority does not mean a feature is already approved for development.

### Users, responsibilities and entry points

These are business responsibilities, not new system roles. Actual access depends on the active organization, branch, selected role, module activation and document permissions. One person may hold several responsibilities.

| User responsibility | Main work | Current entry point | Guidance needed |
| --- | --- | --- | --- |
| Reader / staff member | Find, preview and download authorized documents | Documents & Records (`/records`); linked documents in projects/tasks | Explain search scope, current version and confidentiality. |
| Author / document owner | Capture a draft, complete details, replace files and submit for approval | Repository > Capture document > document detail | Show what is missing and the next available action. Editing also needs the relevant permission and ownership, custody or an edit grant, except for organization administrators. |
| Registry officer | Record incoming/outgoing/internal correspondence, assign work and monitor deadlines | Digital registry (`/records/registry`) > document > Registry | Separate correspondence entry, document registration and response completion. |
| Receiving officer | Read assigned correspondence and handle the response | In-app assignment notification > document | Assignment creates an edit grant, but the officer still needs applicable role permissions to edit or complete the registry action. |
| Approver | Inspect the submitted file version, approve, reject, defer or delegate where eligible | Workflow approvals (`/workflows/approvals`) | Keep the file being approved, comments, stage and decision together. |
| Records officer / custodian | Declare official records, archive, review retention and manage authorized lifecycle actions | Document detail > actions / Protection | Explain the effect of declaration, retention policy and legal holds before acting. |
| Disposition requester and second officer | Request and independently approve eligible disposition | Document detail > Request / Approve disposition | Show eligibility, requester and consequences; these must be two distinct authorized officers. |
| Configuration administrator | Configure classes, fields, file plan, retention and numbering; arrange workflow/permissions | Records configuration plus existing workflow and role administration | Provide setup order, examples and a preview of the resulting capture form. |

### Baseline screen inventory before gap closure

| Screen | Current content and controls | Current handoff or limitation |
| --- | --- | --- |
| Repository | Search; filtered metric cards; All documents, Drafts, Registered, Official records and Archived tabs; table; pagination; saved searches; filter panel; Capture document | Rows open detail. Preview/download requires opening the document and its Versions tab. Search state is held in component state rather than URL parameters. |
| Capture document dialog | Title, type, department, subject, originator, keywords, data class, correspondence direction, classification, confidentiality, branch, conditional metadata and optional file | Creates a draft reference and opens detail. Sender/recipient, dates, description, custodian and retention selection require a later metadata edit when needed. Selecting a class or classification clears entered custom metadata. |
| Document detail header | Reference/version, record/approval/confidentiality badges, hold/checkout badges, four summary cards and an action panel | Opens on Metadata. Available actions vary with state and permissions; there is no consolidated readiness checklist or next-step explanation. |
| Metadata tab / edit dialog | Standard details, custom fields and reason for change; edit includes owner, custodian, class/classification controls where allowed, retention, parent and related documents | Parent and related documents use numeric IDs. Custom fields mark required values with `*`; class-specific standard requirements are not presented as a complete readiness checklist. |
| Versions tab | Version cards; signed-copy and superseded labels; uploader/date; reason; approval/extraction status; checksum; authenticated download and PDF preview | PDF preview is available. Other file types download; no side-by-side version comparison or ordinary-user extraction retry control is present. |
| Registry tab | Correspondence values and a Route / dispatch / complete dialog | Assigned officer can display as an ID; actions share one form. Correspondence controls are shown for editable drafts/registered documents outside an active review. The API restricts these movements to drafts/registered documents. |
| Links tab | Project/task links; milestone/issue IDs; purpose | Project/task selectors exist, while milestone/issue inputs require IDs. Document links display project/task IDs rather than names. No unlink control is shown here, although a DELETE API exists. |
| Protection tab | Legal holds, release, access grants and revocation, subject to permissions | Shows explicit grants and holds; it does not explain every source of effective access, such as branch sharing, project scope and workflow assignments. |
| History tab | Action, actor, timestamp and reason; expandable historical JSON snapshot | Traceability exists. A plain-language before/after comparison is absent. |
| Digital registry | Current-search totals; All correspondence, Pending, Overdue and Completed tabs; department/deadline/status columns; direction filter; CSV export; capture | Shares the capture form with the repository. No assigned-officer column or dedicated “Assigned to me” queue is present. Export is limited to 10,000 filtered entries. |
| Workflow review dialog | Summary, History and Comments; approve/reject/defer; eligible delegation entered through a user ID in Comments | Records subject data supplies no evidence attachment. Document detail links to the general approval inbox, without selecting the specific review. |
| Configuration | Data classes, Descriptors, Fields, Classifications, Retention schedules and Numbering tabs; add/edit dialogs | Existing data-driven forms expose the configuration pieces, but no guided setup, hierarchy browser or combined template preview is present. |
| Project/task document panel | Existing linked documents; selector to link another accessible repository document; Open repository | Candidate selection fetches up to 100 documents. The linked-document query uses a paginated response without a pagination control in this panel. |

Metric cards summarize the **currently filtered, accessible results**, not all organizational records. The repository's Official records tab filters `record_status=record`; the Official records card counts both declared and archived records within the current search. Labels should explain this difference.

### Current document lifecycle and approval flow — FLOW-01

The implementation maintains separate record and approval states. Approval can run on a complete draft or a registered document. Registration before approval is a useful proposed operating convention, but it is not a mandatory ordering rule in the current backend. Publication is optional before declaration.

```mermaid
flowchart TD
    A[Capture draft and allocate reference] --> B[Upload file and complete required details]
    B --> C[Register document]
    B --> D[Submit complete draft for approval]
    C --> R{Already approved?}
    R -->|No| E[Submit registered document for approval]
    R -->|Yes| J[Ready for declaration]
    D --> F[Review the submitted version]
    E --> F
    F -->|Rejected| G[Correct details or upload revised version]
    G --> B
    F -->|All required stages complete| H[Approved version]
    H --> I{Document registered?}
    I -->|No| C
    I -->|Yes| J
    J --> K[Optional internal publication]
    J --> L[Declare official record]
    K --> L
    L --> M[Optional archive]
    L --> N{Disposition eligible?}
    M --> N
    N -->|Expired disposal policy and no hold| O[First officer requests disposition]
    O --> P[Different authorized officer approves]
    P --> Q[Disposed: downloads blocked, bytes and evidence retained]
```

If an already approved draft is registered, registration preserves its approval state; it can proceed to declaration without a second review unless details or the file change. The diagram shows available paths, not automatic navigation or automatic lifecycle actions. Deferral pauses review until it is resumed. Each sequential stage must meet its configured single/all-members/quorum requirement.

| Step | Current user action and result | Rule or recovery path |
| --- | --- | --- |
| 1. Capture | Repository > Capture document; enter title and available details; optionally upload; save | Allocates the permanent reference. A reference alone does not mean registered or approved. A draft without a file has version 0. |
| 2. Complete | Detail > Edit metadata and/or Upload new version | Complete class requirements and add a nonempty file. Current default upload maximum is 20 MiB. Duplicate bytes in the same document, or another visible document, are rejected. |
| 3. Register | Register > enter reason > Save changes | Requires register permission, edit access, a draft, a file and complete mandatory fields. Records the registration time and applicable registration-based retention. |
| 4. Submit | Forward for approval, when the server confirms an applicable binding and submission permission | Requires complete details/file and check-in. A missing binding or unsuccessful requirement lookup can leave no button and no explanatory message. |
| 5. Review | Approver opens the workflow inbox and review dialog | Approval is pinned to the submitted version. Metadata/file changes are blocked during review. Rejection allows correction and resubmission; successful votes advance the configured stages. |
| 6. Revise if needed | Correct metadata or upload another version, with a reason | Both metadata edits and file replacement reset the document approval state to draft. Upload preserves previous versions and clears checkout. Check-in alone releases the checkout without uploading a replacement. |
| 7. Publish / declare | Registered, approved document: optionally Publish; authorized officer selects Declare record | Publication changes an internal workflow state. Declaration requires declaration permission and check-in; it freezes the official record's metadata/template and retention policy in history. Ordinary edits/replacement then stop. |
| 8. Retain / archive | Review retention information; optionally Archive the declared record | Archiving is a protected repository state. A legal hold blocks disposition; releasing one hold does not release any other active holds. |
| 9. Dispose | Eligible officer requests; a different authorized officer approves | Requires the declared disposal policy, expired retention and no active hold. Requesting also requires edit access. No automatic disposal or physical file destruction occurs. |

Keep three concepts visible in the UI: **record status** (draft/registered/official/archived/disposition), **approval status** (draft/in review/rejected/approved/published), and **protection** (confidentiality/hold/checkout). A single progress bar cannot accurately replace all three.

### Current correspondence flow — FLOW-02

```mermaid
flowchart LR
    A[Capture with incoming, outgoing or internal direction] --> B[Document detail]
    B --> C[Complete correspondence details]
    C --> D[Registry: route to officer and department with due date]
    D --> E[Officer receives in-app notification and access grant]
    E --> F[Handle correspondence and record reason]
    F --> G{Outgoing dispatch?}
    G -->|Yes| H[Record dispatch timestamp]
    G -->|No| I[Record completion]
    H --> I
    D --> J[Monitor pending and overdue register]
    I --> K[Completed register and movement history]
```

Incoming: select Incoming during capture, then add sender/received date through Edit metadata, route to an officer, set the deadline and record completion when handled. Outgoing: select Outgoing, complete recipient/details, arrange any required approval, record dispatch, then completion. Internal: select Internal and route between officers/departments; dispatch is restricted to outgoing correspondence. Existing repository documents can also acquire a registry entry through the Registry action.

**Document registration, correspondence entry, dispatch and completion are separate events.** Correspondence movements do not automatically register, approve or declare the document. Dispatch records a timestamp; it does not send an email or deliver the file. Completion records closure and a reason; there is no dedicated response-document field in this dialog. Resolve correspondence before declaration/archival, because registry movements require draft/registered record status. The UI also hides the registry movement button during active review. Confirm this operating sequence with registry staff before rollout.

### Current project and configuration flows — FLOW-03 and FLOW-04

**FLOW-03 — Project/task evidence:** upload through the existing project/task attachments screen to create a private repository-backed file, or use Repository documents in the project/task detail to link an existing accessible document. From document detail, Link project context selects an authorized project/task and a purpose. Linking reuses the document and its version history; it does not approve or declare it. Project-only file access follows project/task scope unless another explicit access basis applies. Removing an attachment listing retains the central repository file. Existing public attachments need the separate adoption process described in Rollout.

**FLOW-04 — Administrator setup:** enable the organization module and assign role permissions; configure approved retention schedules and descriptors; create parent/child data classes and bind their fields/standard requirements; build classification nodes and class defaults; configure numbering; configure and publish the approval workflow and bind `records` / `document` / `submit` in workflow administration. Test the resulting form, reference, permissions and complete lifecycle with ordinary users before rollout. Configuration currently spans records, subscription, role and workflow administration; no single setup assistant connects these steps.

### Proposed user experience for discussion

The following is a proposed design, not an account of existing controls. Reuse the shared ERP shell, listing components, status badges and authenticated PDF viewer already present.

1. **Start from the user's work.** Keep Repository and Correspondence as clear destinations. Add permission-filtered views for My drafts, Assigned correspondence, Awaiting my approval and Records due for review. Preserve filters/page/tab in navigation. Counts and queues must use the same access rules as detail/download.
2. **Use progressive capture.** Start with file/title and a clearly explained document template. Show class-specific required details next; expose correspondence-specific fields when a direction is selected; put optional administration fields in an expandable section. Offer Save draft, then Review before registration. Saving an incomplete draft remains valid.
3. **Make the document page answer “What do I do next?”** Show a current-file preview or clear download fallback, a concise summary, readiness blockers and one primary action for the user's current responsibility. Keep secondary actions grouped and provide reasons for unavailable actions. Preserve separate approval and record states.
4. **Keep review beside evidence.** Open the exact approval item from the document. Present the pinned version, relevant details, stage, vote progress and comments beside Approve / Reject / Defer. Offer delegation only when eligible and select the officer by name. Use authenticated file retrieval.
5. **Make correspondence a work queue.** Show reference, sender/recipient, direction, assigned officer/department, deadline and response status. Provide distinct Assign / Record dispatch / Complete actions with the fields and explanation each needs. Link response documents by reference/title if the business requires them.
6. **Explain controlled actions.** Confirm declaration with its metadata/version/policy summary. Show disposition eligibility and first/second officer identities. Use action-specific verbs and success messages. Never describe internal publication as internet publication or controlled disposition as certified destruction.

Proposed desktop document layout:

```text
Documents & Records > Search results > DOC/2026/00042
Contract title                         Record: Registered | Approval: Draft
Version 2 | Owner: Jane | Confidentiality: Confidential

[ Current file preview / download ]   [ Next step: Complete details       ]
[ File name and version           ]   [ Missing: Contract number         ]
[ PDF viewer or format fallback   ]   [ Primary action: Complete details ]
                                     [ Access / hold / checkout summary ]

Overview | Versions | Correspondence | Links | Access & holds | History
```

On phones, stack the next-step summary and file controls, keep the main action reachable and use a compact tab menu. Keyboard users must be able to navigate dialogs, selects, tabs and PDF controls, see focus and reach the first invalid field. These require fresh accessibility and device checks; prior no-overflow checks alone do not establish accessibility.

Proposed language to validate with users:

| Existing wording | Proposed wording / explanation |
| --- | --- |
| Capture document | Add document; save action: Save draft |
| Data class | Document template; helper: determines required details |
| Descriptor / Fields | Metadata field / Template fields in configuration |
| Classification | File plan location; display the full hierarchy path |
| Register | Register document; helper: confirms required details and registration date |
| Forward for approval | Submit for approval; show the expected next reviewer/stage when known |
| Publish | Publish internally; helper: does not publish to the internet |
| Declare record | Declare official record; helper: locks the approved file and details |
| Signed copy | Signed copy — uploaded label; signature not verified |
| Request / Approve disposition | Keep records terminology, with helper text: downloads will be blocked; physical destruction is not performed |
| Save changes in action dialogs | Register document / Declare official record / Grant access / Record dispatch, matching the actual action |

### Usability gaps and proposed acceptance criteria

These are the original findings from source inspection. The criteria define the intended outcomes. Their subsequent implementation and validation are recorded in the closure matrix below. Evidence keys link to the source locations at the end of this section.

| ID / priority | Current gap and user impact | Proposed improvement and acceptance criterion | Evidence |
| --- | --- | --- | --- |
| UX-01 / P1 | The document page distributes state and actions across badges, cards and tabs; no consolidated explanation of the next step or blockers exists. | Show a role-aware next step and blocker list. A draft missing a file or required value explains both and links directly to the relevant control; the server remains authoritative. | S1, S2, S6 |
| UX-02 / P1 | Capture omits several standard fields that a template may require, forcing a second edit. Only title has native required validation in the standard capture fields. | Resolve standard and custom requirements before registration/submission; show inline errors and an error summary. Contracts and Correspondence can be completed without discovering omitted fields only after a failed action. | S1, S2, S3, S6 |
| UX-03 / P1 | Records workflow summaries supply `attachments: []`; the review dialog cannot inspect the submitted file through its evidence controls. Document detail opens a general inbox. | Add authenticated preview/download of the pinned version and a link to its exact review. The approver can inspect the submitted bytes and decide without searching the repository again. | S2, S4, S7 |
| UX-04 / P1 | Parent/related documents, milestones, issues and delegation require IDs; some registry/link values display IDs. | Replace IDs with permission-filtered searchable selectors and meaningful labels. A user can choose an authorized document/officer/work item by name/reference and see the selected label after saving. | S2, S4 |
| UX-05 / P1 | Required custom values use an asterisk, but errors primarily appear as request-level toasts. No combined file/metadata/workflow readiness check is displayed. | Keep entered values after errors, focus an error summary and link errors to labelled fields. An unsuccessful Register action identifies exactly what to correct without losing the draft. | S1, S2, S3 |
| UX-06 / P1 | Publish, Declare record and Signed copy need explanation; most action dialogs end with generic Save changes / Document updated messages. | Use the agreed wording above, action-specific buttons and a consequence summary. Declaration explicitly identifies the version being locked; disposition explicitly states the retrieval/physical-destruction limits. | S2, S5, S6 |
| UX-07 / P1 | Workflow submission can disappear when no binding exists or the requirement request fails, leaving the user without a recovery path. | Distinguish not configured, insufficient permission, loading and failed lookup without exposing protected data. Provide retry or an administrator-facing setup instruction. | S8 |
| UX-08 / P1 | Disposition buttons are based on broad permission/state checks; expiry, policy, active hold and second-officer restrictions are mostly enforced after submission. | Display eligibility and specific blockers before confirmation, requester identity and second-officer requirement. A held/ineligible record cannot be presented as ready for disposition. | S2, S5 |
| UX-09 / P1 | Capture/class changes clear custom metadata; no dirty-form warning is present in the records capture/edit dialogs. Upload controls do not explain size/progress before submission. | Warn before discarding values or closing dirty forms, preserve compatible values when changing templates, show file name/size and upload progress. Test cancellation, failed requests and slow connections. | S1, S2, S6 |
| UX-10 / P2 | Registry rows omit the assigned officer; routing, dispatch and completion share one form; no personal queue exists. Completion has no dedicated response-document link. | Add Assigned to me, officer names and distinct action forms. Confirm whether a linked response is required; when required, select it by reference/title before completion. | S1, S2, S5 |
| UX-11 / P2 | List filters/page and detail tab are local state. Returning to Repository does not encode the prior context in the route. Search changes issue queries as the user types. | Preserve URL/back-navigation context and add a short search debounce with loading feedback. Opening a document and returning restores the same search, tab and page. | S1, S2, S3 |
| UX-12 / P2 | API supports classification, workflow, project/task/milestone/issue filters, but the repository filter panel exposes only a subset. “From / To” filter capture dates without saying so. Saved-search deletion exists only in the API. | Add named date basis and relevant selectors, visible filter chips and saved-search management. Document which filters apply to metrics and exports. A user can remove an obsolete saved search. | S1, S5 |
| UX-13 / P2 | History exposes snapshots as JSON; access shows explicit grants without a complete explanation of effective visibility. | Add readable changed-field history and an authorized “Why can this person access it?” summary covering sharing, project, assignment and explicit grants. Revoking one grant must not misleadingly imply every access basis is removed. | S2, S6, S9 |
| UX-14 / P2 | Configuration uses separate flat lists with no combined form preview or inheritance/path browser. Editing a binding with several API-defined conditions loads only the first condition. | Add setup guidance, inherited/overridden badges, hierarchy paths and template preview. Preserve all existing conditions or block a lossy edit with a clear explanation; saving an unchanged multi-condition binding must not remove conditions. | S3, S10 |
| UX-15 / P2 | Project/task link candidates are capped at 100; the linked-record panel has no pagination; detail has no unlink button although an API exists. | Provide server-side search/pagination and a permission/state-aware unlink action with confirmation. Documents beyond the first page remain findable and unlinking preserves the repository record/file. | S2, S5, S11 |
| UX-16 / P2 | Versions show raw extraction states without an ordinary-user recovery path. Pending/failed indexing can make content search appear incomplete. | Explain “Text search pending / unavailable” and offer an authorized retry/support path. A failed extraction leaves file retrieval available where permitted and the user can understand why content search misses it. | S2, S12 |
| UX-17 / P1 validation | Prior layout reports cover several widths; this review has not verified keyboard, screen reader, focus, contrast or real-user task completion. | Run the review scenarios below on desktop/mobile with keyboard and assistive technology. Publish findings separately from the existing layout/test reports. | S1–S4; validation required |

### Functional and operational gaps beyond interface changes

These limitations are already recorded in the implementation baseline. Confirm their business necessity before treating them as development commitments; clearer UI wording alone will not supply them.

| ID | Gap / boundary | Decision needed |
| --- | --- | --- |
| CAP-01 | Search uses database filtering; no dedicated relevance index. OCR is bounded and mixed scanned/text PDFs can remain partially unrecognized. | Agree representative document volumes, file samples, search success cases and response-time targets before selecting further indexing/OCR work. |
| CAP-02 | Sequential approval and group votes exist; arbitrary parallel branches with a join do not. | Supply an actual approval example that needs parallel work and define the join/rejection rules. |
| CAP-03 | Signed-copy markers do not verify signatures; malware quarantine is not implemented. | Agree required signature verification and file inspection processes with the organization's IT/records owners. |
| CAP-04 | Disposition blocks downloads but retains bytes; certified destruction reports are absent. | Define the authorized destruction process and required evidence if physical destruction is in scope. |
| CAP-05 | Archival uses repository state; WORM/object lock, cold storage, preservation certification and format migration are absent. | Agree preservation/storage obligations and restoration expectations before production use. |
| CAP-06 | Batch capture, scanner-driven intake and document comparison controls are not present in the reviewed records screens. | Confirm intake volumes and priority: single-file capture may be sufficient initially; high-volume registry intake needs its own design and error/retry rules. |
| CAP-07 | Module/role setup, approved retention policies, production deployment, real-file adoption and PostgreSQL concurrency/restore acceptance remain rollout work. | Assign operational owners and record staging evidence; prior local SQLite/browser results do not close these items. |
| CAP-08 | Correspondence dispatch/completion records events; no integrated sending or dedicated reply chain is shown in the reviewed registry flow. | Confirm whether users need delivery integration, proof of dispatch and linked response threads, or only a correspondence register. |

### Suggested delivery order

| Stage | Proposed scope | Review exit condition |
| --- | --- | --- |
| 1. Make the core journey clear | UX-01–09 and UX-17: complete capture, readiness, evidence during review, named selectors, clear lifecycle language and safe recovery | An ordinary author and a different approver complete capture > registration > approval > declaration, including one correction, without administrator coaching. No permission or lifecycle checks are weakened. |
| 2. Improve daily work | UX-10–16: registry queue, navigation/search, readable history/access, setup preview, complete link selection and indexing feedback | Registry and project staff complete the representative scenarios below and can explain ownership, deadlines, search results and access. |
| 3. Address agreed scale and policy needs | Selected CAP items after business decisions | Each selected capability has an owner, approved requirement, representative data and measurable acceptance criteria. |

### Review workshop and acceptance scenarios

Use a disposable test organization and files. The `EDMS-DEMO` examples above can support the workshop, but record actual results here; do not assume that existing test reports establish ease of use. Include ordinary selected roles, two organizations and two distinct disposition officers. For each scenario record completion, time, navigation errors, assistance, participant comments and device/access method. Set acceptable task times with users after observing the baseline.

| ID | Scenario | Expected outcome / observation |
| --- | --- | --- |
| UAT-01 | A first-time author captures a Contracts draft, initially omitting Contract number and the file, then registers it. | Draft save succeeds; registration explains both blockers; corrections preserve entered details and produce a registered document with the original reference. |
| UAT-02 | Choose Kenya/Nairobi, change to Uganda, then reconsider the document template. | Linked Office clears appropriately and only valid Uganda choices remain. Template-change behaviour and any loss of entered values are clear. |
| UAT-03 | Submit version 1; another officer reviews it, rejects with a reason; author uploads version 2 and resubmits. | Approver can identify and inspect the exact reviewed version; edits are blocked during review; history preserves the correction and the new review is pinned to version 2. Track the current evidence-preview gap as UX-03. |
| UAT-04 | An unvoted single-stage review is delegated; repeat using a stage already voted on or requiring multiple votes. | Eligible delegation uses an identifiable colleague and reason; ineligible delegation is explained and blocked. |
| UAT-05 | Register and approve a document, optionally publish internally, then declare it. | User understands the separate states and declaration effect. The approved version/metadata remain protected; publication does not expose a public file URL. |
| UAT-06 | Capture incoming correspondence, add sender/date, assign an ordinary receiving officer and set an overdue deadline; officer records completion. | Assignment notification opens the right document. Required role permissions are available, pending/overdue/completed counts follow filters, and the movement reason is visible in history. |
| UAT-07 | Process outgoing correspondence through review, dispatch and completion before declaration. | Dispatch is available only for outgoing entries; users understand it records an event and does not deliver the file. Assess whether a linked response/proof is needed. |
| UAT-08 | Link a project/task document beyond the first candidate page, follow it from both directions, then unlink while editable. | Selection is complete and permission-filtered; names are understandable; central files survive unlinking. Track current limitations as UX-15. |
| UAT-09 | Review an expired disposal-policy record with a hold, release the hold, request disposition and attempt approval by the same officer and a different officer. | Hold and same-officer approval block progress; the second authorized officer can approve when eligible; subsequent download is blocked and history remains. |
| UAT-10 | Search, filter, save a search, open a result, return and export a filtered registry. Try pending/failed extracted text. | Context is preserved in the proposed flow; counts/export match visible scope; extraction limitations are explained. Track current gaps against UX-11, UX-12 and UX-16. |
| UAT-11 | Switch organization/branch/selected role; open an unauthorized or stale document link; try authenticated preview/download. | Access follows current scope, no protected content leaks through selectors, counts or caches, and recovery messaging is understandable. |
| UAT-12 | Repeat capture, review and declaration on a phone and keyboard-only desktop; simulate a failed save and a conflicting metadata revision. | Buttons/focus/errors remain reachable, unsaved work is handled deliberately and the conflict recovery avoids overwriting another user's changes. |

### Review comment register

Add one row per issue or decision; keep gap IDs stable so comments can become implementation tasks. Suggested status values: Open, Agreed, Deferred, Implemented, Verified. Mark Verified only with recorded evidence.

| Comment ID | Flow / gap | Reviewer / business role | Observed problem or decision | Proposed behaviour / example | Priority | Owner | Status / evidence |
| --- | --- | --- | --- | --- | --- | --- | --- |
| C-01 | FLOW-01 | To assign | Should registration normally precede submission, while retaining the supported draft-approval path? | Agree the default journey and any exception; then align labels/help. | To agree | To assign | Open |
| C-02 | UX-02 | To assign | Which fields should ordinary staff see first for each template? | Provide one completed Contract, incoming letter and internal memo as examples. | To agree | To assign | Open |
| C-03 | FLOW-02 / UX-10 | To assign | What counts as completing correspondence? | Agree reply-document, dispatch evidence and officer permission requirements. | To agree | To assign | Open |
| C-04 | UX-06 | To assign | Which terms do users understand for template, registration and declaration? | Validate the proposed wording using UAT-01 and UAT-05. | To agree | To assign | Open |
| C-05 | UX-03 / UX-17 | To assign | Can an approver inspect the right file and finish review without help on desktop/mobile? | Record baseline steps, then verify the proposed evidence review flow. | P1 proposed | To assign | Open |
| C-06 | CAP-01 / CAP-06 | To assign | What are expected daily intake, file sizes, search volumes and scanner needs? | Provide representative workload and acceptable task/search times. | To agree | To assign | Open |

### Source evidence for this review

| Key | Local source | Review coverage |
| --- | --- | --- |
| S1 | [workspace.tsx](../artifacts/erp-ui/src/pages/records/workspace.tsx) | Repository, registry, capture, metrics, filters and saved searches. |
| S2 | [detail.tsx](../artifacts/erp-ui/src/pages/records/detail.tsx) | Detail tabs, state-based actions, dialogs, preview, IDs and history. |
| S3 | [shared.tsx](../artifacts/erp-ui/src/pages/records/shared.tsx) | Metadata inputs, conditional/linked choices and scoped query keys. |
| S4 | [approvals.tsx](../artifacts/erp-ui/src/pages/workflow/approvals.tsx) | Review dialog, evidence controls and delegation. |
| S5 | [records/views.py](../backend/Platform_API/modules/records/views.py) | Document/registry actions, filter support, reports, link and saved-search APIs. |
| S6 | [services.py](../backend/SL_Records/services.py), [metadata.py](../backend/SL_Records/metadata.py) | Registration/submission checks, mutation restrictions, versions, retention and history. |
| S7 | [platform/views.py](../backend/Platform_API/modules/platform/views.py) | Records review subject with empty attachments, submission and approval integration. |
| S8 | [workflow-forward-button.tsx](../artifacts/erp-ui/src/components/workflow/workflow-forward-button.tsx) | Requirement lookup, submission visibility and feedback. |
| S9 | [access.py](../backend/SL_Records/access.py) | Visibility and edit-access sources. |
| S10 | [configuration.tsx](../artifacts/erp-ui/src/pages/records/configuration.tsx) | Configuration tabs, requirements, conditions and form editing. |
| S11 | [linked-records.tsx](../artifacts/erp-ui/src/pages/records/linked-records.tsx) | Project/task linked-document panel and candidate fetching. |
| S12 | [indexing.py](../backend/SL_Records/indexing.py), [tasks.py](../backend/SL_Records/tasks.py) | Extraction limits/status and reminders. |
| S13 | [experience.py](../backend/SL_Records/experience.py), [experience_views.py](../backend/Platform_API/modules/records/experience_views.py) | Readiness, scoped selectors, access explanations, comparison and exports. |
| S14 | [inspection.py](../backend/SL_Records/inspection.py), [preservation.py](../backend/SL_Records/preservation.py), [search.py](../backend/SL_Records/search.py) | Optional inspection, private packages and full-text indexing. |
| S15 | [experience.tsx](../artifacts/erp-ui/src/pages/records/experience.tsx), [batch-capture.tsx](../artifacts/erp-ui/src/pages/records/batch-capture.tsx) | Shared form recovery, named choices, unsaved-state handling and intake. |
| S16 | [test_experience.py](../backend/SL_Records/test_experience.py), [test-records-usability.mjs](../scripts/test-records-usability.mjs) | Regression and isolated browser acceptance checks. |
| S17 | [workflow-registry.tsx](../artifacts/erp-ui/src/pages/platform/workflow-registry.tsx) | Records workflow selection, named officers and preserved group requirements. |

## Gap closure status

### Local implementation and remaining decisions

The user authorized implementation of the review gaps. The local usability work is implemented, together with indexed search, improved OCR, batch capture, version comparison, response links, inspection hooks and preservation/disposition evidence exports. This is **not a declaration that every capability or production acceptance item is closed**. The matrix below distinguishes implemented controls from configuration, independent acceptance and capabilities that remain absent.

The normal local database was confirmed to be `backend/dev.sqlite3`. It was backed up under `output/records-acceptance/pre-gap-update.sqlite3` before applying additive migrations `SL_Records.0003` through `0006`; the demo organization's search index was rebuilt. Browser acceptance uses a separate database and private-file copy under `output/records-acceptance/`, served on ports 8082/5175. Test workflow actions and captures were performed only against that copy. No production deployment, cloud provisioning, paid-module activation on the original database, Git commit or push was performed.

### Usability closure matrix

| Gap | Local result | Validation / remaining acceptance |
| --- | --- | --- |
| UX-01 | Document detail now supplies a next-step summary, registration/submission blockers, file controls and disposition eligibility. | API tests cover missing standard/custom values and file together; browser capture/registration exercises recovery. |
| UX-02 | Capture exposes all configurable standard requirements, including correspondence fields, dates, custodian and retention. Optional details are progressively disclosed; incomplete drafts remain valid. | Browser test saves an incomplete Contracts draft, completes its file and required metadata, then registers the same reference. |
| UX-03 | Review subjects include authenticated retrieval of the pinned version. PDF evidence uses the protected viewer; other formats download. Document detail links to the exact inbox item. | API tests verify pinned evidence and assignment access; browser test downloads the submitted bytes and completes review/declaration. |
| UX-04 | Parent/related documents, work-item links and officers use names/reference selectors. Remote choices are searchable and paginated, and apply organization/module/permission scope. Delegation selects a named officer. | API tests cover hidden documents and foreign users. Existing grants retain named revocation choices after membership deactivation. |
| UX-05 | Forms provide persistent error summaries, field messages and links to corrections. Server readiness collects file and metadata blockers. Metadata edits pin the revision when editing begins. | Browser failure/recovery path passes; backend optimistic-update checks remain in force. Stale edits are retained until the user explicitly reloads saved details. |
| UX-06 | Buttons and confirmations distinguish internal publication, official declaration, uploaded signed-copy labels, actual inspection results and controlled disposition. | Browser declaration verifies that ordinary edit controls disappear. Physical destruction is explicitly excluded from disposition wording. |
| UX-07 | Approval setup distinguishes loading, request failure, missing binding and insufficient submission permission. Repository document is now offered in Workflow Center. | The existing workflow requirement/submission permissions remain authoritative. The setup guide links to workflow administration. |
| UX-08 | Disposition shows policy/expiry/hold blockers and requester identity before submission; unavailable disposition buttons are disabled. | Existing and new backend tests cover holds, expiry and the distinct second officer. |
| UX-09 | Record forms use bounded modal dialogs, track unsaved changes in the workspace and warn before discard. Template changes retain compatible values with advance explanation. Uploads show file size and progress. | Browser tests verify keyboard cancellation preserves values and each close attempt produces one discard confirmation. Batch retry does not repeat successful uploads. |
| UX-10 | Registry lists identify the assigned officer. Assignment, dispatch and completion have separate entry actions; completion can link a response document and dispatch can record method/tracking evidence. Assigned correspondence has a personal filter. | API tests cover response-document visibility, dispatch evidence in history and shared list/export filtering. Mandatory reply rules and actual sending remain business/integration decisions. |
| UX-11 | Search, filters and pagination are encoded in the list URL; detail preserves the return URL and active tab. Search is debounced. Inactive workspace tabs do not fetch record data or display record/review modals over the active tab. | Browser return-navigation and exact-review checks pass. A toolbar overlap found during visual review was fixed by wrapping controls and actions. |
| UX-12 | Filters include approval, file-plan location, work items and a named date basis. Active filters can be removed individually; saved searches can be deleted. Search relevance is available as a sort. | API tests confirm personal/date filters apply to counts and CSV export; browser tests cover search and pagination. |
| UX-13 | History includes readable changes and captured owner/template labels alongside the original snapshots. Authorized officers can inspect a named user's effective access bases. Revocation does not imply removal of other bases. | Access explanations are permission-protected. Grants can be revoked after a recipient's membership is disabled. |
| UX-14 | Configuration includes setup guidance, file-plan paths and an inherited template preview. Binding forms retain and edit multiple conditions; unchanged value types are preserved. Numeric conditions handle equivalent legacy string values. | Inheritance/conditional validation remains covered by backend tests; browser template preview passes. |
| UX-15 | Project/task panels paginate linked documents and search all permitted candidates through the choices API. Editable records expose unlink with a retention explanation. | Existing project preservation/access tests remain applicable. The full regression run exposed and prompted a compatibility fix for repeated legacy task uploads with identical bytes. |
| UX-16 | Versions explain pending, partial, unsupported and failed extraction. Authorized editors can queue extraction/inspection again. Mixed PDFs retain embedded text and OCR missing-text pages within limits. | Backend tests cover mixed-page OCR and extraction failures. Partial extraction remains visible and retryable rather than silently implying complete content search. |
| UX-17 | Automated browser checks cover the core lifecycle, named selectors, keyboard focus, cancellation, authenticated evidence, PDF rendering and viewport bounds at five sizes. | **Human acceptance remains open:** representative staff, real assistive-technology sessions, organization branding/contrast review and workload-based task-time targets require independent sign-off. Automated checks are not a screen-reader certification. |

### Capability closure matrix

| Gap | Implemented locally | Still open |
| --- | --- | --- |
| CAP-01 | A current-document search table supports SQLite FTS5 and PostgreSQL GIN full-text search, ranked results and an explicit rebuild command. Unindexed legacy records retain a fallback search. Mixed PDFs OCR missing-text pages; embedded text is retained when OCR is only partial. | Production-volume benchmarks and PostgreSQL execution/concurrency acceptance. Local PostgreSQL authentication failed; no credentials or server authentication settings were changed. |
| CAP-02 | Workflow Center now exposes repository documents, named single officers, any-one/all-members/quorum group approvals and distinct vote requirements. Existing approval modes are preserved when editing. | **Arbitrary branches with separate paths that split and rejoin are not implemented.** For the initial process, one group stage can require both Legal and Finance votes before a final stage. A graph engine remains separate development, not a completed closure. |
| CAP-03 | Optional local ClamAV-compatible scanning quarantines detected files from retrieval, comparison, registration and preview. Optional offline PDF validation uses configured trust roots and embedded revocation evidence. Required checks fail closed when unavailable. | Install/update an actual scanner, supply approved certificates and define reinspection/revocation policy. Results reflect the inspection time; they are not continuous PKI monitoring. No external signing provider is connected. |
| CAP-04 | Authorized officers can export disposition events/policy/holds as evidence. Retrieval stays blocked after disposition. | Approved physical destruction process and certified destruction reports. No bytes are physically destroyed by these changes. |
| CAP-05 | Authenticated preservation ZIPs contain version files, metadata/history and SHA-256 manifests; a command verifies package contents without extracting them. Private storage can use a configured Django backend. | Actual immutable/object-lock storage, cold storage, format migration and independent preservation certification remain absent until selected, implemented/configured and tested. A manifest is not an authenticity certificate or WORM enforcement. |
| CAP-06 | Multi-file draft intake supports file selection and camera capture on supported phones, per-file titles/results, partial failure and retry. Extracted version text can be compared with explicit truncation/formatting limits. | Hardware-specific desktop scanner integration, side-by-side rendered document comparison and representative bulk-intake performance acceptance. |
| CAP-07 | Local migrations were backed up/applied and browser testing uses an isolated copy. The private archive verification path is implemented. Local SQLite uses a 30-second busy timeout and, on Django 5.1+, immediate write transactions to avoid lock upgrades during concurrent approval/audit requests. | Approved organization policies, staging/production target, production backup/restore acceptance, real-file adoption and PostgreSQL row-lock testing. No original subscriptions were changed. |
| CAP-08 | Correspondence can record dispatch method/reference and an authorized linked response document; those values are included in history. | Actual email/courier delivery integration and independently verified proof of delivery. Recording dispatch does not transmit correspondence. |

### Recommended starting options

The user was unsure which infrastructure/policy options to choose. The working default is **local staging, existing private file storage and backups**, with physical destruction and mandatory signing/scan policies left inactive. No retention duration, paid provider or irreversible storage lock has been selected on the user's behalf.

| Decision | Starting option | Later option / requirement |
| --- | --- | --- |
| Hosting | Test the current Django/React stack locally, then use a separate staging VM/Docker deployment. | Deploy to the organization's approved production host after acceptance. The repository's existing vCloud/deployment configuration is not evidence of a completed deployment. |
| Private storage | Continue private files plus coordinated database/file backups and restore exercises. | [Amazon S3 Object Lock](https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lock.html) offers governance/compliance retention modes with versioning. [Azure immutable Blob Storage](https://learn.microsoft.com/en-us/azure/storage/blobs/immutable-storage-overview) supports time-based retention and legal holds. Configure the chosen service and its private storage driver only after approval; current local storage does not provide these protections. |
| Signatures | Keep uploaded signed-copy labels separate from verification. Use the local verifier once the organization supplies trusted PEM/DER certificates. | Choose an organization CA or a managed signing service if actual signing is required. [pyHanko validation documentation](https://docs.pyhanko.eu/en/latest/lib-guide/validation/general-api.html) explains trust roots and validation contexts; the implementation uses the repository's installed API and does not send files online. |
| Retention/destruction | Retain files; use test schedules only for demonstrations. | Records/legal owners must approve schedules by document type, hold rules and the destruction process. No legally approved periods have been inferred. |
| Approvals | Use sequential stages, with multiple reviewers in one all-members/quorum stage when needed. | Confirm a concrete multi-branch process before commissioning arbitrary fork/join execution. |
| Dispatch | Record method/tracking reference and a linked response. | Select and authorize a delivery service and define what qualifies as delivery evidence before connecting actual transmission. |

### New operations and endpoints

Apply the normal migration command before running the updated code against an existing database. `0003` adds response/dispatch evidence; `0004` adds the search model; `0005` creates backend-specific full-text indexes; `0006` adds version inspection reports. Search index content is excluded from generic audit snapshots, like other protected record content.

```sh
python manage.py migrate
python manage.py rebuild_records_search --tenant <organization-code>
python manage.py index_records --tenant <organization-code> --limit 25 --retry
python manage.py verify_records_package <downloaded-preservation-package.zip>
```

The indexing worker performs private inspection before extraction for queued versions. Set `RECORDS_CLAMD_HOST` and `RECORDS_CLAMD_PORT` for a private ClamAV daemon, or `RECORDS_MALWARE_SCANNER` for a local ClamAV-compatible executable. The daemon takes precedence when both are configured. Only inspection status is retained; scanner output and document bytes are not logged. Scans have a bounded size and deadline. A scanner failure never produces a Clean result. Configure `RECORDS_SIGNATURE_TRUST_ROOTS` with comma-separated approved certificate paths, and optional `RECORDS_REQUIRE_MALWARE_SCAN` / `RECORDS_REQUIRE_VALID_SIGNATURE` only after prerequisites are operational. The defaults do not claim that files were scanned or signatures verified. Non-PDF files show signature verification as Not Applicable; unsigned PDFs show Unsigned. Signed PDFs still require the approved roots and offline revocation evidence to be reported Verified. `RECORDS_STORAGE_CLASS` and JSON `RECORDS_STORAGE_OPTIONS` select an installed private Django storage backend; installing/configuring a cloud driver and enforcing object retention remain deployment work. Keep `RECORDS_STORAGE_ROOT` outside public media for the default filesystem backend.

For local Windows development, start `docker compose --project-name sl-erp-file-safety -f deployment/docker/compose.file-safety-local.yml up -d`. This binds ClamD to loopback only. Set `RECORDS_CLAMD_HOST=127.0.0.1`, `RECORDS_CLAMD_PORT=3310` and `RECORDS_REQUIRE_MALWARE_SCAN=true` in `backend/.env`, then restart with `node scripts/dev.mjs`. The shared launcher starts the local inspection worker when a scanner is configured. It processes new uploads and **Check file safety** requests without requiring local Celery/Redis. Refresh the Versions panel after inspection. Recheck existing files with `python backend/manage.py inspect_records --tenant <organization-code> --limit 100`; repeat for further batches, or use `--all` to include previously inspected files. This changes inspection/search metadata, not saved file bytes. Infected files remain quarantined and required checks block downloads/registration while a clean result is unavailable.

Standalone Docker exports include the optional `deployment/products/compose.file-safety.yml` overlay. Provision and test that service before enabling the required policy on a client. Add it to the installation's operator-managed Compose configuration together with its existing overlays, and keep it in subsequent update commands. No scanner port is published. Allow approximately 4 GiB RAM for ClamAV and retain its definition volume. Production uses the existing Celery worker/Beat records-indexing schedule, rather than the local development worker. This overlay is not automatically activated by publishing a source ZIP; KSB activation needs operator setup alongside the administrator-approved application update.

| API addition | Purpose |
| --- | --- |
| `/api/records/choices/<kind>/` | Search/page authorized document, user, project, task, milestone or issue choices; resolve selected labels without exposing hidden names. |
| Document detail response | Resolved standard requirements, readiness, classification path, current accessible relation labels, access summary and an authorized exact review ID. |
| `/api/records/documents/<id>/access-explanation/?user=<id>` | Explain access for an organization user; requires document-access-management permission. |
| `/api/records/documents/<id>/compare/?before=<version>&after=<version>` | Bounded extracted-text differences; requires accessible, retrievable versions with complete extraction. |
| `/api/records/documents/<id>/actions/retry-extraction/` | Queue the current/failed/partial versions for inspection and extraction; requires an authorized editor and a reason. |
| `/api/records/documents/<id>/preservation-package/` | Private ZIP export with verified file checksums; blocks disposed/quarantined files and applies interactive size/history limits. |
| `/api/records/documents/<id>/disposition-report/` | Download repository disposition evidence; requires disposition permission and explicitly excludes physical destruction certification. |

PDF extraction covers at most 50 pages. Rendering/OCR of missing-text pages has a 120-second aggregate budget. Unsupported files remain downloadable when permitted; partial/failed content search is explained. Interactive comparison caps source text at 100,000 characters per version and output at 500 diff lines. Preservation export caps 100 versions, 200 MiB of file bytes and 1,000 events; larger exports use the controlled backup procedure.

Repeated uploads through legacy Projects & Tasks retain separate attachment identities even when their bytes match. That compatibility exception applies only to initial project-only capture. Ordinary repository capture and replacement retain duplicate checks, including duplicate versions of the same document.

### Validation and acceptance record

The full SQLite suite passed **770 tests** after the project-upload compatibility fix, including inspection, signature trust/tamper handling, preservation packages, response visibility and access explanations. The final targeted records suite passed **55 tests**, covering the numeric-condition and inactive-membership access-revocation changes as well. Frontend TypeScript checking and production builds pass at the recorded checkpoints; the existing sourcemap and large-bundle warnings remain. Consult the final command results for later verification rather than treating historical counts above as current certification.

`node scripts/test-records-usability.mjs` runs only against a disposable local server and an explicit test-token fixture. It passes search/return context; incomplete capture and recovery; registration; exact review and authenticated evidence download; approval/declaration; PDF rendering at 1366x900, 768x600, 390x844, 320x568 and 844x390; keyboard focus and unsaved-change handling; batch partial failure/retry; inherited template preview; and repository workflow setup with all-members/quorum controls. Screenshots and local command logs are under the ignored `output/records-acceptance/` directory. Those fixtures contain copied private data/test authentication and are not deployment artifacts; `output/` is excluded from both Git and Docker build contexts.

Business comments C-01 through C-06 remain useful for acceptance: the implementation defaults to registration before review; provides full template fields and optional response links; applies the clearer wording; and adds indexed/batch operation. These defaults are **not invented stakeholder sign-offs**. Record actual staff acceptance, production workload, retention, signature/storage provider and delivery decisions in the comment register before marking the remaining capability/operational items closed.

## EDRMS UI redesign and module coverage

### Inputs, scope and naming

This iteration implements the user's supplied **EDMS UI Audit and Redesign v2** PDF (four pages, including repository, registry and configuration screenshots) and reconciles the accompanying pasted AI conversation against the current source. The PDF was extracted and all four pages rendered for visual inspection. Its screenshots predate this iteration. The recommendations are design inputs, not evidence that every suggested capability exists or that the system meets a legal or records-management standard.

**EDRMS — Electronic Document and Records Management System** is the display name in the ERP sidebar and module catalog. Repository, Digital registry and Records configuration retain their familiar names. My workspace and Disposition & holds add clear entry points for personal work and controlled records review. Migration `SL_Records.0007_edrms_workspace_navigation` updates navigation/catalog labels without changing module activation, subscription selections, permission codenames, document references or existing routes. Run normal migrations when updating another environment.

“All modules” in this review means the EDRMS functional areas below, plus their existing workflow and project/task integrations. It does not mean redesigning Finance, HR, Inventory and every other ERP module. The shared workspace route fix is checked against those existing screens as a regression concern.

### What changed in the interface

| Audit recommendation | Updated behaviour | Practical limit |
| --- | --- | --- |
| Replace the heavy accent-colour toolbar | Repository, registry and configuration use a neutral card surface, subtle border and normal text. The primary Add action retains the organization's accent. Secondary tools remain outlined. | Existing organization branding controls the accent; the screenshot pack does not impose orange on a differently branded tenant. Other ERP modules keep their established toolbar styling. |
| Reduce stacked controls | Search, filters, primary actions and optional tools share the toolbar. Record/correspondence status has one tab row. Personal filters sit in My work; counts and saved-search management are expandable below results. | Controls wrap on smaller screens; “two rows” is a desktop design aim, not a fixed height at every phone width. Active status is shown in the tabs rather than repeated as a removable status chip. |
| Add a file-plan explorer | A 220px collapsible panel supports hierarchy expansion, location search, selection and All locations. Selecting a location includes its descendants. It opens initially on wide screens and can be shown from File plan elsewhere. | Nodes are organization configuration, not fabricated folder counts. Results retain document-level access restrictions. Choosing a location filters documents; it does not move or reclassify them. |
| Inspect documents without leaving results | Row click or the labelled eye action opens a right-hand Quick inspector with a bounded first-page PDF/image/text preview, state labels, owner, retention, file-plan path and navigation/download controls. | Other formats have a download/open fallback. Quarantine, integrity and disposition restrictions are enforced by authenticated retrieval. This is a modal drawer, so the table remains visible behind it but cannot be edited simultaneously. |
| Add contextual row actions | Open remains a direct route. The More actions menu links to versions, audit history and access/holds. The inspector exposes the exact review when the current officer is authorized. | A pending approval badge alone does not grant decision rights or create an Approve button. The workflow API still determines assignment and eligibility. |
| Split capture beside evidence | Add document shows the selected original next to metadata entry. PDF, common images and bounded text render locally. The form retains draft saving, required-field recovery and unsaved-change handling. | OCR begins after capture through the indexing worker. There is no claim of live OCR field detection or automatic acceptance of extracted metadata. Multi-file intake retains per-file results/retry. |
| Keep the current file beside document details | Detail has an inline, bounded current-file pane beside metadata, versions, correspondence, links, access and history on wide screens; panes stack on smaller screens. Full PDF controls remain available. | This is not a universal Office/CAD renderer, redaction editor or side-by-side rendered comparison engine. Text comparison remains the existing bounded comparison function. |
| Make configuration defaults easier to maintain | Data-class rows include named retention choices with a consequence confirmation and existing permission checks. The setup guide, inherited template preview and hierarchy paths remain available. | Changing a reusable default does not rewrite a declared record's captured policy. An existing record still needs individual eligibility review. |
| Calm failures and preserve work | Repository request failures use a neutral inline retry surface. Existing field errors remain specific and actionable. Query changes reuse the cached page instead of mounting another form for every filter value. | Keyboard/screen-reader and real-user acceptance remain separate from automated layout checks. Configuration and save failures still state the error clearly. |

### Functional-area coverage

Each area has an actual route or a stated capability boundary. A navigation item does not establish completeness of a feature, and naming the module EDRMS does not certify ISO 15489, Kenya Data Protection Act or public-archives compliance. Such an assessment requires the actual applicable requirements, organization policies, deployment controls and independent evidence.

| EDRMS area | Working entry point / flow | Coverage and remaining boundary |
| --- | --- | --- |
| Home and personal work | `/records/home` → My drafts / Assigned correspondence / Records due for review / workflow inbox | Permission-filtered counts and recently captured documents; searches and queue navigation. Approval counts are not invented: the tile opens the existing inbox. Storage quotas, signature-request queues, pinned folders and personalized recent-view tracking are not implemented here. |
| Capture and indexing | Repository → Add document / Add multiple documents; `/records/capture` for Scanner & OCR settings | Original preview, required-field recovery, bulk/camera intake, configurable filing/OCR profiles and private-folder intake. Local Windows WIA and Linux SANE station helpers are supplied; driver installation and physical-device acceptance remain open. Connected email ingestion and automatic metadata suggestion/verification remain absent. |
| Repository and file plan | `/records` → file-plan location / search / saved view → Quick inspector or Open | Ranked content search, authorized filters, subtree browsing, configurable visible columns, pagination and personal views. The tree represents the file plan rather than a second unmanaged file hierarchy. |
| Viewer and collaboration | `/records/:id` → Metadata / Versions / Links / History | Authenticated PDF/image/text preview, full PDF controls, protected file downloads, version history, bounded extracted-text comparison, project/task context and readable changes. Permanent redaction, annotations, in-app signing, universal Office/CAD preview and rendered comparison remain absent. |
| Workflow and routing | `/platform/workflows` to configure; `/workflows/approvals` to review | Published sequential workflow, named reviewers/groups, all-members/quorum votes, exact version evidence, comments, rejection, deferral, eligible delegation and overdue reminders. Arbitrary independent branches with split/join execution and a general drag-and-drop process designer remain absent. |
| Correspondence registry | `/records/registry` → assign / record dispatch / complete | Incoming/outgoing/internal entries, named officers, response deadlines, pending/overdue/completed queues, response-document link, dispatch method/reference, summary and CSV. No email/courier transmission, delivery confirmation service or automatic reply-thread ingestion. |
| Lifecycle, retention and holds | `/records/governance` → Retention due / Awaiting second officer / Active legal holds → inspect → document action | Scoped review queues, retention dates, declared policy, hold management, distinct second-officer controls and disposition evidence export. A due record may still be held or ineligible. No automatic destruction or physical-destruction certificate is generated. Transfer to an external archive remains an operational/integration requirement. |
| Security and access | Document → Access & holds; existing organization role administration | Active organization/branch/role checks, owner/custodian/project/workflow grants, named access controls and effective-access explanations. Separate per-classification/per-template ACL policies and redacted derivative access are not implemented. |
| Audit and preservation | Document → History / preservation package / disposition evidence; platform backups | Recorded metadata/lifecycle/configuration changes, frozen declaration snapshots, private files, integrity checks and manifest verification. The database log is not WORM-enforced. This iteration does not add a tamper-proof ledger or guarantee capture of every view, offline print, screen capture or exported-file use. |
| Administration and compliance configuration | `/records/configuration` plus existing subscriptions, roles, workflows and backups | All six existing configuration tabs, inherited fields/conditions, retention defaults, numbering, setup guidance and preview. Actual approved policy, trust roots, scanner operations, storage locks, production restore and legal acceptance remain operational work listed in CAP-03–07. |
| Project/task integration | Existing project/task detail → Repository documents or protected attachment | Searchable linking, central versions, authenticated retrieval and unlinking without deleting records. Adoption of historical public files is an explicit operational command; no files are silently migrated by this UI iteration. |

### Daily journeys after redesign

```mermaid
flowchart LR
    H[EDRMS My workspace] --> R[Repository and file plan]
    H --> C[Assigned correspondence]
    H --> A[Approval inbox]
    R --> I[Quick inspector]
    I --> D[Document workspace]
    R --> U[Preview original and save draft]
    U --> D
    D --> G[Register and submit]
    G --> A
    A --> O[Approve then declare official record]
    O --> Q[Disposition and holds review queues]
    Q --> D
```

The recommended routine remains capture → complete → register → review → declare. Supported complete-draft approval remains available. Registry assignment and response completion are separate from document registration and declaration. Retention queues help officers find work; every consequential action is checked again on the document. New queue filters use `governance=due|pending|holds`; tree filters use `classification=<id>&include_descendants=true`. Counts, search and registry exports apply the same scoped filter function.

### Review artifacts and checks

The screenshot gallery is generated from the disposable local organization, not production. It covers My workspace, repository, Quick inspector, split capture, registry, governance, configuration, document viewer and approval inbox, with additional repository/inspector views at 768px, 390px and 320px. Local screenshots and the review PDF are under `output/edrms-redesign/`; token fixtures, database copies and private bytes are excluded from deliverables. The review pack is for UI comments, not compliance certification.

The targeted backend run passes **62 tests** across records and module catalog checks, including classification-descendant scope, governance queues and the canonical EDRMS catalog name. `scripts/test-edrms-redesign.mjs` covers all new entry points, live authenticated PDF rendering, split capture, queue selection, named retention defaults and responsive bounds. The existing lifecycle browser script covers capture/recovery, exact evidence, approval/declaration, keyboard cancellation and batch retry. Shared workspace regression checks and the final TypeScript/build outcomes are recorded with the final verification results rather than inferred from older checkpoints.

Review comments can now name a screen and one concrete task, for example: “Registry / assigned incoming letter: place response due above department on a phone.” Continue using UX/CAP IDs for open acceptance and capabilities. A screenshot approval should not close the operational or legal items in the capability matrix.

Final verification for this redesign: **62 backend tests passed**; both the lifecycle and redesign browser scripts passed; TypeScript checking and the production frontend build passed. The shared workspace browser suite passed against mocked APIs across the existing project, ticketing, procurement, inventory, HR, CRM, accounting, sales, payments, weighbridge and administration screens. It checks navigation/forms/tables rather than production business acceptance in those modules. Existing sourcemap and large-bundle warnings remain. Migration `0007` was also applied to the normal local database after a fresh SQLite backup at `output/edrms-redesign/pre-redesign.sqlite3`. This iteration used disposable services on ports 8084/5177 for browser actions. No production deployment or subscription activation was performed.

The reviewed deliverables are `output/edrms-redesign/EDRMS_UI_Review.pdf` (12 pages) and `output/edrms-redesign/index.html` (screenshot gallery). The PDF was reopened, all pages rendered and the page contact sheet checked; the updated document workspace and phone inspector were also inspected at full size. The pack includes only demonstration UI screenshots and explanatory text, not token fixtures, database backups or private-file exports.

## Configurable scanners and OCR

### Connection coverage and compatibility

This update supplies scanner intake across Windows, Linux and network connections. **It does not guarantee compatibility with every scanner model.** The scanner workstation requires a supported operating-system driver/backend; the ERP server can run elsewhere. Browser users configure filing/OCR profiles under **EDRMS → Scanner & OCR** (`/records/capture`). Physical device control runs in a separately invoked local helper, not a browser USB interface or an exposed remote-control service.

| Connection | Implemented intake path | Prerequisite and boundary |
| --- | --- | --- |
| USB to Windows | Local Python helper → Windows WIA → completed PDF/TIFF → private inbox | An installed WIA-compatible scanner driver. Driver properties and an optional local settings dialog control available resolution, source and feeder settings. A TWAIN-only driver is not automatically WIA-compatible. |
| Network scanner from Windows | Same WIA helper when Windows exposes the installed network device through WIA; alternatively scanner/vendor save-to-folder | Install/configure the appropriate network driver. The helper does not assume every network device exposes WIA. |
| USB to Linux | Local helper → SANE `scanimage` → completed PDF/TIFF → private inbox | The exact device needs a supported SANE backend and OS device permissions. |
| Network scanner from Linux | SANE device identifier; eSCL/AirScan or WSD through a suitable backend such as `sane-airscan` | Configure/discover the device on that workstation. Discovery can be incomplete; a configured device ID may be required. Network ACLs and authentication remain operator configuration. |
| Proprietary/TWAIN-only scanner or multifunction printer | Vendor software or device save-to-folder → private inbox; alternatively upload through Add document/Add multiple documents | The vendor handles acquisition. The ERP accepts supported completed files, regardless of scanner brand. No proprietary SDK is bundled. |

The adapters follow the documented [Microsoft WIA transfer API](https://learn.microsoft.com/en-us/previous-versions/windows/desktop/wiaaut/-wiaaut-icommondialog-showtransfer), [WIA item properties dialog](https://learn.microsoft.com/en-us/previous-versions/windows/desktop/wiaaut/-wiaaut-icommondialog-showitemproperties) and [SANE scanimage interface](https://sane-project.gitlab.io/website/man/scanimage.1.html). Device-specific options vary; validate the exact model against [SANE supported devices](https://www.sane-project.org/sane-supported-devices.html) and, for eSCL/WSD, the [sane-airscan project](https://github.com/alexpevzner/sane-airscan). A network protocol or connection type alone is insufficient evidence of model compatibility.

### Capture profiles and OCR behaviour

An authorized configuration manager creates named profiles with a code, active flag, optional private-folder alias, branch, template, file-plan location, department, confidentiality and correspondence direction. Profiles also select OCR enabled/disabled, Tesseract language codes such as `eng` or `eng+swa`, and a page limit from 1 to 50. Single and batch capture can use the same profiles. Browser capture can override filing defaults through its authorized form; these defaults are not mandatory security policies.

The server saves the selected OCR settings with the draft and each new version. A later profile edit does not silently change existing documents' extraction settings; even a draft initially saved without a file retains its profile for a later upload. Configurations cannot supply arbitrary commands or server file paths through the browser. Server-owned settings are read-only in the document API.

**OCR is implemented:** Tesseract handles scanned images, multi-frame TIFF and PDF pages without embedded text. Poppler renders PDF pages. Text/PDF/DOCX extraction and searchable indexing remain available as appropriate. OCR is bounded by the profile page limit, a 120-second aggregate rendering/OCR budget, and existing extracted-text limits. Mixed PDFs retain embedded text when OCR is incomplete. Disabled, pending, partial and failed extraction are visible on Versions; authorized editors can retry. OCR produces searchable text; it does not automatically approve metadata or provide guaranteed handwriting/field recognition.

The runtime check reports installed languages, Tesseract availability and PDF renderer availability on the **API host**. Run `records_capture_health --tenant <organization-code>` on the indexing worker too if it is separate. At the original scanner implementation checkpoint this local Windows host lacked Tesseract and Poppler. **On 26 November 2026 both report ready**, with English (`eng`), Swahili (`swa`) and orientation/script data (`osd`). A real synthetic image-only PDF was rendered and recognized with `eng+swa`; this is a local smoke test, not representative OCR accuracy or physical-scanner acceptance. The Docker backend image already installs Tesseract and Poppler; the selected language data must also be installed on the actual worker.

### Scanner workstation setup

The local helper is [records_scan_agent.py](../scripts/records_scan_agent.py), with [records_scan_wia.ps1](../scripts/records_scan_wia.ps1) for Windows and [an example station configuration](../scripts/records-scan-station.example.json). It requires Python 3 and Pillow on the scanner workstation. It uses no ERP token and starts no web listener. Keep station configuration and the inbox accessible only to the authorized scanner operator/service and intake process.

1. Install the model's WIA driver on Windows or SANE/backend on Linux. Provision an existing private output directory outside public media, locally or on a mounted private network share. The helper writes there; the ERP importer must see the same files through its own mounted path. No share or credentials are created automatically.
2. List devices, then copy the example JSON and replace `device` and `output_directory`. Set `adapter` to `wia` or `sane`. Set `pages` to the exact number of returned images expected, counting duplex sides separately. Set `output_format` to `pdf` for in-app preview or `tiff` for lossless TIFF packaging. This is not PDF/A conversion or preservation certification.
3. Inspect capabilities and configure only supported options. WIA accepts numeric device/item property maps and an optional local driver settings dialog. SANE accepts source, mode, resolution, depth, brightness, contrast and scan-area values; values come from that backend's help. Unsupported settings fail the job rather than silently changing the requested capture.
4. Invoke `scan` locally. The helper stages driver output, requires the expected page count and publishes one completed file using a same-filesystem rename. Cancellation, driver errors, missing pages or excess pages publish no partial document. Limits are 50 pages, 200 MiB of input, 50 million total pixels, 20 MiB output and a configurable 10–900 second driver timeout. Split larger jobs. Feeder-empty handling, duplex ordering, crop and image quality require real-device acceptance.

```sh
python scripts/records_scan_agent.py list-devices --adapter wia
python scripts/records_scan_agent.py list-devices --adapter sane
python scripts/records_scan_agent.py capabilities --config /private/station.json
python scripts/records_scan_agent.py scan --config /private/station.json
```

Run the commands relevant to that workstation. For a Linux profile, a `sane_options` example is `{"resolution":300,"source":"ADF Duplex","mode":"Gray"}`, **only if those exact values appear in the selected device's capabilities**. Windows script execution must comply with the organization's signing/execution policy. The local discovery smoke check was blocked because this machine disables PowerShell scripts; the implementation does not bypass or change that policy. PowerShell syntax was checked, but WIA discovery/acquisition and actual Linux execution remain unverified. No physical scanner has been tested.

### Private-folder import and deployment

Provision server-side `RECORDS_SCAN_SOURCES` as a JSON mapping, for example:

```json
{"frontdesk":{"tenant":"organization-code","path":"/private/scan-inbox","enabled":true}}
```

Use a path visible to the process running intake. For Windows JSON paths, escape backslashes or use forward slashes. For Docker, mount the private inbox explicitly into the container running `import_scans`; it is not included in Nginx/public media or added automatically to the existing compose deployment. The browser sees only aliases provisioned for its organization. Bind a profile to the alias, then run from `backend` with the project's Python environment:

```sh
python manage.py records_capture_health --tenant organization-code
python manage.py import_scans --tenant organization-code --profile frontdesk --user intake-user
python manage.py import_scans --tenant organization-code --profile frontdesk --user intake-user --apply
python manage.py index_records --tenant organization-code --limit 25
```

The first intake invocation is a dry run. The intake user must be active, have that organization selected, and have the module and view/add permissions. Production operators can schedule the same command through their normal scheduler; this update does not install a polling service. The importer is non-recursive, accepts PDF/common image suffixes, waits 30 seconds for stable files, rejects symlinks/public-media locations and bounds file reads. Each profile records successful content hashes so repeating the command skips files already imported by that profile. Ordinary repository duplicate rules still apply. Sources are never deleted or moved automatically. A run inspects at most 1,000 directory entries and imports up to the configured limit (maximum 100); archive processed originals through an approved operational procedure so large inboxes do not hide new entries beyond that enumeration bound.

Imported files are private **drafts**, owned by the intake user, with the configured/inherited branch and filing defaults. Review titles, page order, readability, required metadata and confidentiality before registration or approval. Folder intake does not declare, dispose or transmit correspondence. Configure `RECORDS_TESSERACT_COMMAND` and `RECORDS_PDFTOPPM_COMMAND` as host executable paths/names if they are not on PATH. Environment examples contain disabled scan-source defaults; no actual inbox, driver, language package or service has been provisioned by these changes.

Migrations `0008`–`0010` add capture profiles, receipt tracking, saved OCR settings and profile branches. They were applied to the normal local SQLite database after a backup at `output/records-capture/pre-capture-settings.sqlite3`, and to the disposable acceptance copy. Migration `0011` adds the permission-protected Scanner & OCR navigation item; a further backup preceded that update. Apply normal migrations when deploying elsewhere. No production scanner files or subscriptions were changed.

### Remaining functional areas

Core EDRMS areas are represented: personal work, repository/search/file plan, single/bulk capture, viewer/versioning, metadata configuration, registry, approvals, retention/holds/disposition, security, audit/preservation and project/task integration. **Every suggested advanced capability is not complete.** Remaining development includes connected email ingestion/delivery, automatic metadata suggestions, arbitrary workflow split/join execution, permanent redaction/annotations, separate class/file-plan ACL policies, in-app cryptographic signing, rendered version comparison, WORM-enforced audit/storage, format migration and certified physical destruction. Deployment also needs approved retention/trust policies, scanner/OCR installation, real hardware and staff acceptance, production-volume PostgreSQL/concurrency checks and backup/restore verification. The earlier CAP matrix remains the detailed register; its desktop-scanner absence is superseded by the local helpers and the explicitly open hardware acceptance above.

### Scanner/OCR verification

The records suite passed **64 tests**, including seven new capture/profile/intake/OCR tests; those seven also passed the final targeted rerun. Six standalone station-helper tests pass, covering argument handling, configuration limits, complete multi-page packaging, PDF output, failure cleanup and preventing partial publication. The browser capture checks pass for profile configuration, applied defaults, saved version OCR settings and phone layouts. The complete lifecycle browser script also passes capture/recovery, registration, pinned evidence, approval/declaration, five viewport sizes, keyboard focus/cancellation, batch retry and workflow setup. Adding the profile selector initially changed capture-dialog focus; explicit initial focus on Title corrected that regression before the successful rerun. TypeScript checking, Python syntax checks, PowerShell syntax parsing and the production frontend build pass; existing sourcemap/bundle-size warnings remain. Migration `0011` applied successfully to both local databases. These checks establish software behaviour with fixtures/mocked drivers; they do not establish scanner-model compatibility, real Tesseract accuracy or actual Linux execution. Command logs and desktop/phone screenshots are under the ignored `output/records-capture/` directory; the phone settings view was also visually inspected. No production deployment or physical scanning was performed.

## Configurable capture and system integrations

### KSB requirement boundary

The local `KSB_EDMS_Contract_Deliverables_Annex_A.docx` and `ksb-edms-baseline-20261116-223720.txt` were located and read for this iteration. The annex names **Alfresco EDMS** and calls for agreed email, Office, scanner/capture and enterprise-system interfaces, with exact endpoints, licensing and responsibilities confirmed in the signed design. The baseline text describes an Alfresco/Docker installation. **This repository is a Django/React ERP implementation, not an Alfresco installation.** Implementing analogous functions here does not fulfil that named platform requirement or prove acceptance of an architectural substitution. At that checkpoint the underlying tender/proposal PDFs had not been reviewed. The 26 November 2026 [system review brief](KSB_EDRMS_SYSTEM_REVIEW_BRIEF.md) now uses both confirmed PDFs and records their additional requirements, including SharePoint synchronization, Business Central integration, imprest processing and production capture; the annex remains a draft supporting source.

| Requested integration | Implemented flow | Configuration / acceptance remaining |
| --- | --- | --- |
| Stable document preview | Private version preview endpoint and a shared viewer whose file fetch does not depend on pane width. PDF rendering responds to size changes without repeating retrieval. Text no longer clears during resize. | Common formats below; specialist formats still require their own applications. |
| Windows USB, Linux USB and network scanners | **Scan document** in Repository and Digital registry creates a job for a registered station. An outbound local agent uses WIA or SANE, uploads a completed file and returns a private draft. | Install/test the actual driver, device, feeder/duplex configuration and agent on each station. Network compatibility depends on its driver/backend. No universal hardware guarantee is made. |
| OCR | Capture profile controls language, enabled state and page budget; worker inspection/extraction indexes the returned draft. Health includes Tesseract, language data, PDF renderer and Office converter availability. | Local Tesseract/Poppler and English/Swahili are ready as of 26 November 2026; a real synthetic scanned-PDF smoke test passed. Representative accuracy/throughput and any separate worker still require acceptance. The Office preview converter remains unavailable locally. |
| Outlook | Per-organization Microsoft application configuration; each user connects their own account and imports selected messages into incoming drafts. Original `.eml` MIME includes attachments; plain body/header extraction supports search. Import is idempotent for that identity/message. | Microsoft Entra app, secret, consent, mailbox access and live integration acceptance. This is web-based mailbox import; an Outlook task-pane add-in, shared mailbox import, automatic mailbox monitoring and sending remain separate work. Attachments stay inside MIME rather than becoming independently classified documents automatically. |
| Word, Excel and PowerPoint | **Edit in Microsoft Office** on editable DOCX/XLSX/PPTX documents: check out, create a private OneDrive working copy, open its genuine Office web editor, then explicitly save as a new EDRMS version. | Connect Microsoft 365 with OneDrive/Office access and appropriate licences. This is a working-copy integration, not an embedded Office server. Other editor providers and legacy binary-format editing are not implemented. |
| Enterprise applications | Scoped, revocable document exchange keys; list/detail/capture/download/archive routes, existing role/document checks and upload replay protection. | Provision a dedicated integration user/role and configure the calling application. Actual third-party endpoints are not inferred or connected. |
| Archiving | Existing official-record archive action plus a scoped external archive endpoint. Files, audit history, retention and holds remain. | Declared official status, edit access and role permission are required. External archive transfer, cold storage and WORM enforcement remain separate capabilities. |

### Format coverage and preview repair

`GET /api/records/documents/<id>/versions/<number>/preview/` resolves the current user's visible document, checks disposition/inspection and SHA-256, then returns a bounded private derivative with `private, no-store` and `nosniff`. Originals and historical versions are unchanged. File retrieval is separate from ResizeObserver/PDF canvas rendering, removing the width → reload → cleared content loop seen with `EDMS-DEMO-005-v1.txt`.

| Format | Preview behaviour |
| --- | --- |
| PDF | Authenticated first-page canvas; existing full PDF viewer remains available. |
| TXT, CSV, MD, LOG, JSON, XML, YAML, HTML and common source/config text | Literal text, up to 200,000 characters; HTML/scripts are displayed as text. UTF-8/BOM and UTF-16 BOM are supported. |
| PNG, JPEG, GIF, WEBP, BMP, ICO | Bounded image derivative; original resolution remains in the download. Animation is not preserved in the derivative. |
| TIFF/TIF | Single image or a bounded PDF derivative for multiple pages, up to 50 pages and 50 million aggregate pixels. |
| DOCX, XLSX, PPTX, ODT/ODS/ODP | PDF when the local Office converter is configured; otherwise a labelled text-only preview. Excel shows bounded raw cells with references, shared/inline text and cached values or unevaluated formulas; dates may remain serial numbers. Limits are 3 worksheets, 200 rows/30 cells per row, or 50 PowerPoint slide parts, with 200,000 output characters. Images/charts/layout and recalculation are excluded from these fallbacks. |
| DOC/DOCM, XLS/XLSM, PPT/PPTM, ODG, RTF, VSD/VSDX | Private LibreOffice conversion when installed and able to read that specific file; clear original-download guidance otherwise. Formatting fidelity needs representative-file acceptance. |
| EML | Headers, plain body or readable text extracted from HTML, and attachment names. Active HTML is never executed; complete formatting/MIME remains in the original. |
| MP3/WAV/OGG/M4A, MP4/WEBM | Native browser playback where codecs are supported. |
| MSG, CAD, archives, encrypted files and other specialist formats | Original retrieval remains permission-controlled; no universal renderer is claimed. Use the appropriate application. |

Set `RECORDS_OFFICE_CONVERTER` to an installed `soffice` executable for Office page layout previews. Conversion uses a disposable profile with macros disabled, a 90-second timeout and a 20 MiB output cap. These application settings are **not an operating-system sandbox**: run conversion under restricted filesystem permissions and block its outbound network access in the deployment. This iteration does not install LibreOffice on the local host or provision a conversion container. Without it, the fallback is explicit rather than a blank or blinking pane.

### Starting scans from the browser

1. Create a capture profile in **Scanner & OCR** with appropriate template, confidentiality, branch, language and page limit.
2. Open **Integrations → Scanner workstation connections**, name the workstation and register it. Save its one-time station key privately; the database retains only its hash. Revocation disables queued/claimed work for that station.
3. On the workstation, install Python, Pillow, Requests and its scanner driver. Copy `scripts/records-scan-station.example.json` to a protected local configuration and supply `server_url`, `station_key`, adapter, device ID and a private output directory. Keep driver settings on the workstation; the server never supplies shell commands or arbitrary filesystem paths.
4. Discover/configure devices using the existing `list-devices` and `capabilities` commands. Run the agent in a user session when WIA needs an interactive driver dialog:

```sh
python scripts/records_scan_agent.py serve --config station.json
```

5. In Repository or Digital registry, choose **Scan document**, station, profile and page count, then **Start scan**. Offline stations are explained before queuing. The agent polls outbound over HTTPS; HTTP is permitted only for localhost development. It completes one job at a time and uploads the result with its narrow station credential.
6. Open the completed draft, review every page, complete required metadata and register/submit normally. OCR happens on the worker after upload; the scan button does not imply OCR dependencies are installed.

Completed files remain in the station's private output folder. A small pending-result file survives network failures, so uploads retry without rerunning the feeder. A station crash during scanning requires checking its local output before retrying; the server does not automatically feed/scan originals again. **Cancel scan job** stops repository capture; a running device may still finish and retain its local output. Terminal permission/configuration failures retain the pending output for operator recovery. Jobs whose requester has lost organization access, whose selected role changed, or whose profile changed are rejected. Claimed jobs time out after 30 minutes and can be investigated rather than silently rescanned. A local operating-system file lock prevents two agents from owning the same output folder. Each physical scanner/station should have one connection and agent. Operating-system ACLs and the normal records policy must protect and eventually clear local originals/configuration files.

Windows WIA still requires the local PowerShell script to be permitted by the organization's script-signing/execution policy. That policy was not weakened. SANE network backends can support compatible eSCL/WSD devices; TWAIN-only/proprietary devices can use vendor software and the existing folder/file intake. Actual Windows/Linux/network device, feeder and duplex acceptance remains open.

### Microsoft 365 per organization

Each tenant can use different directory/application IDs and separately enable Outlook import and Office editing. The native provider in this iteration is Microsoft 365 in the public Microsoft cloud. Keeping it disabled leaves repository uploads, scanners and exchange APIs usable. Supporting another editor/mail provider requires an adapter; no customer is forced to share KSB's application or credentials.

The operator configures:

```text
RECORDS_PUBLIC_URL=https://erp.example.org
RECORDS_CONNECTOR_KEY=<Fernet key generated once and backed up securely>
RECORDS_MICROSOFT_SECRETS={"organization-code":"that-organization-app-secret"}
```

Create the encryption key with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` in the deployment environment. Keep it and the secrets out of Git, screenshots and frontend configuration. Losing/rotating the encryption key requires users to reconnect. Coordinate it with protected database backups.

Register a Microsoft Entra **Web** application redirect URI exactly as shown in Integrations: `<RECORDS_PUBLIC_URL>/api/records/microsoft/callback/`. In local development that public origin must proxy `/api` to Django. The backend uses Microsoft's MSAL authorization-code flow with PKCE/state validation. The callback uses a form POST, avoiding authorization codes in query-string access logs. Flows expire after ten minutes, are bound to the requesting ERP user/organization/configuration and are consumed once. Tokens/cache and pending flow material are encrypted in the database and never returned to the browser. Only the selected user's delegated account is used.

Enable delegated **Mail.Read** for importing mail and **Files.ReadWrite** for Office working copies as needed; MSAL also requests its normal identity/offline-access scopes. No mail-send or tenant-wide application permission is required by these flows. Consent/admin approval remains governed by the client's Microsoft tenant. Saving organization configuration invalidates existing connections, so coordinate changes with users who have open Office working copies.

Users connect from Integrations, browse paginated recent Outlook messages and import a selected message. By default it becomes a **confidential incoming draft in the importing user's branch**, avoiding automatic organization-wide sharing of mailbox content. An explicitly supplied API capture profile can set its filing/confidentiality defaults. The service does not send, delete, move or change read status. Complete its metadata/access/registration/approval normally. The MIME file contains original attachments; embedded attachment parsing does not automatically create separately governed records.

Office editing requires an editable draft/registered document, change permission, edit access and no existing checkout or active review. The user explicitly authorizes uploading a private working copy to OneDrive. The authentic Word/Excel/PowerPoint editor opens in a new tab. After Office reports changes synced, the user closes the editor and selects **Save edited version to EDRMS**, supplying a reason. The backend downloads a bounded copy, checks the original revision/version/checkout identity and uses the normal version service. A conflict preserves the working copy and original record. Changed bytes create a new version and reset approval; unchanged bytes release checkout without a new version. Official/archived records cannot enter this editing flow.

Save/cancel attempts delete the temporary Microsoft item. Failed cleanup is labelled `cleanup_pending` with a retry action; users/operators can also remove it in OneDrive. The application does not claim remote deletion or destruction of Microsoft recycle-bin/retention copies. A connection failure during initial upload can require checking OneDrive for an orphaned working copy. Local EDRMS files remain unchanged until an explicit successful save.

Microsoft reference interfaces: [MSAL authorization-code acquisition](https://learn.microsoft.com/en-us/entra/msal/python/getting-started/acquiring-tokens), [message MIME retrieval](https://learn.microsoft.com/en-us/graph/outlook-get-mime-message), [Drive upload](https://learn.microsoft.com/en-us/graph/api/driveitem-put-content) and [Drive download](https://learn.microsoft.com/en-us/graph/api/driveitem-get-content). Graph's preauthenticated download redirect is validated against approved Microsoft hosts and fetched **without forwarding the Graph bearer token**.

### External document exchange API

Configuration managers issue one-time **scoped API keys** in Integrations. Each key is tied to the issuing user's tenant and selected role; the user must hold the corresponding view/add/change permissions. For unattended use, provision a dedicated integration user and appropriate role rather than using a staff member's login. Role changes invalidate its key, active membership/module checks run on every request, and document visibility/edit rules still apply. Revocation is immediate; API keys are stored as hashes and only the narrow exchange routes accept them.

| Route | Scope / behaviour |
| --- | --- |
| `GET /api/records/exchange/documents/` | `read`; existing scoped search, filters and pagination. |
| `GET /api/records/exchange/documents/<id>/` | `read`; detail, versions and metadata within the same document access rules. |
| `POST /api/records/exchange/documents/` | `capture`; draft capture, multipart `data` JSON and optional `file`, up to 20 MiB. Requires `Idempotency-Key`. |
| `GET /api/records/exchange/documents/<id>/versions/<number>/download/` | `read`; private download, inspection/disposition/integrity checks. |
| `POST /api/records/exchange/documents/<id>/archive/` | `archive`, change permission and edit access; body `{"reason":"Approved archive transfer to repository state"}`. Requires an official record. |

Use HTTPS and header `Authorization: EDRMS <scoped-key>`. Example requests with placeholder credentials only:

```sh
curl -H "Authorization: EDRMS YOUR_KEY" \
  "https://erp.example.org/api/records/exchange/documents/?q=contract&page=1"

curl -X POST -H "Authorization: EDRMS YOUR_KEY" \
  -H "Idempotency-Key: source-system-unique-reference-001" \
  -F 'data={"title":"Incoming contract","document_type":"Contract"}' \
  -F "file=@contract.pdf" \
  "https://erp.example.org/api/records/exchange/documents/"

curl -X POST -H "Authorization: EDRMS YOUR_KEY" \
  -H "Content-Type: application/json" \
  -d '{"reason":"Move the declared record to the archive queue"}' \
  "https://erp.example.org/api/records/exchange/documents/42/archive/"
```

PowerShell users can invoke `curl.exe` or use an HTTP client with equivalent multipart/JSON support. Successful new capture returns 201 and its document ID. Repeating the same key/metadata/filename/bytes returns the same ID with `replayed: true`; different content with that key returns 409. Malformed inputs/lifecycle blockers return 400, unavailable authentication 401/403, insufficient scopes 403 and inaccessible documents 404. A key does not bypass retention, holds, review or official-record edit restrictions. There is no arbitrary remote-URL ingestion, automatic declaration or destructive-delete endpoint.

### Integration rollout and evidence

The Scanner & OCR screen now separates three tasks: **Connect your scanner**, **Make scanned text searchable**, and **Choose your capture defaults**. It provides Scan document, scanner connection setup/refresh and a plain-language recognition status. Profiles display language names and work for uploads or connected scanners; a profile does not connect hardware or install OCR. Generated profile codes, custom language codes, private folder aliases, driver names and operator commands are kept in expandable advanced/administrator sections. Folder import is explained separately from starting a scan. Local OCR tools/languages are now available; direct physical scanning still requires a configured workstation and tested driver/device.

The revised capture browser scenario passed on the disposable database: creating/editing a profile, applying confidentiality/language/page defaults to a draft, retaining the version's capture settings, scanner setup guidance and 390px/320px layouts. Simulated health/heartbeat responses also verified available/partial OCR and online/offline wording; these do not establish actual hardware readiness. Desktop and phone screenshots were inspected under `output/records-capture/`. TypeScript checking and the production frontend build passed, with existing sourcemap/bundle-size warnings.

Migrations `0012`–`0014` add station/jobs, scoped clients/receipts, encrypted Microsoft identities, Office sessions, navigation and queued-job context checks. The normal local SQLite database was backed up to `output/edrms-connectors/pre-connectors.sqlite3` before application. Browser checks use a further disposable copy and copied private files under that directory, on ports 8086/5179; their credentials are test fixtures, not deployment artifacts. No Microsoft application, client secret, scanner key, external API key, paid subscription, retention rule or production setting was activated on the normal database by the tests.

New code lives in `SL_Records/preview.py`, `connectors.py`, `microsoft.py`, `test_connectors.py`, the corresponding API view modules, and React `scan.tsx`, `integrations.tsx`, `office-editor.tsx` and the repaired `file-preview.tsx`. `scripts/test-records-connectors.mjs` checks local preview/scanner/API/setup flows without contacting Microsoft or physical hardware. Live Microsoft consent/round-trip fidelity, actual scanning/OCR and production infrastructure remain acceptance work, distinct from automated software checks.

Verification checkpoints for this iteration: **83 records regression tests passed**; the subsequent final Microsoft/Office-format run passed **8 tests**, including confidential/branch-scoped email defaults and bounded spreadsheet/slide previews. **10 station-helper tests passed**, covering complete packaging, retained results after connection failure, no repeat feeder operation on upload retry, HTTPS requirements and exclusive station-folder ownership. Both the new connectors browser script and the existing redesign browser script passed. They verify stable TXT preview without repeated retrieval at four widths, authenticated PDF rendering/inspector bounds, Word text preview and editor setup, scanner job-to-draft flow, API key issuance/scoped retrieval and phone controls. Microsoft calls and native driver behaviour are mocked where exercised by automated tests; no live Microsoft account or physical scanner was used. TypeScript checking and the production frontend build pass, with the existing sourcemap/large-bundle warnings. Local screenshots/logs are under the ignored `output/edrms-connectors/` directory; phone integrations, scanner completion and Word setup were visually inspected. Disposable service authentication was rotated to a token unique to the copied database after testing. No production deployment, paid-module activation, Git commit or push was performed.

### Enterprise workspace refactor — 26 November 2026

The supplied `KSB_ERP_EDRMS_UI_Implementation_Specification.docx` and enterprise UI directive were applied to the existing ERP shell. The repeated EDRMS navigation strip was removed. Main lists now share server-backed search/sorting/pagination, bounded sticky table surfaces and remembered columns. Primary actions remain visible on phones. The operational file plan uses a permission-filtered, paginated API with lazy children, virtualization, bounded resize/collapse and user preferences; classification administration remains in Configuration.

Document detail gives the private viewer more space and provides PDF paging/zoom/rotation/fullscreen. Scanner & OCR separates connection and recognition readiness from paged capture profiles, while longer instructions live in `/help/edrms-operator-guide.html`. This supersedes the longer instructional screen labels described above. Registry direction/status filters, personal queues and governance controls retain their existing business rules, including draft recovery, version-pinned approval, holds and distinct disposition officers.

Component decisions, API compatibility, test results and limits are recorded in `docs/EDRMS_UI_REFACTOR.md`. Disposable local acceptance evidence and inspected screenshots are under `output/edrms-ui-refactor/`. This UI work does not implement the specification's separate BPM/imprest/enterprise-connector/Android roadmap, activate other modules or establish KSB acceptance. No production deployment, commit or push is included.

### My workspace screenshot alignment — 26 November 2026

My workspace now uses the supplied reference's dashboard composition instead of the previous document table: four personal summary cards, a task-focused attention list, text quick actions and recently viewed records. The page uses the reference's scoped colors, typography, bordered panels and spacing while retaining the ERP shell. Counts and task links come from the permission-filtered `records/workspace/` API; recent document IDs are held per user/organization/role in browser storage and titles are rechecked through the API. The sample counts and imprest row used in browser visual fixtures are not seeded business data.

See `docs/EDRMS_UI_REFACTOR.md`, `pages/records/workspace-home.tsx` and `scripts/test-records-workspace-reference.mjs` for scope and evidence. The focused browser scenario covers real counts/history, upload/scanner/correspondence entry points, expanded-task pagination and layouts from 320px to 1920px. This follow-up changes the personal workspace; governance and the other EDRMS screen layouts retain their prior behavior.

### Documents repository screenshot alignment - 26 November 2026

The repository now follows the supplied Documents mockup: underline views; a compact search/filter/saved-view/column toolbar; embedded resizable, collapsible file plan; named breadcrumb; document name/reference/status/modified table; and unified pagination. The reference palette and spacing are scoped to this page. Optional approval, protection, department/class and version columns remain available. Existing capture, quick inspector, contextual document actions, server filtering/sorting, URL return state, access restrictions and records controls are retained. The native ERP repository menu/tab label is Documents; no independent application shell is introduced.

The list API adds a read-only current filename and modified-date sorting. Selected-folder breadcrumbs are filtered by existing access rules. The nine backend checks, focused reference browser scenario, existing enterprise UI suite and records usability suite pass against disposable local data. Full component/API boundaries and screenshot evidence are recorded in `docs/EDRMS_UI_REFACTOR.md`. Sample imprest rows and counts are screenshot fixtures only.

### Shared page scroll and compact ERP headings - 26 November 2026

Following the user's screenshot feedback, current-page table rows now expand into the main workspace scroller. The separate history/breadcrumb row is replaced by compact back/forward controls beside the semantic page title throughout protected ERP workspaces. The duplicate EDRMS / Documents breadcrumb is removed. Horizontal table scrolling, pagination and specialized navigation/preview panes remain supported. Shared page-form titles preserve unsaved-change confirmation and field autofocus. See `docs/EDRMS_UI_REFACTOR.md` and `scripts/test-erp-compact-layout.mjs` for implementation boundaries and verification evidence.

### Repository actions and file-plan pages - 26 November 2026

Scan and batch-capture launchers now sit beside Add document in the repository heading. Save search, Export, refresh and print are visible in the toolbar; the File plan/My work overflow shortcuts are removed. File-plan roots and permission-filtered searches have explicit page controls and a persisted 25/50/100-folder page size, while expanded children retain lazy batches and bounded rendering. Existing capture permissions, draft recovery and records controls are preserved. See `docs/EDRMS_UI_REFACTOR.md` and `scripts/test-records-repository-actions.mjs` for evidence boundaries and validation.

### Page-based task navigation across ERP - 26 November 2026

EDRMS forms, action screens, inspection and preview now use the shared ERP workspace page flow. A single contextual Back control replaces the paired history arrows beside titles; ordinary list headings have no disabled history controls. Wider ERP forms reuse the same Dialog/Sheet page foundation. Focus, prior scroll position, list context, nested review state and existing caller-owned unsaved-change checks are retained. Workflow deferral uses an inline reason field. Backend authorization, exact-version approvals, draft recovery, retention, holds and independent disposition approval are unchanged. Details and local acceptance evidence are in `docs/EDRMS_UI_REFACTOR.md` and `scripts/test-erp-page-actions.mjs`.

### Digital registry screenshot alignment - 26 November 2026

Digital registry adopts the Documents layout with visible heading capture actions, direction views, a compact status dropdown and one toolbar for search, filters, saved views, columns, saving, export, refresh and authorized printing. Reference, Subject, Assigned to, Due date and Status are the default columns; Direction and Record status remain optional. The file plan is optional through Filters and retains its pagination. Correspondence capture opens the existing task page with the selected direction, while draft recovery, required metadata, permissions and workflow controls remain enforced. No backend business-rule or schema changes are included. Focused live/fixture browser checks, repository/file-plan regressions, desktop/phone layout checks, TypeScript and the production build pass; evidence and limits are recorded in `docs/EDRMS_UI_REFACTOR.md`.

### Document detail screenshot alignment - 26 November 2026

Opening a document now uses the supplied viewer-and-details composition: a larger private preview, primary heading actions, an ellipsis menu and Details/Versions/History/More tabs. Key details and the permitted metadata edit action follow the reference; the full metadata, correspondence, links, protection and readiness panels remain available through More. Registration/approval blockers and protected record states remain visible. PDF page fitting, paging, zoom, rotation and fullscreen preserve authenticated retrieval and page proportions. Existing page-based forms, exact-version review, access restrictions, holds and independent disposition approval are retained. Component boundaries and local acceptance evidence are documented in `docs/EDRMS_UI_REFACTOR.md`.

### Document tools and readable activity history - 26 November 2026

Back to results, Open full PDF viewer and Upload new version are now visible above the document preview, including on the Versions tab, with existing access/review/disposition restrictions. History uses three activities per page and readable names/reasons instead of inline database snapshots. View activity opens a task page with the full reason and historical business-field changes; existing audit users can download the original event data separately. API snapshots remain intact. The source is `pages/records/document-history.tsx`; verification and evidence boundaries are recorded in `docs/EDRMS_UI_REFACTOR.md`.
