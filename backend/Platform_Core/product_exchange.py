"""Small reusable HTTPS client for connecting independently installed products.

Connection values must come from operator-managed server configuration, never
from an arbitrary request. No credentials or remote response bodies are logged.
"""
import json
import uuid
from urllib.parse import urlsplit

import requests


class ProductExchangeError(Exception):
    pass


class RecordsExchangeClient:
    def __init__(self, origin, api_key, expected_instance, *, session=None):
        parsed = urlsplit(origin)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            raise ValueError("Configure the receiving product's HTTPS origin without credentials, path, query or fragment.")
        self.origin = origin.rstrip("/")
        self.instance = str(uuid.UUID(str(expected_instance)))
        if not api_key or any(character.isspace() for character in api_key):
            raise ValueError("Provide a scoped API key from protected server configuration.")
        self.key = api_key
        self.session = session or requests.Session()

    def _request(self, method, route, **kwargs):
        headers = {"Authorization": "EDRMS " + self.key, "Accept": "application/json"}
        headers.update(kwargs.pop("headers", {}))
        try:
            response = self.session.request(method, self.origin + "/api/records/exchange/v1/" + route,
                headers=headers, timeout=(10, 60), allow_redirects=False, stream=True, **kwargs)
            try:
                if not 200 <= response.status_code < 300:
                    raise ProductExchangeError(f"Receiving product returned HTTP {response.status_code}.")
                body = bytearray()
                for chunk in response.iter_content(65536):
                    body.extend(chunk)
                    if len(body) > 2 * 1024 * 1024:
                        raise ProductExchangeError("Receiving product response exceeded the JSON limit.")
                data = json.loads(body)
            finally:
                response.close()
        except (requests.RequestException, ValueError, TypeError):
            raise ProductExchangeError("The receiving product could not be reached or returned invalid JSON.") from None
        if not isinstance(data, dict):
            raise ProductExchangeError("Receiving product returned an invalid contract response.")
        return data

    def capabilities(self):
        data = self._request("GET", "capabilities/")
        if data.get("contract") != "sl.records.exchange" or data.get("api_version") != "1" or data.get("instance_id") != self.instance:
            raise ProductExchangeError("Receiving deployment identity or API contract does not match the configured connection.")
        return data

    def capture(self, *, file, filename, metadata, operation_id):
        self.capabilities()
        if not operation_id or len(operation_id) > 180 or "\n" in operation_id or "\r" in operation_id:
            raise ValueError("Use a stable operation ID of 1 to 180 characters.")
        body = file.read(20 * 1024 * 1024 + 1)
        if not isinstance(body, bytes) or not body or len(body) > 20 * 1024 * 1024:
            raise ValueError("Capture requires a nonempty binary file of up to 20 MiB.")
        data = self._request("POST", "documents/", headers={"Idempotency-Key": operation_id},
            files={"file": (filename, body)}, data={"data": json.dumps(metadata)})
        self._identity(data)
        return data

    def _identity(self, data):
        try:
            uid = str(uuid.UUID(str(data["document_uid"])))
        except (KeyError, ValueError, TypeError):
            raise ProductExchangeError("Receiving product did not return a stable document identifier.") from None
        if data.get("instance_id") != self.instance or data.get("api_version") != "1":
            raise ProductExchangeError("Receiving product returned a different deployment or API version.")
        return uid

    def document(self, document_uid):
        uid = str(uuid.UUID(str(document_uid)))
        data = self._request("GET", f"documents/{uid}/")
        if self._identity(data) != uid:
            raise ProductExchangeError("Receiving product returned a different document identifier.")
        return data

    def attach_reference(self, document_uid, *, source_instance, source_module, entity_type, entity_id):
        self.capabilities()
        uid = str(uuid.UUID(str(document_uid)))
        data = self._request("POST", f"documents/{uid}/references/", json={"source_instance": str(uuid.UUID(str(source_instance))),
            "source_module": source_module, "entity_type": entity_type, "entity_id": str(entity_id)})
        if self._identity(data) != uid:
            raise ProductExchangeError("Receiving product attached the reference to a different document.")
        return data
