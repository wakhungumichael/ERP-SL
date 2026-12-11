# Digital Signature product engine

The independent `SL_Signatures` application serves the ERP, the `signatures` product profile and API clients through `/api/signing/v1/`. Its workspace is `/signing`. The existing Platform Core single-signer certificate workflow remains available at `/platform/signatures`; its tables and historical records are unchanged.

## Implemented product surface

The engine retains private original PDFs, their SHA-256 hashes and separately generated outputs. Requests support multiple internal and external participants, sequential or parallel signing, approval steps, witnesses, expiry, cancellation, voiding, explicit consent, reminders and policy-controlled reassignment or delegation. Workflow templates contain normalized steps; a step can depend on an exact document category. Templates and certificate profiles are versioned by creating replacements and deactivating old records.

The wizard previews PDFs, supports multiple pages, and stores drag-and-drop field coordinates in normalized page coordinates. Keyboard-accessible position inputs provide an alternative to dragging. Electronic workflows support signatures, initials, names, dates, designations, text, checkboxes, approval and witness fields. Drawn and uploaded PNG signatures remain electronic acceptance, with no claim of certificate assurance. Existing PDF certificate signatures must use a certificate workflow; electronic rendering refuses to rewrite them.

The managed certificate adapter signs incrementally using an operator-provisioned, tenant-bound profile from `DIGITAL_SIGNATURE_PROFILES`. It records certificate subject, issuer, serial number, fingerprint and validity dates. This adapter supports signature and witness placement. Other certificate field types and organizational seals require an adapter with the corresponding capabilities. A certificate workflow never falls back to electronic acceptance.

All critical entities use relational models and migrations. Core signing tables live in this app, independently of ERP business document tables. ERP PDF previews expose **Send for signing**, which retains a private snapshot and source references. Signing does not approve or change the originating business transaction. Specialized ERP adapters must validate source permissions and business rules before changing a source record's state or importing a signed version.

## Enable and configure

1. Apply migrations using the installation's normal maintenance and backup procedure. On Windows, use `.venv\Scripts\python.exe backend/manage.py migrate`; on Linux, use `.venv/bin/python backend/manage.py migrate`. These commands target the configured database. The automated checks use an isolated test database.
2. Activate the `digital-signatures` ERP module or provision an active standalone signing subscription. These are separate entitlement sources. Trial registration grants a time-limited standalone subscription; it does not activate a permanent ERP entitlement.
3. Grant `SL_Signatures.signature_view` and the required `signature_create`, `signature_submit`, `signature_sign`, `signature_approve`, `signature_download`, `signature_verify`, `signature_cancel`, `signature_view_audit`, `signature_manage_settings`, `signature_manage_workflows`, `signature_manage_providers` and `signature_manage_subscriptions` permissions through existing role management. Tenant administrators retain the platform's existing administrator behavior. Global directory changes and subscription/package provisioning require a platform administrator.
4. Open **Workflows → Document signing → Settings**. Enable the branch or organization policy and permitted methods. Branches without their own policy inherit the organization policy. Documents and requests remain scoped to the selected branch.
5. Run a Celery worker and beat scheduler. The minute sweep recovers pending invitation, evidence, conversion, messaging and webhook jobs. SMTP must be configured for email delivery. `ERP_FRONTEND_URL` must be the public HTTPS browser origin outside development.

## Email and SMS providers

The **Settings** tab contains independent email/SMS switches, invitation channels, an OTP delivery channel and the selected SMS gateway. The **Providers** tab contains SMS gateway configuration and delivery history. SMS is disabled by default. Turning it off prevents queued SMS messages from being sent. Email enable/disable controls apply to signing invitations and signing verification codes; organization activation uses email as its registration channel.

The built-in `generic_http_sms` adapter supports HTTPS JSON and form POST gateways, configurable recipient/message/sender field names, sender ID, additional non-secret payload fields, bearer authentication, HTTP Basic, encrypted custom headers and encrypted credential fields. Add a provider to the global directory, create a tenant configuration, save its credentials, validate settings, activate it and select it in notification settings. Provider-specific protocols beyond this contract require an additional reviewed code adapter; the directory itself does not install an integration.

