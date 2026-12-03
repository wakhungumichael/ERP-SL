# Local ONLYOFFICE server

## Preview error investigation (2 December 2026)

The document-server logs recorded a presentation SDK crash for version 1 of
the synthetic PowerPoint acceptance record (document 34). That earlier test
package was incomplete; the replacement official sample in version 2 opens.
The earlier version remains preserved. A separate Vite log recorded a period
of refused backend connections. These entries do not establish the cause of
every generic browser error.

Current live read-only checks passed for the uploaded Word record (30, version
3), CSV record (31, version 1) and replacement presentation (34, version 2),
without checkout or version changes. Error messages now include the numeric
ONLYOFFICE error code and distinguish viewing from editing. Events from an
already destroyed editor are ignored. A browser regression check verified error
display, fresh preview configuration on retry and recovery despite late events
from the closed viewer; frontend type checking passed.

The regression check is `scripts/test-records-office-errors.mjs`, using a private
`RECORDS_TEST_AUTH` JSON file with `token` and `document` fields for a local test
account. It stubs the Office lifecycle API; the live format checks above use
the actual document server. Do not commit authentication files.

IMAP/cPanel mailboxes added to Windows Outlook are separate from this app's
Microsoft Graph connector. Existing email files can be captured as `.eml` and
previewed as email text; their original MIME and attachments stay in the saved
file. Connecting an IMAP mailbox directly requires a separate connector.
ONLYOFFICE requires no Microsoft account. The Microsoft Office integration needs
a configured Microsoft application and a connected account with usable OneDrive.

The local-only setup uses the HTTPS ERP at `https://localhost:5173` (Django on
`127.0.0.1:8080`) and the ONLYOFFICE server at `https://localhost:8443`. The
document server is bound to loopback and cannot serve other machines. The
certificate is self-signed and has not been added to the operating system or
browser trust store; the browser will warn before opening the local ERP. Do not
use this certificate or signing secret in a shared deployment.
The certificate also covers `host.docker.internal`, so the container can reach
the host's HTTPS frontend with hostname verification. The compose service sets
`NODE_EXTRA_CA_CERTS` to the local certificate for the Office server runtime.

`scripts/setup-local-onlyoffice.py` generates the local certificate and shared
secret once, stores them under the ignored `.local/onlyoffice` directory, and
adds local values to the ignored `backend/.env`. It refuses to overwrite
existing settings or credentials. Keep these files private. The backend uses
`RECORDS_ONLYOFFICE_CA_CERT` to verify the local server certificate; production
should normally use a publicly trusted certificate and leave this setting blank.
Start the document server with `docker compose -f docker-compose.onlyoffice-local.yml up -d`;
its `/healthcheck` endpoint must respond `true` over verified HTTPS. The Django
and Vite processes are started together with `node scripts/dev.mjs` (or
`start.cmd`, `./start.sh`, `pnpm start`). The launcher finds the existing local
Office certificate/key, serves HTTPS on port 5173, and sets the public and
container callback origins to that port for its backend process. It replaces
existing listeners on ports 5173/8080 and checks for pending migrations before
startup; add `--migrate` when needed. No secrets or stored `.env` settings are
overwritten. Vite also accepts explicit `VITE_LOCAL_HTTPS_CERT` and
`VITE_LOCAL_HTTPS_KEY` for a custom certificate. If starting Vite separately,
use `PORT=5173` and `VITE_API_BASE_URL=http://127.0.0.1:8080` and supply the TLS
environment settings yourself.

The setup script provisions infrastructure settings. To activate local editing:

1. Preserve the existing certificate and shared secret. Add
   `RECORDS_ONLYOFFICE_EDITING_ENABLED=true` and
   `RECORDS_ONLYOFFICE_ERP_ORIGIN=https://host.docker.internal:5173` to
   `backend/.env`. The callback origin is the ERP address **from the container**;
   `localhost` inside the container points to the Office server itself.
2. Run `.\.venv\Scripts\python.exe backend/manage.py migrate SL_Records 0017 --noinput`
   from the repository root to create the editing session tables.
3. Run `docker compose -f docker-compose.onlyoffice-local.yml up -d` and restart
   Django. The local compose configuration permits private IP requests so the
   Office server can retrieve documents and send callbacks to the host. It
   continues verifying HTTPS with the local CA certificate.
4. Start the HTTPS Vite listener using the settings above, reload the ERP, and
   open Records configuration → Integrations → Self-hosted Office. The readiness
   page reports the editing flag and all four prerequisites, including the
   callback origin. A healthy server alone does not validate an editing round trip.
