# Office document editing: implementation and gaps

This assessment describes repository code, not a live Microsoft 365 acceptance.
The EDRMS supports a delegated Microsoft 365 OneDrive **working-copy** workflow.
It is not a WOPI host or a Microsoft Office add-in. Do not advertise it as
direct editing of the EDRMS original.

## Current architecture

1. An administrator configures the organization's directory and application IDs
   under Records configuration → Integrations → Microsoft 365. The operator
   supplies the per-tenant client secret and token-cache encryption key on the
   server. Each user connects their own Microsoft account via delegated OAuth.
2. An authorized editor selects Edit in Word, Excel or PowerPoint for a DOCX,
   XLSX or PPTX version. The server checks document visibility, edit permission,
   lifecycle, workflow, legal hold, inspection, checkout and file integrity.
3. After explicit consent, the original is copied to the connected user's
   OneDrive. The adapter returns the Microsoft-provided Office web link. The
   EDRMS original and its previous versions are not changed.
4. After changes have synced, the user explicitly saves. The server rechecks
   permissions, lifecycle, legal holds, version, revision and checkout, retrieves
   the working copy, and uses the existing version service. A changed file
   creates a new version, resets current approval to draft and queues the usual
   extraction; an unchanged file does not create a version.
5. Save and cancel release the checkout and attempt to delete the working copy.
   Failed deletion remains cleanup-pending for retry. Checkout/check-in and
   version events use the existing records and platform audit mechanisms.

`SL_Records.editing_providers.EditingProvider` separates temporary-copy
operations from EDRMS authorization and version commits. Microsoft 365 is the
only implemented provider. Do not configure another provider until it has its
own authentication, callback security, lifecycle and tenant-isolation tests.

## Gaps and acceptance status

| Capability | Status |
| --- | --- |
| Word, Excel, PowerPoint browser editing | Delegated OneDrive working-copy flow exists for DOCX, XLSX and PPTX; live Microsoft round-trip has not been validated. |
| Contextual actions | Format-specific edit actions and session recovery/cancellation are exposed for authorized documents. |
| Direct Microsoft Office add-in retrieval/save | **Not implemented.** Requires an Office add-in manifest, secure add-in hosting, Office/ERP authentication, document binding and controlled save endpoint. API support differs by host and platform; in particular Excel on the web does not offer compressed workbook bytes via `getFileAsync`. |
| Direct Microsoft 365 web editing of EDRMS storage | **Not implemented.** A WOPI host requires the Microsoft Cloud Storage Partner Program, protocol, proof-key and lock validation, supported host-page integration and certification. |
| Blank documents and approved templates | **Not implemented.** An approved, tenant-scoped template catalog, file creation for all three formats and approval/version policy are needed. Do not label metadata data-class templates as approved Office file templates. |
| Collaboration | Microsoft may support coauthoring on a shared working copy, but this integration creates a copy in the connected user's OneDrive and has no EDRMS-managed sharing, participant authorization, coauthor presence or coordinated commit. It does not provide multi-user collaboration. |
| ONLYOFFICE | Operator-enabled DOCX/XLSX/PPTX editing and read-only Office previews use signed configuration/retrieval, version-bound edit sessions and controlled save callbacks behind the default-off `RECORDS_ONLYOFFICE_EDITING_ENABLED` flag. Fullscreen preserves the viewer/time watermark; it cannot prevent screenshots. History provides saved word differences. See `EDRMS_ONLYOFFICE_LOCAL.md` for local activation. Readiness reflects configuration; health alone does not establish successful editing or saving. Multi-user and recovery acceptance remain separate. It does not replace mandatory Microsoft integration. |
| Conflict and recovery | Revision, version and checkout conflicts preserve the existing working copy. Cleanup-pending can be retried. A preparation still pending after ten minutes can be recovered to release its checkout; an unknown remote copy remains explicitly unconfirmed and needs investigation. A delayed response after recovery records the returned item for cleanup. Automatic expiry, reconciliation and orphan cleanup are not implemented. |
| Reindexing | The version service marks Office uploads pending. Run the existing indexing worker/command; a commit does not prove OCR or text extraction completed. |
| Monitoring | The OneDrive connection test performs a real delegated Graph drive request and reports its result for the current user. It does not prove editing licence, writable access, coauthoring or a successful end-to-end save; periodic health monitoring is not implemented. |
| Reuse across ERP modules | The working-copy adapter is reusable, but this implementation is wired to EDRMS documents, permissions and URLs. Other modules need an authorized document bridge and their own tests. |
| Production acceptance | Automated tests mock Microsoft. Microsoft consent, licensing, Word/Excel/PowerPoint round trips, permissions, multi-tenant setup and browser/device compatibility remain to be tested with a real tenant. |