Operators must configure `SIGNING_CREDENTIAL_KEY` with a separate Fernet key and approve exact gateway hostnames in `SIGNING_MESSAGING_ALLOWED_HOSTS`. No default encryption key is generated or reused from document certificates or product licensing. Generate and store the key through the deployment's secret-management process. Preserve it in protected recovery material; rotating it requires decrypting and re-encrypting existing credentials and queued messages. A credential example for bearer authentication is `{"token":"<provider-token>"}`; custom authentication can use `{"headers":{"apiKey":"<secret>"},"payload":{"username":"<account>"}}`. Credential values are write-only in the administration API.

Gateway connections pin a validated public IP while verifying TLS against the configured hostname. Private, loopback and unapproved destinations are rejected; redirects are not followed. Messages and recipient numbers are encrypted in the durable outbox. Codes expire after ten minutes, resending is limited to once per minute, five failed attempts lock a code, and successful verification produces a short-lived one-use action proof. Signing links contain high-entropy tokens whose hashes alone are stored on signatory records; the browser removes the token fragment from the address bar after loading it.

Delivery status `accepted` means the gateway accepted the API request, not that a handset delivery receipt was received. Configure an idempotency header only when the provider documents that it deduplicates requests using that header. Automatic SMS retries require this capability. An uncertain outcome without provider idempotency is retained as `unknown` for operator reconciliation rather than automatically sending another charged message. SMS usage charges are recorded independently from platform signature transactions. Live gateway acceptance and handset delivery must be tested with the customer's provider account before enabling production SMS.

## Documents, verification and evidence

`SIGNING_STORAGE_ROOT` defaults to the existing private-records directory. `SIGNING_STORAGE_ALIAS` can select a private Django `STORAGES` backend, including an operator-configured object-storage backend. A custom backend must remain private and be included in the deployment's backup and recovery plan. Public media routes do not expose these files.

PDF intake and certificate outputs must pass the shared private malware scanner. Missing scanner configuration fails closed. For DOCX, configure `SIGNING_LIBREOFFICE_PATH` to a verified LibreOffice executable on an isolated conversion worker. DOCX files with macros, embedded files, external relationships or excessive expanded size are rejected. Conversion runs in a separate temporary profile with a timeout. The resulting PDF passes normal intake checks. Other file formats require a conversion adapter.

Requests pin a document version. Originals are preserved and checked against recorded hashes when accessed or signed. Basic electronic completion produces a PDF with a clearly labeled acceptance record; certificate completion produces a cryptographically signed PDF and separately records any approval actions. Controlled verification checks stored output integrity, event integrity and, for certificate workflows, the configured cryptographic validator. The existing offline certificate validator requires available local revocation evidence and does not assert success when it is missing.

`documents/{document_id}/versions/` lists versions or accepts a new PDF version. Creating a version never edits the bytes of a version already pinned by a signing request. Use a new request when a revised document needs signing.

The event stream uses ordered HMAC-linked records; the model rejects ordinary record updates and deletes. Production database roles must restrict direct modification, and protected storage or independently retained evidence archives should anchor exported evidence against privileged database changes. Keep the application signing secret stable or plan an evidence verification/key rotation migration before changing it. HMAC evidence is a platform integrity mechanism, not a trusted timestamp or an accredited digital certificate.

Completion queues a private evidence ZIP containing `original.pdf`, `signed.pdf` and `evidence.json`. Request details also offer JSON evidence downloads. `/signing/verify` provides controlled-reference public lookup and optional local file hashing; it returns no participant identities or documents. Public results distinguish recorded evidence from a fresh certificate trust/revocation check. Voided requests remain identifiable as voided. Retention periods are stored as policy; automatic legal-hold-aware destruction is not enabled by this implementation.

## Standalone operation and APIs

Set `SL_PRODUCT_PROFILE=signatures` for a fresh standalone installation. Its app assembly contains Platform Core and `SL_Signatures`; it uses the reviewed standalone Platform Core baseline and the same signing schema. Never point this baseline at an existing ERP database. The product exporter includes canonical signing migrations plus standalone migration wrappers. Use the normal deployment UUID, product licensing and packaging procedures.

