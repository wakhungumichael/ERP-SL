# Digital signatures

Digital signing is a shared Platform Core service. It is available to the full ERP and packaged products without requiring EDRMS. EDRMS adds a source-document adapter; the shared PDF preview and the quote, purchase order, statement and receipt actions use a private PDF snapshot. A signature request never changes a business transaction or silently approves it.

The KSB review brief identifies e-signature support against tender section 4.6, PDF page 92. This implementation is not KSB acceptance or a claim about the legal status of a particular certificate. Confirm the required identity assurance, signing provider, timestamps, retention and acceptance scenarios with KSB before enabling production signing.

## Administrator setup

Open **Organization Settings → Digital signatures**. Settings can be saved before certificates are available. Signing stays unavailable until the organization has an enabled policy and an operator-provisioned certificate profile. Select the method and profile, add signer instructions, and use **Check setup**. The page does not accept private keys or passwords.

Assign **Can request digital signatures** and **Can apply digital signatures** through Roles and permissions. Signers must have the organization selected, an active membership, and the appropriate selected-role permission. Organization administrators retain the existing platform administrator permission behavior, but only the named signer can sign a particular request. Certificate ownership restrictions still apply to administrators. The request inbox is **Workflows → Digital signatures** at `/platform/signatures`.

Two methods are implemented:

- **Externally signed PDF:** the assigned signer downloads the original, adds a certificate-based PDF signature using their signing application, and returns it. The server requires an added signature, an approved trust chain, a certificate fingerprint registered for that signer, and unchanged document content. A rewritten substitute PDF is rejected; use incremental signing on the downloaded original.
- **Managed certificate:** the operator provisions a password-protected PKCS#12 certificate. The named signer explicitly authorizes its use. A certificate marked `organization` signs for the organization; the audit separately identifies the ERP user who authorized it. A profile marked `individual` is usable only by its configured `user_id`. This is not automatic impersonation of every ERP user's personal signature.

Review the downloaded original and confirm consent before signing. Declining requires a reason; the requester can cancel. Only participants can access the request and its files. Signing permissions, organization membership and EDRMS document access are checked again when files are read or signing is attempted. Requests pin the original bytes with SHA-256.

For EDRMS, use **Actions → Request digital signature** on the document or quick inspector. The source must be a checked, editable PDF, without a legal hold, checkout or active approval. If its current version changes, the request cannot be completed. A verified signature creates a new version while retaining the original. Approval resets to Draft through the existing version service; approval of the previous version is not transferred to new bytes. Official, archived and disposition records remain immutable. Signature-request state is separate from workflow approval state.

## Operator provisioning

Provision certificates through an approved organizational process. Do not generate and trust a production self-signed certificate just to make a status green. Keep private keys outside Git, source exports, public media and browser configuration. Never reuse the product licence/release signing key for document signing.

`DIGITAL_SIGNATURE_PROFILES` is an operator-managed JSON object in the private server environment. Each profile is bound to exactly one `tenant_code`. Only its key, label and identity type are returned to an authorized settings page. The following is a structural example, not an installed certificate:

```json
{
  "ksb-document-signing": {
    "tenant_code": "kenya-sugar-board",
    "label": "KSB document certificate",
    "identity": "organization",
    "pkcs12_path": "/app/backend/private_config/signing/ksb.p12",
    "password_env": "KSB_DOCUMENT_CERT_PASSWORD",
    "trust_roots": ["/app/backend/private_config/signing/approved-root.pem"]
  }
}
```

Set the named password environment variable separately. Do not put its value in the JSON registry, API bodies or startup arguments. For a personal managed certificate, set `identity` to `individual` and `user_id` to the assigned user's ERP ID. External-signing profiles need `tenant_code`, approved `trust_roots`, and `signer_certificates`, a map from ERP user ID strings to the SHA-256 fingerprint of that signer's public DER certificate. They need no private key or certificate password. Register fingerprints through an identity-checked administrative process.

`DOCUMENT_SIGNATURE_TRUST_ROOTS` supplies comma-separated fallback public trust-root paths. Existing `RECORDS_SIGNATURE_TRUST_ROOTS` remains supported for repository checks. Trust-chain verification is offline and requires available revocation evidence. PDFs lacking required evidence are not reported as verified. This first provider does not automatically obtain timestamps, maintain archival timestamp chains, connect to hardware tokens or implement a remote signing-provider protocol. Those require a provider-specific adapter and deployment acceptance.

The private scanner configured by `RECORDS_CLAMD_HOST` and `RECORDS_CLAMD_PORT` must return Clean for intake and signed output. These existing scanner settings are shared even in products without the Records app. An unavailable scanner, missing/expired certificate, incorrect password, untrusted signature or changed PDF fails closed. Neither a saved-file checksum nor an uploaded “signed copy” label proves a digital signature.

## Packaging, updates and recovery

Both ERP migrations and the standalone EDRMS migration family include the signing tables and navigation. Shared frontend dependencies are followed by the product exporter; excluded business modules need not be activated to configure signatures or use the shared inbox. The exporter carries code and instructions, never customer keys, profiles, environment values or documents. Other product profiles still require their own packaging acceptance; adding shared signing does not override existing packaging guards.

Apply migrations and restart API/workers when deploying. The default signing storage is `backend/private_records`, under the `signatures/` namespace, using the existing private document volume. `DIGITAL_SIGNATURE_STORAGE_ROOT` can override the storage root; if overridden, explicitly mount and include it in deployment backups. Tenant exports put request files under `private_records/signatures/`. The installation's pre-update backup already preserves the default private-records volume and private configuration. Back up certificate material and password recovery according to your organization's protected-key policy; losing the key must not cause old signed PDFs to be rewritten.

The unsigned-PDF compatibility fix only uses tolerant parsing to recognize an unsigned export. Files containing signatures still require strict parsing and verification. No file is repaired or rewritten by running checks. After an upgrade, rerun checks on older versions that previously showed a parser failure.