5. Open an editable DOCX, XLSX, PPTX or CSV record and choose **Edit in self-hosted
   Office**. Wait for the document to open, edit it, wait for **All changes
   saved**, then close the editor. ONLYOFFICE sends its final save callback after the last
   editor disconnects; changed files create a new EDRMS version. Refresh the
   record after saving. Previous versions are preserved. Legacy `.doc` files
   must first be converted to `.docx`.

The browser must trust or explicitly accept the local certificate at both
`https://localhost:5173` and `https://localhost:8443`. This is independent of the
verified server-to-server connections. Legal holds, record lifecycle, edit
permissions and existing checkouts still apply. Simultaneous editors and failure
recovery need separate acceptance testing. For a shared deployment, use real DNS
names, trusted TLS, a separately managed secret and the deployment's
network/security controls.

## Viewing documents

Saved Word, Excel and PowerPoint records now use ONLYOFFICE in **view** mode
for the current file and version previews. Repository-linked project previews
also use it when the user's EDRMS viewing integration is available. PDF, image,
text, audio and video files retain their existing appropriate viewers.

The Office view supports DOC/DOCX/DOCM, ODT, RTF, XLS/XLSX/XLSM, ODS, CSV,
PPT/PPTX/PPTM and ODP. Local files being captured still use the local preview
until saved. Viewing creates no checkout, collaborative editing session or new
version. The server signs the read-only configuration and requires both its own
short-lived version ticket and a signed document-server download request. Source
retrieval rechecks the user's current visibility, read permission, module access,
inspection and file hash. Legal holds permit viewing; disposed files cannot be
retrieved. Viewing does not give readers edit rights.

**Edit document** in the record action menu opens the self-hosted editor when
enabled. **Edit in Microsoft 365 (Word/Excel/PowerPoint)** is a separate provider
and still requires the user's Microsoft connection and working-copy consent.
The web page at port 8443 belongs to the document server; use the ERP login at
`https://localhost:5173/login` for organization administration. Its server-page
upgrade prompts are not required for this embedded local editing/viewing flow.