`SIGNING_SELF_REGISTRATION` controls account registration. Its default is enabled only for the standalone signing profile. `SIGNING_TRIAL_PACKAGE_CODE` selects an active package with a positive trial duration. `/signing/register` creates an inactive organization and user; an expiring email link activates the organization at `/signing/activate`. Existing platform screens manage users and roles. Subscription packages and rates are editable through the package API or restricted Django administration. Payment collection, renewal orchestration and tax invoicing still require a billing provider integration.

An API client key is displayed once, stored only as a hash and sent as `Authorization: Bearer slsign_<key>`. API scopes are intersected with the owner's current role, tenant, branch and subscription API entitlement. Revocation takes effect on the next request. Changing the owner's selected organization or branch invalidates that context for the API key. API clients cannot administer providers or subscriptions.

The main endpoints are `documents/`, `conversions/{id}/`, `signing-requests/`, `signing-requests/{id}/`, `workflows/`, `profiles/`, `provider-configurations/`, `policy/`, `notification-settings/`, `commercial/` and `integrations/`, relative to `/api/signing/v1/`. A request uses a `document_version_id`, a method or approved profile, a signing mode, signatories and optional placement fields. `Idempotency-Key` on request creation deduplicates the same validated payload and rejects reuse for a different payload. Participant actions require explicit consent; certificate assurance is enforced on the server.

Webhooks are durable, signed, retryable notifications. Operators approve destinations through `SIGNING_WEBHOOK_ALLOWED_HOSTS`. Register a destination under **Integrations** and retain its one-time secret. Validate `X-Signing-Signature` as HMAC SHA-256 over `<timestamp>.<raw-body>` and enforce a timestamp tolerance. Deduplicate with `X-Signing-Event` / the JSON event ID. Retries keep the same event ID; `t` and the signature change for the new delivery timestamp. An endpoint can be disabled without deleting historical delivery records.

Signature allowance is reserved at submission and finalized as a billable signature transaction only when a signer or witness completes their action. Approval actions, requests and documents have separate meters. Cancellation or expiry releases unused reserved capacity; completed actions remain counted. Reservation records are excluded from commercial charge totals. Provider/SMS charges are recorded independently.

## Provider directory and production dependencies

The seven requested Kenyan E-CSP directory records are seeded inactive, with accreditation references, verification source and a verification date of 5 December 2026. The source is the [Communications Authority of Kenya directory](https://www.ca.go.ke/index.php/license-application-forms-fees). This is a dated directory observation, not continuing accreditation monitoring or confirmation of API access, commercial terms or service capabilities. Administrators can update directory evidence without deploying code.

Remote E-CSP signing, trusted timestamp acquisition, organizational seals, automated international trust policy, provider failover and provider-specific callback validation require actual provider onboarding and adapters. A directory entry cannot perform these operations. The adapter interface explicitly rejects unsupported operations and the engine never silently lowers assurance. White-label billing entitlements are represented in packages; custom domain/branding and payment integration must be configured separately. Acceptance for any regulated or production certificate workflow requires its real trust material and provider-specific acceptance scenarios.

## Verification commands

- `python backend/manage.py test SL_Signatures --settings=SL_ERP.settings_sqlite_tests --noinput` tests the ERP assembly using an isolated SQLite test database.
- Set `SL_PRODUCT_PROFILE=signatures` and run the same command to test the standalone assembly and migration baseline.
- `pnpm --filter @workspace/erp-ui run typecheck` checks the React code.
- `node scripts/export-product.test.mjs` checks product export contracts.
- `node scripts/test-signing-product-ui.mjs` checks dashboard, PDF placement, consent, SMS settings, responsive layout and external OTP signing against synthetic API fixtures. It expects Vite on localhost port 5194 and the synthetic PDF at `output/digital-signature-engine/review.pdf`.

These checks do not contact an external SMS/signing provider, change the configured business database or prove regulatory acceptance.
