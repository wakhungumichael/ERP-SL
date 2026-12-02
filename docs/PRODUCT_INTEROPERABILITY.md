# Connecting separately installed products

Standalone products use authenticated APIs with explicit permissions. They do not share databases, user passwords or local integer primary keys. A reference to another product does not authorize a user to read that product's data.

Licensed installations also require a valid deployment certificate before exchange requests can run. Missing, mismatched or expired certificates return HTTP 402 with `code: PRODUCT_LICENSE_REQUIRED`; an integration key does not bypass product licensing. Keep document-exchange keys separate from the authority's client licence key. Online licence refresh, annual renewal and offline expiry are described in [installation and licensing](PRODUCT_INSTALLATION.md#activate-and-control-a-client-installation).

## Records exchange version 1

The ERP and standalone EDRMS expose the same `sl.records.exchange` version `1` contract. Set a persistent `SL_DEPLOYMENT_ID` UUID on each installation. The versioned API returns 503 until it is configured. Authenticate with `Authorization: EDRMS <scoped-api-key>` over HTTPS. Create a key in Records configuration > Integrations > External system document APIs using a dedicated organization integration user and the minimum scopes needed.

| Endpoint under `/api/records/exchange/v1`               | Method | Required scope | Purpose                                                                   |
| ------------------------------------------------------- | ------ | -------------- | ------------------------------------------------------------------------- |
| `/capabilities/`                                        | GET    | read           | Negotiate the version, deployment ID, modules, features and upload bound. |
| `/documents/`                                           | GET    | read           | List visible documents with stable document UUIDs.                        |
| `/documents/`                                           | POST   | capture        | Capture a file and metadata with an `Idempotency-Key` header.             |
| `/documents/{document_uid}/`                            | GET    | read           | Retrieve a visible record by stable UUID.                                 |
| `/documents/{document_uid}/versions/{number}/download/` | GET    | read           | Download an integrity checked saved version.                              |
| `/documents/{document_uid}/references/`                 | GET    | read           | Read external source identifiers attached to a visible record.            |
| `/documents/{document_uid}/references/`                 | POST   | link           | Attach a foreign identifier without changing access rights.               |
| `/documents/{document_uid}/archive/`                    | POST   | archive        | Request the existing controlled archive action.                           |

The existing unversioned exchange routes remain available for current integrations. Version 1 is additive. It retains selected-role checks, organization scope, file inspection, confidentiality, legal holds and lifecycle restrictions. Revoked keys and changed integration roles stop authorizing requests. Scopes do not bypass document access.

The machine-readable contract is `docs/contracts/records-exchange-v1.openapi.json`. Replace its example server origin with the receiving installation's HTTPS origin when generating a client.

## Connecting an ERP product to EDRMS

1. Create a dedicated integration user in the receiving EDRMS organization. Give it the required Records role and access to only the documents it needs. Issue a key with `read`, `capture` and, if necessary, `link`; enable `archive` only for a workflow that requires it.
2. Store the target HTTPS origin and the key in the sending product's server secret manager. Never put the key in frontend code. Call the capabilities endpoint and verify the expected deployment ID and contract version before transferring files.
3. Submit a file as multipart `file`, with JSON metadata in the `data` part. Supply an `Idempotency-Key` representing that source operation. Retry the same operation using the same key and bytes. A reused key with different content returns 409.
4. Store the returned `instance_id` and `document_uid` together on the sending side. Local numeric IDs are installation-specific and should not be used as the cross-product identity.
5. If source traceability is needed, POST a reference to the UUID route. For example:

```json
{
  "source_instance": "11111111-1111-4111-8111-111111111111",
  "source_module": "procurement",
  "entity_type": "purchase-order",
  "entity_id": "PO-2026-0042"
}
```

Repeating the same association is idempotent. `source_instance` must be the sending installation's configured UUID. The receiver records these as untrusted source metadata; it does not fetch arbitrary URLs or accept the identifiers as a local authorization claim. Readback is limited to users who can already see the document.

6. Retrieve content using the UUID and an explicit saved version number. Preserve your source business record and its own audit history. Treat unavailable service responses as a retryable integration failure; do not silently report that a document was saved.

Each direction requires a separate receiving-side key and permission review. Installing two products does not automatically configure synchronization or sharing. This release supplies the Records exchange contract and external references. Automatic bidirectional synchronization, identity federation, outbound webhook delivery, conflict reconciliation and domain-specific connectors for every ERP module are separate features; they are not implied by API compatibility.

## Reusable sending client

Every product retaining Platform Core can use `Platform_Core.product_exchange.RecordsExchangeClient`. Supply the target HTTPS origin, API key and expected receiving deployment UUID from protected server configuration. The client checks the contract and deployment before capture or reference writes, preserves the supplied operation ID, bounds JSON responses and refuses redirects. Do not expose connection origins or credentials as arbitrary user-supplied request fields.

```python
client = RecordsExchangeClient(target_origin, api_key, receiving_instance_id)
result = client.capture(
    file=source_file,
    filename="evidence.pdf",
    metadata={"title": "Purchase order evidence"},
    operation_id="purchase-order-0042-original",
)
client.attach_reference(
    result["document_uid"],
    source_instance=sending_instance_id,
    source_module="procurement",
    entity_type="purchase-order",
    entity_id="PO-0042",
)
```