Viewer sizing uses the documented [ONLYOFFICE zoom configuration](https://api.onlyoffice.com/docs/docs-api/usage-api/config/editor/customization/customization-standard-branding)
to fit document pages to the available width.

## Local activation verification (1 December 2026)

The configured local installation passed a real DOCX browser round trip: signed
source retrieval, typing in the Office editor, final save callback, verified
saved Word XML, creation of version 2 with version 1 preserved, and checkout
release. The focused backend suite passed 13 tests covering readiness, signed
source/callback requests, participants, legal holds and controlled commits.
XLSX/PPTX browser round trips, simultaneous editors and recovery failures were
not included in this activation check.

## Fullscreen and capture deterrence

Use **Fullscreen** above the document preview or editor; **Exit fullscreen**
returns to the record. The same control is available for built-in previews and
the full PDF viewer. A repeated username/time watermark stays visible while
scrolling and in fullscreen. Embedded Office frames cannot enter independent
fullscreen, which would leave the containing watermark behind.

This is a browser overlay, not document encryption or an operating-system
screenshot restriction. It cannot prevent Snipping Tool, screenshots, cameras,
developer tools or copying from an authorized downloaded original. The watermark
is not burned into original files. No screenshot-blocking guarantee is made.

## Reviewing specific edits

After the editor reports **All changes saved**, close it and allow the final save
callback to finish. Refresh the record if necessary. In **History**, find the
**New version uploaded** activity and choose **View content changes**. This opens
the preceding and saved versions with removed words struck through and inserted
words highlighted. Older activity may be on another history page. **Versions →
Compare versions → Text changes** also lets you choose any two saved versions.

Saved DOCX/ODT body text can be compared without waiting for background indexing.
Other supported Office text extraction is bounded; spreadsheet/slide results
are marked incomplete. Scanned pages still need OCR. Images, formatting,
headers, notes and signatures require visual review. DOCX comparisons use the
final text of tracked revisions rather than counting retained deleted words as
current text. An empty saved Word body is a valid removal, not unavailable text.

New version events and their platform audit entries retain the before/after
version numbers and SHA-256 hashes. The record's existing actor, time and reason
identify the save. Full document text is not copied to the general audit log.
Older events are preserved unchanged; their saved version numbers still support
comparison. A version comparison does not identify the author of every word in
a collaborative editing session.

Administrators control the starting default at **Records configuration → Office
editing → Automatically track Word changes**. It defaults to on and is scoped
to the selected organization. It also appears under Integrations → Office editing.
Saving requires `manage_record_configuration` and records an audit entry when
the value changes. No service restart is needed for policy changes.

ONLYOFFICE receives a signed `editorConfig.customization.review.trackChanges`
override when opening DOCX for editing. Read-only views are unchanged. Microsoft
365 receives a temporary DOCX working copy with `w:trackRevisions` enabled. Its
original bytes/hash remain immutable. The prepared copy's hash is retained as
the session baseline, so the preparation alone does not create an edited version
when the same copy is returned. Apply migration `SL_Records.0018_office_editing_policy`
and restart the API when deploying this feature.

This is an automatic starting default, not locked enforcement. Editors can change
tracking or accept/reject revisions. Turning the policy off stops applying the
override; it does not disable tracking already stored in a document. Already-open
editors should be closed and reopened. Excel and PowerPoint retain saved-version
history without advertising Word-style tracking.

Future editing controllers must use `SL_Records.office_policy.prepare_working_copy`
and verify that their adapter honors the DOCX setting before advertising support.
The helper handles bounded Office packages, preserves unrelated XML namespaces
and package parts, and rejects malformed or package-signed DOCX preparation before
checkout/upload. No universal tracking capability is assumed for new editors.

In ONLYOFFICE, **Collaboration → Track Changes** remains available for review.
Use its markup display to review suggestions and accept/reject them. See the
[official reviewing guide](https://helpcenter.onlyoffice.com/docs/userguides/document-editor/collaboration/review).
ERP saved-version comparison works independently of this setting; keystrokes
are not streamed into the platform audit log.

The policy uses the documented [ONLYOFFICE session override](https://api.onlyoffice.com/docs/docs-api/usage-api/config/editor/customization/customization-standard-branding)
and [WordprocessingML revision setting](https://learn.microsoft.com/en-us/dotnet/api/documentformat.openxml.wordprocessing.trackrevisions).
Local verification passed 51 backend tests, frontend type checking, real admin
toggle persistence, and a live ONLYOFFICE Word session showing Reviewing mode.
Microsoft working-copy preparation/save was tested with mocked Graph responses;
a live Microsoft tenant round trip remains a separate acceptance check.

## Spreadsheet, presentation and font follow-up

The reported spreadsheet was CSV. CSV had been excluded from the Office format
matchers, routed to plain text, and given no self-hosted edit action. It now opens
in ONLYOFFICE's spreadsheet viewer/editor, including repository-linked project
previews when their Records integration is available. DOCX, XLSX and PPTX retain
their respective document, spreadsheet and presentation apps. Unsaved capture
files retain the local preview until stored as a record.

CSV saves validate Unicode text and retain the original version. If the signed
document-server callback instead identifies native XLSX output, the new version
gets an `.xlsx` name and spreadsheet MIME type; XLSX bytes are never labelled CSV.
Unexpected output types and binary content labelled CSV are rejected. CSV retains
values in the active sheet; use XLSX for font formatting, formulas and multiple
sheets. See [ONLYOFFICE spreadsheet saving](https://helpcenter.onlyoffice.com/docs/userguides/spreadsheet-editor/tools-and-settings/save-print-download).

Editing requests the desktop editor and full ribbon (`compactToolbar: false`).
The viewer remains read-only. Browser preferences set inside ONLYOFFICE can
override its initial compact-toolbar setting; use the editor's View controls
to expand a previously collapsed ribbon. Some controls move into More when space
is limited. The integration does not expose a restricted font subset: the local
server's catalog contains 152 font families, including Arial, Calibri, Cambria,
Times New Roman, Courier New and Verdana. The font box displays the current font;
its dropdown lists available choices. Additional font files must be installed
on the document server and its font catalog regenerated, following the
[official Docker font guide](https://helpcenter.onlyoffice.com/docs/configuration/community/docker/install-fonts).
Fonts installed only on the Windows host are not automatically Office-server
fonts. This does not promise every Microsoft Office font or feature.

Local acceptance passed 54 backend tests and frontend type checking. Live browser
checks opened CSV/XLSX previews and editors, saved edited cells as new versions,
verified the originals and released checkouts, and opened a bundled official
PPTX in its native viewer/editor. A saved XLSX was independently read with
openpyxl to verify its cell text and Arial font. A live PPTX save round trip is
still separate from these opening checks. Synthetic test records were used;
the user's uploaded CSV and earlier Word document were unchanged.
