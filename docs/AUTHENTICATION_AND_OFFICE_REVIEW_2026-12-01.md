# Authentication and Office viewing review — 1 December 2026

## Findings and changes

The frontend router rendered private page components without a token, while
omitting the application shell that previously performed login checks. Copying
a private URL into a fresh browser could therefore display an empty business
page. This observation alone did not establish unauthorized access to record
contents: the private APIs required authentication.

The shared router now verifies identity before mounting any private route or
starting its page queries. Anonymous browsers redirect to the organization login
with a safe return path. Cached browser profiles do not establish authentication.
Invalid identity responses with either HTTP 401 or 403 clear the session; an
unavailable identity service blocks the workspace and offers retry. Token changes
in another tab remove the old workspace and query cache. Public marketing/login
pages and intentional signed document entry points remain public.

The audit also found the following bypasses or missing controls:

* Development media serving and both production Nginx configurations could serve
  arbitrary uploaded files outside EDRMS private storage. `/media/` now goes through
  a backend handler that requires authentication and checks the owning object,
  tenant and relevant permissions. Only branding image directories are public.
  Unknown files are denied. Legacy global configuration/report files have no
  tenant association and are restricted to platform administrators. Authenticated
  image components retrieve private surveillance and receipt images using headers,
  without putting tokens in URLs.
* Workflow design permission checks attempted membership lookup for anonymous
  users. They now explicitly reject unauthenticated users before lookup.
* The WhatsApp inbound endpoint accepted unsigned POST messages. It now verifies
  the exact request body using the tenant's Meta app secret and
  `X-Hub-Signature-256`, following [Meta's webhook documentation](https://developers.facebook.com/docs/graph-api/webhooks/getting-started/).
  The app secret can be configured in Ticketing settings. Existing WhatsApp intake
  must supply this secret before signed messages can be accepted; the registration
  verify token alone does not authenticate message delivery.

## Office provider routing and viewing

The record action previously labelled “Edit in Word” launched the Microsoft 365
OneDrive flow. **Edit document** now launches the activated self-hosted editor;
the Microsoft option explicitly names Microsoft 365. The dedicated self-hosted
toolbar action remains available.

Office records and their saved versions render in a signed ONLYOFFICE view-only
frame. Viewing does not allocate a checkout or editing session, provide an edit
callback, or create a version. Readers keep read-only access. The source endpoint
requires a signed Office-server request and an expiring version-specific ticket,
then rechecks current visibility and read permission. See
[local Office operations](EDRMS_ONLYOFFICE_LOCAL.md) for activation and supported
formats. PDF/image and other built-in viewers remain in use for their file types.

## Validation and scope

The anonymous API inventory covers **783 routed method/action combinations**:
754 private actions reject anonymous requests at the permission layer, 28 are
intentional public/custom-credential actions, and one is the health endpoint.
A regression test dispatches every private action without credentials and checks
for HTTP 401/403 before its business handler can run. Public actions are explicitly
listed so newly anonymous actions require review. Signed Office retrieval,
callbacks, scanner credentials and tenant-specific public ticket access have
their own checks and tests.

Browser acceptance passed all **118 private frontend route patterns**, including
direct module entry links, expired tokens with forged cached profiles, unavailable
identity service, public entry points, and sign-out from another tab. A live
self-hosted Word viewer displayed the document without legacy text retrieval,
checkout, editing-session creation, callbacks or a new version. Switching from
viewing to the real self-hosted editor and back also passed. The earlier genuine
Word edit/save test verified the edited XML, preserved original version, final
callback and released checkout. The combined backend suite passed 31 tests;
frontend type checking and Microsoft-provider action UI checks also passed.

Fullscreen viewing/editing passed with the user/time watermark retained and a
working exit control. History opens the appropriate saved versions with word
insertions/deletions highlighted. Bounded inline Office extraction now supports
unindexed saved versions; regression cases cover inspection blocks, existing
tracked revisions, an emptied Word body, unchanged originals and audit version/hash
references. The watermark discourages copying but cannot prevent browser/OS
screenshots or photography; it is not embedded in original downloads.

Inline and full PDF previews also passed browser rendering/fullscreen/watermark
checks using an in-memory PDF fixture, without changing a stored document.

This is an authentication and document-access review of this checkout and local
installation, not a penetration test or a complete authenticated role-policy audit.
Live Office viewing was initially exercised with DOCX; see the subsequent format
checks below. Other advertised legacy viewer formats still need real-file
acceptance. Multi-user Office recovery remains separate work.
The Nginx changes are prepared in the repository and must be applied in the next
production deployment; this task restarted the local backend only.

## Office tracking policy follow-up

An organization admin setting now automatically starts supported DOCX editing
with change tracking enabled. ONLYOFFICE uses its signed session override;
Microsoft working copies receive the native Word revision setting. The original
is preserved, and an unchanged prepared copy does not create a version. Future
adapters share the preparation contract and must verify their capability.
The editor's instructional paragraphs have been removed and instructions added
to the operator guide. This is a starting default rather than locked tracking.

The expanded backend suite passed 51 tests; type checking and live admin setting
persistence/ONLYOFFICE Reviewing-mode checks passed. Microsoft tracking preparation
was verified with mocked Graph responses, not a live Microsoft tenant.

## Spreadsheet and ribbon follow-up

CSV now uses the native spreadsheet preview/editor rather than plain text. Signed
save callbacks validate the returned format and preserve original versions; native
XLSX output is correctly named. Editing requests the full desktop ribbon. The
existing local font catalog provides 152 families, and a saved Arial selection
was verified by independently reading the resulting XLSX.

The expanded suite passed 54 backend tests and frontend type checking. Live CSV
and XLSX edits saved back successfully with checkouts released and originals
preserved. A bundled official PPTX opened in both presentation viewing and editing
modes; a PPTX save round trip has not been exercised. The user's actual CSV and
Word files were unchanged; the format acceptance used synthetic records.
The actual uploaded CSV also passed a read-only native spreadsheet preview check,
with no legacy text-preview request, checkout or version change.