Legal holds conservatively block starting or committing external editing. A
working copy already created before a hold is retained on attempted save and
can be cancelled; placing a hold does not revoke access already granted by
Microsoft or erase Microsoft retention/recycle-bin copies. Existing record and
approval versions remain preserved.

## Deployment and real-tenant acceptance

For a self-hosted ONLYOFFICE deployment, operators set
`RECORDS_ONLYOFFICE_URL` to the HTTPS origin of the document server and
`RECORDS_ONLYOFFICE_JWT_SECRET` to the shared server secret of at least 32
characters using server-side secret management. `RECORDS_PUBLIC_URL` must be an
HTTPS origin. These are deployment-wide operator settings, not per-tenant
editor authorization. Records configuration → Integrations → Self-hosted Office shows
whether these prerequisites are present and can query the server's HTTPS
`/healthcheck` endpoint. A passing health check does not verify the secret,
callbacks, editing, licensing or accessibility from the user's browser. The
editor is available only when `RECORDS_ONLYOFFICE_EDITING_ENABLED=true` and the
HTTPS prerequisites are present, including `RECORDS_ONLYOFFICE_ERP_ORIGIN` for
server-to-server retrieval and callbacks. Apply the collaborative session
migration and restart the backend after changing settings. Validate a genuine
document edit and new-version save before accepting the deployment.

* Configure `RECORDS_PUBLIC_URL` as the public HTTPS ERP origin and register
  `/api/records/microsoft/callback/` as an exact Entra web redirect URI.
* Configure a valid `RECORDS_CONNECTOR_KEY` and
  `RECORDS_MICROSOFT_SECRETS` in server-side secret management as documented
  in the deployment environment. Do not place secrets in the frontend, source
  control, screenshots or test logs. Preserve the encryption key across
  restarts; rotation requires a planned reconnect of affected accounts.
* Register an Entra application in each appropriate directory, configure the
  actual tenant/application IDs, grant the required delegated Graph permissions
  and obtain consent. The existing Office path requests `Files.ReadWrite`;
  Outlook, if enabled, also requests `Mail.Read`. Confirm Microsoft account,
  OneDrive provisioning, organization policies and Office web editing licences.
* Supply outbound HTTPS access to Microsoft identity and Graph plus the
  permitted Microsoft download and Office hosts. The existing redirect
  allowlist is deliberately restrictive; validate actual tenant redirect hosts
  rather than disabling host validation. The interactive limit is 20 MB.
* Operate the existing `index_records` worker/command and monitor failed or
  pending extraction. Review access controls, data residency, retention, backup
  and cleanup procedures for temporary OneDrive copies.
* In a non-production tenant with synthetic Word, Excel and PowerPoint files,
  test connect, drive health, genuine editing, save, unchanged save, cancel,
  retry, conflict, legal hold, review/declaration restrictions, revoked access,
  cross-tenant denial and cleanup. Verify the exact version/hash and approval
  references, audit events and indexing after each test. Do not treat the
  connection test alone as proof of a successful edit.

## Provider references

* [Microsoft Graph driveItem upload](https://learn.microsoft.com/en-us/graph/api/driveitem-put-content?view=graph-rest-1.0)
* [Microsoft Cloud Storage Partner Program and WOPI](https://learn.microsoft.com/en-us/microsoft-365/cloud-storage-partner-program/online/)
* [Office JavaScript document API and platform file-type support](https://learn.microsoft.com/en-us/javascript/api/office/office.document?view=office-js)
* [ONLYOFFICE Docs API integration and callbacks](https://api.onlyoffice.com/docs/docs-api/get-started/how-it-works/)
